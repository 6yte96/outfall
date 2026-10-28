"""How much of a private task may cross — pure, no I/O.

The worker owns the whole task and authors the handover. That fixes *who*
writes the outbound text; it does not, by itself, bound *how much* of the
private task that text may be. A worker that echoes the user's request into its
`DELEGATE` line would satisfy "the worker wrote it" while still handing the
specialist the whole thing.

This module is the deterministic ceiling underneath the worker prompt:

* **No handover, no crossing.** An empty brief is refused, not repaired by
  falling back to the conversation. There is no code path that turns "the
  worker said nothing" into "send everything".
* **Never the whole task.** A brief that is the task, or that restates nearly
  all of it, is refused. The worker may describe the problem; it may not
  forward the request wholesale.
* **A thin slice, not a document.** Material attached under a brief is capped
  at a quarter of the task and at `MAX_HANDOVER_CHARS` overall. When a thin
  slice would be too small to be useful (`MIN_ATTACHMENT_CHARS`), nothing is
  attached and the brief is judged on its own — the failure mode is a local
  corrective turn, never a larger upload.

The whole check is a pure function of `(task, handover)`, so the tests write
their own text and no model is involved in the decision.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: Hard ceiling on the user-visible handover: the brief plus anything attached
#: under it. This is not a cost guard — `core/policy.py` already bounds spend —
#: it is the product promise that a frontier model receives a slice, not a
#: transcript. Four thousand characters is roughly a page.
MAX_HANDOVER_CHARS = 4_000

#: Attachment ceiling as a fraction of the task. A quarter is deliberately
#: generous enough to carry a stack trace or a failing test without ever
#: approaching "the whole thing".
MAX_ATTACHMENT_FRACTION = 0.25

#: Below this, an attachment is noise: the brief already says more than the
#: material would, and the material is small enough that the worker could have
#: quoted the relevant lines in its one line.
MIN_ATTACHMENT_CHARS = 200

#: A handover that covers this share of the task's words and this share of its
#: length is an echo, not a description. Word overlap catches a light reword;
#: the length ratio keeps a short, genuinely different summary from tripping it.
WHOLE_TASK_OVERLAP = 0.9
WHOLE_TASK_LENGTH = 0.8

_WORD_RE = re.compile(r"[a-z0-9_]+")
_ATTACH_HEADER = "\n\nThe material this refers to, included verbatim:\n\n"
# `attach_material` appends a short "[truncated — N characters omitted]" note
# when it cuts. Reserve room for it so the final request stays under the cap.
_TRUNCATION_RESERVE = 64


@dataclass(frozen=True)
class HandoverCheck:
    """The verdict on one handover, with the numbers that produced it."""

    ok: bool
    reason: str
    chars: int
    detail: str = ""

    @property
    def refused(self) -> bool:
        return not self.ok


def _normalise(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().casefold()


def _words(text: str) -> set[str]:
    return set(_WORD_RE.findall(text.casefold()))


def is_whole_task(handover: str, task: str) -> bool:
    """True when the handover forwards the task instead of describing it.

    Three shapes count: an exact copy, a handover that contains the entire
    (non-trivial) task, and a light reword that keeps nearly all of the task's
    words at nearly its length. The last one exists because "summarise this"
    with a comma moved is still the whole task.
    """
    h = _normalise(handover)
    t = _normalise(task)
    if not h or not t:
        return False
    if h == t:
        return True
    if len(t) >= 80 and t in h:
        return True
    if len(h) < WHOLE_TASK_LENGTH * len(t):
        return False
    task_words = _words(t)
    if not task_words:
        return False
    covered = len(task_words & _words(h)) / len(task_words)
    return covered >= WHOLE_TASK_OVERLAP


def check_handover(task: str, handover: str) -> HandoverCheck:
    """Can this handover leave? Empty, whole-task and over-cap text cannot."""
    text = handover.strip()
    if not text:
        return HandoverCheck(
            ok=False,
            reason="empty_brief",
            chars=0,
            detail="the worker wrote no handover, so there is nothing to send",
        )
    if len(text) > MAX_HANDOVER_CHARS:
        return HandoverCheck(
            ok=False,
            reason="handover_too_large",
            chars=len(text),
            detail=f"{len(text)} characters exceeds the {MAX_HANDOVER_CHARS}-character cap",
        )
    if is_whole_task(text, task):
        return HandoverCheck(
            ok=False,
            reason="whole_task",
            chars=len(text),
            detail="the handover repeats the whole task instead of describing a slice of it",
        )
    return HandoverCheck(ok=True, reason="ok", chars=len(text))


def attachment_budget(task: str, brief: str) -> int:
    """How many characters of referenced material may be attached, or 0.

    The budget is the smaller of the room left under `MAX_HANDOVER_CHARS` and a
    quarter of the task. A task small enough that a quarter is below
    `MIN_ATTACHMENT_CHARS` gets no attachment at all: at that size the material
    is the task, and attaching it would defeat the rule this module exists to
    enforce.
    """
    if not task:
        # No task text to compare against (a harness turn with only system
        # messages). There is no whole-task risk, but there is still a cap.
        return max(0, MAX_HANDOVER_CHARS - len(brief) - len(_ATTACH_HEADER) - _TRUNCATION_RESERVE)
    room = MAX_HANDOVER_CHARS - len(brief) - len(_ATTACH_HEADER) - _TRUNCATION_RESERVE
    fraction = int(len(task) * MAX_ATTACHMENT_FRACTION)
    budget = min(room, fraction)
    if budget < MIN_ATTACHMENT_CHARS:
        return 0
    # Never the whole thing, even when the fraction arithmetic rounds past it.
    return max(0, min(budget, len(task) - 1))


def handover_nudge(reason: str) -> str:
    """What the worker is told after a refused handover.

    One corrective turn, bounded by `WorkerState.rebriefed`. If the worker still
    cannot produce a thin handover, the task stays and the user is told — the
    router never trims a brief itself, because a mechanically cut paragraph
    asks a specialist to act on a request nobody wrote.
    """
    if reason == "empty_brief":
        what = (
            "Your DELEGATE line carried no task. The external model receives only that one\n"
            "line, so an empty handover sends it nothing."
        )
    elif reason == "handover_too_large":
        what = (
            f"Your DELEGATE line is longer than the {MAX_HANDOVER_CHARS}-character handover\n"
            "cap. The whole task never leaves this machine."
        )
    else:
        what = (
            "Your DELEGATE line repeated the whole task. The external model must never\n"
            "receive the whole task — only the thin part it needs."
        )
    return (
        f"{what}\n"
        "\n"
        "Either answer the request yourself, or write one DELEGATE line that describes only\n"
        "the specific piece a specialist must solve. Keep it under a short paragraph and do\n"
        "not paste the user's request. If you cannot do either, say plainly what you could\n"
        "not do and why; nothing will be sent."
    )


__all__ = [
    "MAX_ATTACHMENT_FRACTION",
    "MAX_HANDOVER_CHARS",
    "MIN_ATTACHMENT_CHARS",
    "WHOLE_TASK_LENGTH",
    "WHOLE_TASK_OVERLAP",
    "HandoverCheck",
    "attachment_budget",
    "check_handover",
    "handover_nudge",
    "is_whole_task",
]
