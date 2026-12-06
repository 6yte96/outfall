"""Can a delegation brief stand on its own at the far end? — pure, no I/O.

The worker authors the brief and the brief is the whole request: `_delegate`
sends that one line and nothing else from this machine
(`docs/WORKER-MODES.md` §5). That fix left one residual risk, stated plainly
there and open ever since: **the brief must be self-sufficient.** A worker that
writes *"summarise the document I gave you"* sends a request no external model
can act on, because the document stayed here — and nothing fails. The provider
is called, billed, and answers about a document it never saw.

The plan of record was a worker-prompt change validated against a real model on
meaning, which is why it stayed open: that needs a GPU and cannot be eyeballed
(`docs/history/HANDOFF.md` §7b, where a single-token prompt edit made a model answer `NO` to
everything).

This module takes the road the privacy gate already took. The prompt asks the
worker to generalise, and `privacy/generalise.py` is the **floor** underneath
it, because a property that only holds when the model cooperates is not a
property. Self-sufficiency is the same shape of claim, so it gets the same shape
of answer: ask in the prompt, check deterministically, repair without the model.

## The one-line protocol decides which repair is possible

`DELEGATE` is one line by construction — `decision.extract_delegate_reason`
matches `(.+)$` under `re.MULTILINE`, so everything after the first newline is
discarded. **A worker therefore cannot paste a multi-line document into its
brief**, and a nudge telling it to do so would be asking for something the
protocol throws away. That is not a limitation to work around; it is what
splits the repair in two:

* **The material is in the conversation** (`attachable`) — the worker cannot
  carry it in one line, so the router attaches it under the brief
  (`attach_material`). No extra worker turn: the protocol, not the model, is
  what made the brief incomplete. The brief stays first and stays the request,
  which is the line between repairing a brief and reverting to forwarding the
  conversation.
* **There is no material to attach** (`rewritable`) — the brief points at
  something that is not in the conversation as a block: usually a short paste
  the worker gestured at instead of quoting ("proofread it" over two lines of
  copy). Short content *does* fit on one line, so here the worker is the only
  repair, and it gets exactly one corrective turn (`brief_nudge`).

What is checked, and why it is answerable without a model:

* **Does the brief point outward?** `outward_reference()` looks for a phrase
  that refers to material by position or possession — "the document I gave you",
  "this traceback", "the attached log", "review the above". A stranger cannot
  resolve any of them.
* **Did the brief carry it?** The honest test is not a length threshold picked
  out of the air but a comparison against the material that actually exists: a
  brief carries the payload when it quotes a substantial line of it, or when it
  is within `CARRIED_RATIO` of its size (a worker that retyped or trimmed the
  content rather than quoting it verbatim).

All of it is decidable from text, so the whole check is a pure function over
`(brief, messages)` and the tests write their own briefs. A false positive costs
an attachment the remote did not need, or one extra *local* worker turn —
bounded and non-destructive, which is what makes it safe to run in front of a
model nobody has fine-tuned yet.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

#: Material smaller than this is not worth attaching: a brief is itself a few
#: hundred characters, so below it the "missing" content is comparable in size
#: to the request, and small enough that the worker could have quoted it on the
#: one line it gets.
MIN_PAYLOAD_CHARS = 280

#: …unless it is clearly a block rather than a sentence. Six lines of log or
#: code is material even when it is short, and it cannot survive the one-line
#: brief either way.
MIN_PAYLOAD_LINES = 6

#: A brief within this fraction of the payload's size is treated as carrying
#: it. Deliberately loose: a worker that paraphrases a document down to 60% of
#: its length has still put the content in the request, and a false "carried"
#: only means we trust the worker — the state the product is in today anyway.
CARRIED_RATIO = 0.6

#: A quoted line this long is specific enough to prove the brief carries the
#: payload. Shorter lines ("}", "import os") coincide across unrelated text.
SIGNIFICANT_LINE_CHARS = 24

#: Attachment ceiling. The budget machinery (`core/policy.py`) already refuses a
#: target whose input alone spends `maxCost`, so this is not the cost guard — it
#: is the guard against a paste large enough to earn a hard 400 from the
#: provider. Truncation is marked in the text and counted in the event, because
#: silently handing a model four fifths of a contract is worse than saying so.
MAX_ATTACHMENT_CHARS = 120_000

_FENCE_RE = re.compile(r"```[^\n]*\n(.*?)(?:```|\Z)", re.DOTALL)

#: Nouns that name material rather than a subject. "the document" has to be
#: supplied; "the authentication module" is a description a stranger can act on.
_MATERIAL_NOUN = (
    r"(?:file|files|document|documents|doc|docs|code|snippet|snippets|script|scripts"
    r"|log|logs|output|error|errors|exception|traceback|stack\s*trace|diff|patch"
    r"|text|message|messages|email|emails|data|csv|json|yaml|xml|config|spreadsheet"
    r"|screenshot|image|attachment|attachments|paste|transcript|table|query|schema"
    r"|function|method|class|test|tests|command|contract|report|article|essay|draft"
    r"|note|notes|spec|specs|excerpt|excerpts|section|sections|passage|page|pages"
    r"|source|sources|content|material)"
)

_POINTERS = (
    # "the document I gave you", "the log you sent", "the file the user provided"
    rf"\b(?:the|this|that|these|those|my|our|your)\s+(?:\w+\s+){{0,2}}{_MATERIAL_NOUN}"
    r"\s+(?:I|you|we|(?:the\s+)?user)"
    r"\s+(?:gave|sent|pasted|provided|shared|attached|uploaded|posted|showed|mentioned|discussed)\b",
    # "the traceback above", "the diff below", "the file in question"
    rf"\b(?:the|this|that|these|those|my|our|your)\s+(?:\w+\s+){{0,2}}{_MATERIAL_NOUN}"
    r"\s+(?:above|below|attached|provided|earlier|shown|in\s+question)\b",
    # "the attached log", "the following error", "the preceding output"
    rf"\b(?:the\s+)?(?:attached|above|below|preceding|previous|following|aforementioned)"
    rf"\s+(?:\w+\s+){{0,2}}?{_MATERIAL_NOUN}\b",
    # "this file", "my script", "those logs" — bare deixis, never resolvable off
    # this machine. "the file" is not here on purpose: it reads as a generic
    # description often enough that including it would fire on usable briefs.
    rf"\b(?:this|that|these|those|my|our)\s+(?:\w+\s+){{0,2}}{_MATERIAL_NOUN}\b",
    # "summarise it", "review the above", "fix this" — a verb with no object.
    r"\b(?:summari[sz]e|review|fix|explain|refactor|debug|translate|rewrite|analy[sz]e"
    r"|optimi[sz]e|document|critique|proofread|improve|convert)"
    r"\s+(?:it|this|that|these|those|the\s+above|the\s+below|the\s+following)\b",
)

_POINTER_RES = tuple(re.compile(p, re.IGNORECASE) for p in _POINTERS)

#: Roles whose content is material the caller brought. `assistant` is excluded —
#: the worker's own earlier turns are not an attachment — and so is `system`,
#: which is the harness's instructions, not the task's content.
_MATERIAL_ROLES = frozenset({"user", "tool"})


@dataclass(frozen=True)
class Payload:
    """Material in the conversation that a brief might need to carry."""

    text: str
    #: Where it came from, for the event: "fence" (a code block) or "message".
    #: Worth distinguishing, because a fence is the material and nothing else,
    #: while a whole message carries the caller's own prose around it.
    kind: str

    @property
    def chars(self) -> int:
        return len(self.text)


@dataclass(frozen=True)
class BriefCheck:
    """The verdict on one brief, with the evidence that produced it."""

    #: The outward-pointing phrase, verbatim as the worker wrote it. The nudge
    #: quotes it back, because "your brief is vague" teaches nothing and
    #: "your brief refers to 'the document I gave you'" names the fix.
    phrase: str | None
    payload: Payload | None
    carried: bool

    @property
    def travels(self) -> bool:
        """The brief can stand on its own at the far end."""
        return self.phrase is None or self.carried

    @property
    def attachable(self) -> bool:
        """It points at material that is here — the router can supply it."""
        return not self.travels and self.payload is not None

    @property
    def rewritable(self) -> bool:
        """It points at nothing we hold, so only the worker can repair it."""
        return not self.travels and self.payload is None

    def to_event(self) -> dict[str, Any]:
        return {
            "phrase": self.phrase or "",
            "materialChars": self.payload.chars if self.payload else 0,
            "materialKind": self.payload.kind if self.payload else "",
        }


def outward_reference(brief: str) -> str | None:
    """The phrase in `brief` that points at something outside it, or None.

    `_POINTER_RES` is consulted in order and the first family that matches wins,
    rather than whichever match sits earliest in the string. The families are
    ordered most specific first, and the phrase is quoted back to the worker, so
    a family that names the missing material beats one that does not: for
    "review this file and list the bugs" the useful answer is "this file", not
    the "review this" that a leftmost-match rule would return.
    """
    for pattern in _POINTER_RES:
        match = pattern.search(brief)
        if match is not None:
            return match.group(0).strip()
    return None


def _blocks(content: str) -> list[Payload]:
    """Candidate material inside one message.

    A fenced block is material regardless of the prose around it — that is the
    shape a harness uses to paste a file. Failing that, the message itself
    counts when it is big enough to be content rather than an instruction.
    """
    out = [Payload(text=body.strip(), kind="fence") for body in _FENCE_RE.findall(content) if body.strip()]
    if out:
        return out
    stripped = content.strip()
    lines = stripped.splitlines()
    if len(stripped) >= MIN_PAYLOAD_CHARS or len(lines) >= MIN_PAYLOAD_LINES:
        return [Payload(text=stripped, kind="message")]
    return []


def payload_of(messages: Sequence[Mapping[str, Any]], exclude: Collection[str] = ()) -> Payload | None:
    """The largest piece of material the caller brought, or None.

    Largest rather than latest: the thing a brief fails to carry is the thing
    that was too big to describe. Scanning every turn also means a document
    pasted three turns ago is still found, which is exactly the case a
    single-turn heuristic would miss.

    `exclude` holds text the *router* put in the conversation, which it must,
    because a corrective turn is appended as a `user` message and the worker
    decides inside its own transcript. `brief_nudge()` is several hundred
    characters, so without this it qualifies as material on the second pass,
    becomes the largest payload in a short conversation, and gets attached to
    the outbound request — the router's own instructions mailed to a frontier
    model as the document to summarise.
    """
    skip = {text.strip() for text in exclude if text.strip()}
    best: Payload | None = None
    for message in messages:
        if str(message.get("role", "")) not in _MATERIAL_ROLES:
            continue
        content = message.get("content")
        if not isinstance(content, str):
            continue
        if content.strip() in skip:
            continue
        for block in _blocks(content):
            if best is None or block.chars > best.chars:
                best = block
    return best


def _carries(brief: str, payload: Payload) -> bool:
    if len(brief) >= CARRIED_RATIO * payload.chars:
        return True
    for line in payload.text.splitlines():
        candidate = line.strip()
        if len(candidate) >= SIGNIFICANT_LINE_CHARS and candidate in brief:
            return True
    return False


def inspect_brief(
    brief: str,
    messages: Sequence[Mapping[str, Any]],
    exclude: Collection[str] = (),
) -> BriefCheck:
    """Decide whether `brief` can stand on its own, and how to repair it if not.

    `exclude` is text the router injected into the conversation — see
    `payload_of()`.
    """
    text = brief.strip()
    if not text:
        # No brief means nobody authored anything: no local worker, or it
        # returned nothing usable. `_delegate` forwards the conversation in that
        # case, and there is nothing here to judge.
        return BriefCheck(phrase=None, payload=None, carried=False)
    payload = payload_of(messages, exclude)
    return BriefCheck(
        phrase=outward_reference(text),
        payload=payload,
        carried=payload is not None and _carries(text, payload),
    )


def attach_material(
    brief: str,
    payload: Payload,
    max_chars: int | None = None,
) -> tuple[str, int]:
    """The outbound request with the referenced material under it.

    Returns the text and how many characters of the payload were dropped, so
    the caller can report a truncation rather than hide it.

    `max_chars` is the caller's thin-slice budget (`core/handover.py`). It is
    passed in rather than read here because the budget depends on the task the
    brief is being checked against, which this module does not hold. The
    default keeps the function usable on its own; the router never calls it
    without a budget.

    The brief stays first and stays the request: the worker is still the author
    of what is being asked for, and the attachment is the material it pointed
    at. That distinction is the whole reason this is not a return to forwarding
    the conversation — the caller's other turns, and the harness's system
    prompt, do not come with it. A `message`-kind payload does carry the prose
    the caller wrapped around the content, which is the honest cost of not
    knowing where their instructions end; a harness that fences its material
    gets the fence and nothing else.
    """
    limit = MAX_ATTACHMENT_CHARS if max_chars is None else max(0, max_chars)
    body = payload.text
    omitted = 0
    if len(body) > limit:
        omitted = len(body) - limit
        body = body[:limit] + f"\n\n[truncated — {omitted} characters omitted]"
    return (
        f"{brief.strip()}\n\nThe material this refers to, included verbatim:\n\n{body}",
        omitted,
    )


def brief_nudge(phrase: str) -> str:
    """What the worker is told when its brief points at nothing we hold.

    It asks for the words themselves, on the one line the protocol allows. That
    is achievable precisely because this path is the one where no block of
    material exists — if there were a document here it could not fit, and the
    router would be attaching it instead of asking.

    This is a prompt change, and `docs/history/HANDOFF.md` §7b is clear that those need
    validating against a real model on meaning. It ships unvalidated anyway, for
    one specific reason: it cannot be load-bearing. The retry is bounded to one
    turn, the first brief is kept if the second produces nothing, and the
    attachable case — the common one — never reaches here at all. A nudge whose
    failure mode is one wasted local turn is a different risk from a system
    prompt whose failure mode is every answer.
    """
    return (
        f'Your DELEGATE brief refers to "{phrase}". The external model cannot see it — that one\n'
        "line is the only thing it receives from this machine, and nothing else here goes with it.\n"
        "\n"
        "Write the line again with the words themselves in it: quote the text the task is about,\n"
        "then say what to do with it. It has to fit on the one DELEGATE line. Reply with that line\n"
        "and nothing else — or answer the request yourself if you can do it without a stronger\n"
        "model."
    )


__all__ = [
    "CARRIED_RATIO",
    "MAX_ATTACHMENT_CHARS",
    "MIN_PAYLOAD_CHARS",
    "MIN_PAYLOAD_LINES",
    "SIGNIFICANT_LINE_CHARS",
    "BriefCheck",
    "Payload",
    "attach_material",
    "brief_nudge",
    "inspect_brief",
    "outward_reference",
    "payload_of",
]
