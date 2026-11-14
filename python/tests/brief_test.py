"""Phase 4 — a delegation brief that cannot travel.

`docs/WORKER-MODES.md` §5 fixed authorship (the brief is what crosses the
boundary) and named the risk it left behind: **the brief must be
self-sufficient**. A worker that writes "summarise the document I gave you"
sends a request the external model cannot act on, because the document stayed
on this machine. Nothing failed when that happened — the provider was called,
billed, and answered about a document it never saw.

The plan of record was a worker-prompt change validated against a real model,
which is why it stayed open: that needs a GPU and cannot be eyeballed
(`docs/history/HANDOFF.md` §7b). `core/brief.py` takes the route the privacy gate already
took — ask in the prompt, check deterministically, repair without the model —
and the check is decidable from text, which is what these tests exercise.

The repair splits on what the protocol allows, and that split is the thing most
worth pinning here: a `DELEGATE` line is **one line**
(`decision.extract_delegate_reason` matches `(.+)$` under `re.MULTILINE`), so a
worker cannot paste a document into its brief however it is asked. When the
material is here the router attaches it; only when there is nothing to attach is
the worker given a turn.
"""

from __future__ import annotations

import pytest

from outfall.core.brief import (
    CARRIED_RATIO,
    MAX_ATTACHMENT_CHARS,
    attach_material,
    brief_nudge,
    inspect_brief,
    outward_reference,
    payload_of,
)
from outfall.core.decision import extract_delegate_reason
from outfall.core.router import Outfall, RouterDeps

from .helpers import FakeLocal, FakeRemote


def _cfg_path(tmp_path) -> str:
    return str(tmp_path / "config.json")


def _lease(clauses: int = 12) -> str:
    return "\n".join(
        f"clause {i}: the tenant shall maintain the premises in good repair." for i in range(clauses)
    )


def _conversation(material: str) -> list[dict]:
    return [{"role": "user", "content": f"summarise this lease:\n{material}"}]


# ---------------------------------------------------------------------------
# outward_reference — does the brief point at something it did not bring?
# ---------------------------------------------------------------------------

DANGLING_BRIEFS = (
    "summarise the document I gave you",
    "summarise the document the user provided",
    "review this file and list the bugs",
    "explain the traceback above",
    "fix the attached log's root cause",
    "refactor my script so it streams",
    "translate the following text into German",
    "review the above diff for security problems",
    "summarise these logs",
    "review the code I pasted earlier and find the race",
    "review the deploy notes I pasted and flag anything unsafe",
    "proofread it",
)


@pytest.mark.parametrize("brief", DANGLING_BRIEFS)
def test_a_reference_to_absent_material_is_found(brief: str) -> None:
    assert outward_reference(brief) is not None


#: Briefs a stranger can act on. These are the expensive half of the check: a
#: false positive here attaches material the remote did not need, or spends a
#: local worker turn on a brief that was fine, so the patterns are deliberately
#: narrow — "the file" on its own does not fire, because it reads as a generic
#: description often enough to be ambiguous.
SELF_SUFFICIENT_BRIEFS = (
    "write a haiku about a migrating zebrafish",
    "refactor an authentication module that sends full card numbers to a payments API",
    "draft an apology email about a delayed shipment",
    "explain why a Python generator holds a reference to its frame",
    "write a SQL query returning the top five customers by revenue per region",
    "fix the error in a Python function that parses ISO 8601 dates and drops the timezone",
    "write unit tests for a retry decorator with exponential backoff",
    "design a schema for a multi-tenant audit log with per-tenant retention",
    "fix the grammar in this sentence: thanks for you're order, we ship it tommorow",
)


@pytest.mark.parametrize("brief", SELF_SUFFICIENT_BRIEFS)
def test_a_brief_a_stranger_can_act_on_is_left_alone(brief: str) -> None:
    assert outward_reference(brief) is None


def test_the_phrase_names_the_missing_material_not_the_verb() -> None:
    """The phrase is quoted back to the worker, so it has to be the useful half.

    A leftmost-match rule returns "review this" for this brief, which tells the
    worker nothing. The families are consulted in order instead, so the one that
    names what is missing wins.
    """
    assert outward_reference("review this file and list the bugs") == "this file"


# ---------------------------------------------------------------------------
# The protocol constraint the repair is built around
# ---------------------------------------------------------------------------


def test_a_brief_cannot_carry_more_than_one_line() -> None:
    """Why the material is attached rather than demanded from the worker.

    `DELEGATE` is one line by construction, so a worker instructed to paste a
    document into its brief loses everything after the first newline. The nudge
    asks for a quote on one line, which is achievable; asking for a pasted file
    would not be.
    """
    document = _lease(8)
    brief = extract_delegate_reason(f"DELEGATE summarise this lease:\n{document}")
    assert brief == "summarise this lease:"
    assert "clause 0" not in brief


# ---------------------------------------------------------------------------
# payload_of — is there anything it could be pointing at?
# ---------------------------------------------------------------------------


def test_the_largest_material_wins_not_the_latest() -> None:
    """What a brief fails to carry is what was too big to describe."""
    messages = [
        {"role": "user", "content": _lease(20)},
        {"role": "assistant", "content": "ok"},
        {"role": "user", "content": "and now also check the indemnity clause for liability caps"},
    ]
    payload = payload_of(messages)
    assert payload is not None
    assert "clause 19" in payload.text


def test_a_fenced_block_is_material_whatever_surrounds_it() -> None:
    """The shape a harness uses to paste a file."""
    messages = [{"role": "user", "content": "why does this fail?\n```python\n" + "x = 1\n" * 40 + "```\nthanks"}]
    payload = payload_of(messages)
    assert payload is not None
    assert payload.kind == "fence"
    assert "thanks" not in payload.text


def test_a_short_question_is_not_material() -> None:
    assert payload_of([{"role": "user", "content": "what is 2 + 2?"}]) is None


def test_a_tool_result_is_material() -> None:
    """A harness that fetched the document is the same situation as a paste."""
    messages = [
        {"role": "user", "content": "summarise it"},
        {"role": "tool", "content": _lease(20)},
    ]
    assert payload_of(messages) is not None


def test_the_workers_own_turns_are_not_material() -> None:
    """An attachment is something the caller brought, not what the worker said."""
    messages = [
        {"role": "system", "content": _lease(20)},
        {"role": "assistant", "content": _lease(20)},
        {"role": "user", "content": "go on"},
    ]
    assert payload_of(messages) is None


def test_router_injected_text_is_never_material() -> None:
    """The bug this argument exists for.

    A corrective turn is appended as a `user` message, because that is where the
    worker reads. `brief_nudge()` is several hundred characters, so without the
    exclusion it qualifies as material, becomes the largest payload in a short
    conversation, and gets attached to the outbound request — the router's own
    instructions mailed to a frontier model as the document to summarise.
    """
    nudge = brief_nudge("the document I gave you")
    assert len(nudge) > 280, "if the nudge got short this test stopped testing anything"
    messages = [
        {"role": "user", "content": "summarise the attachment"},
        {"role": "assistant", "content": "DELEGATE summarise the document I gave you"},
        {"role": "user", "content": nudge},
    ]
    assert payload_of(messages) is not None, "without the exclusion, the nudge is the payload"
    assert payload_of(messages, [nudge]) is None


def test_non_string_content_is_ignored() -> None:
    """Multimodal content arrives as a list; it is not text to attach."""
    assert payload_of([{"role": "user", "content": [{"type": "text", "text": _lease(20)}]}]) is None


# ---------------------------------------------------------------------------
# inspect_brief — the verdict, and which repair it selects
# ---------------------------------------------------------------------------


def test_a_brief_pointing_at_material_that_is_here_is_attachable() -> None:
    check = inspect_brief("summarise the document I gave you", _conversation(_lease()))
    assert not check.travels
    assert check.attachable
    assert not check.rewritable
    assert check.payload is not None
    assert check.to_event()["materialChars"] == check.payload.chars


def test_a_brief_pointing_at_nothing_we_hold_is_the_workers_to_fix() -> None:
    """A short paste the worker gestured at instead of quoting.

    There is no block to attach, and short content does fit on one line, so the
    worker is the only available repair.
    """
    check = inspect_brief(
        "proofread it",
        [{"role": "user", "content": "proofread: thanks for you're order, we ship it tommorow"}],
    )
    assert not check.travels
    assert check.rewritable
    assert not check.attachable


def test_a_brief_that_pasted_the_material_is_not_touched() -> None:
    """The point of the whole exercise: a worker that carried the content."""
    material = _lease()
    check = inspect_brief(f"summarise this lease:\n{material}", _conversation(material))
    assert check.carried
    assert check.travels
    assert not check.attachable


def test_quoting_one_significant_line_counts_as_carrying_it() -> None:
    """A worker that extracts the relevant line has authored a usable request."""
    material = "\n".join(["noise " * 20, "ERROR: cannot serialise a datetime without a timezone", "noise " * 20])
    check = inspect_brief(
        "explain the error above: ERROR: cannot serialise a datetime without a timezone",
        [{"role": "user", "content": material}],
    )
    assert check.carried
    assert check.travels


def test_a_paraphrase_of_most_of_the_material_counts_as_carrying_it() -> None:
    """`CARRIED_RATIO` is loose on purpose — a false "carried" only means we
    trust the worker, which is the state the product is in today anyway."""
    material = _lease()
    brief = "x" * int(len(material) * CARRIED_RATIO + 1)
    assert inspect_brief(f"summarise this: {brief}", _conversation(material)).travels


def test_an_empty_brief_is_not_a_verdict() -> None:
    """No brief means nobody authored anything; `_delegate` has its own path."""
    check = inspect_brief("   ", _conversation(_lease()))
    assert check.travels
    assert check.phrase is None


# ---------------------------------------------------------------------------
# attach_material
# ---------------------------------------------------------------------------


def test_the_brief_stays_first_and_stays_the_request() -> None:
    material = _lease()
    check = inspect_brief("summarise the document I gave you", _conversation(material))
    assert check.payload is not None
    out, omitted = attach_material("summarise the document I gave you", check.payload)
    assert omitted == 0
    assert out.startswith("summarise the document I gave you")
    assert "clause 11" in out


def test_an_oversized_paste_is_truncated_visibly() -> None:
    """Silently handing a model four fifths of a contract is worse than saying so."""
    material = "y" * (MAX_ATTACHMENT_CHARS + 5_000)
    check = inspect_brief("summarise the document I gave you", _conversation(material))
    assert check.payload is not None
    out, omitted = attach_material("summarise the document I gave you", check.payload)
    assert omitted > 0
    assert f"{omitted} characters omitted" in out
    assert len(out) < check.payload.chars


def test_the_nudge_quotes_the_phrase_back() -> None:
    """"Your brief is vague" teaches nothing; naming the phrase names the fix."""
    nudge = brief_nudge("the document I gave you")
    assert "the document I gave you" in nudge
    assert "DELEGATE" in nudge


# ---------------------------------------------------------------------------
# What the router does with the verdict
# ---------------------------------------------------------------------------


async def test_material_the_brief_pointed_at_is_attached(tmp_path) -> None:
    """The floor. The alternative is paying a frontier model to answer about a
    document it was never sent.

    No corrective turn is spent: the worker could not have carried a multi-line
    lease on its one line, so there is nothing to ask it for.
    """
    material = _lease()
    local = FakeLocal(["DELEGATE summarise the document I gave you"])
    remote = FakeRemote("claude")
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(local=local, remotes=[remote]))

    result = await router.chat_messages(_conversation(material))

    assert len(local.prompt_history) == 1, "the protocol made the brief incomplete, not the worker"
    sent = "\n".join(m["content"] for m in remote.calls[0]["messages"])
    # A slice, not the document: the first clauses cross, the last ones stay.
    assert "clause 0" in sent, "the slice has to be enough to act on"
    assert "clause 11" not in sent, "the whole document must not leave"
    assert sent.index("summarise the document") < sent.index("clause 0"), "the brief stays the request"
    attached = [e for e in result.events if e.type == "brief_incomplete"]
    assert len(attached) == 1
    assert attached[0].data["action"] == "attached"
    assert attached[0].data["attachedChars"] <= len(_conversation(material)[0]["content"]) // 4
    assert attached[0].data["omittedChars"] > 0
    assert attached[0].data["phrase"]


async def test_a_brief_with_nothing_to_attach_gets_the_worker_one_more_turn(tmp_path) -> None:
    """The preferred outcome: the worker authors a usable brief itself.

    Less data crosses the boundary than an attachment would send, and the
    authorship invariant stays intact.
    """
    local = FakeLocal(
        [
            "DELEGATE proofread it",
            "DELEGATE correct the grammar in a short shipping-delay note from a customer",
        ]
    )
    remote = FakeRemote("claude")
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(local=local, remotes=[remote]))

    result = await router.chat_messages(
        [{"role": "user", "content": "proofread: thanks for you're order, we ship it tommorow"}]
    )

    assert len(local.prompt_history) == 2, "the worker should have been given a corrective turn"
    sent = "\n".join(m["content"] for m in remote.calls[0]["messages"])
    assert "shipping-delay note" in sent
    assert "The material this refers to" not in sent, "the worker fixed it; nothing should be attached"
    rewrites = [e for e in result.events if e.type == "brief_incomplete"]
    assert len(rewrites) == 1
    assert rewrites[0].data["action"] == "rewrite"
    assert rewrites[0].data["phrase"] == "proofread it"


async def test_the_corrective_turn_is_bounded_to_one(tmp_path) -> None:
    """A worker that points outward twice gets no third turn and no crossing.

    With nothing to attach there is no deterministic repair left. The old
    behaviour sent the brief as written; that is now refused, because a brief
    that still points at material it did not carry is not a usable request. The
    task stays and the user is told.
    """
    local = FakeLocal(["DELEGATE proofread it", "DELEGATE proofread it"])
    remote = FakeRemote("claude")
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(local=local, remotes=[remote]))

    result = await router.chat_messages(
        [{"role": "user", "content": "proofread: thanks for you're order, we ship it tommorow"}]
    )

    assert len(local.prompt_history) == 2
    assert remote.calls == []
    assert "could not be acted on" in result.text
    assert any(e.type == "crossing_skipped" for e in result.events)


async def test_a_corrective_turn_can_be_answered_instead_of_delegated(tmp_path) -> None:
    """The nudge offers the worker the other move, and it must be honoured.

    Without this the answer would be discarded and the request delegated
    anyway — the same class of bug as the dropped brief.
    """
    local = FakeLocal(["DELEGATE proofread it", 'It should read "thanks for your order, we ship it tomorrow".'])
    remote = FakeRemote("claude")
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(local=local, remotes=[remote]))

    result = await router.chat_messages(
        [{"role": "user", "content": "proofread: thanks for you're order, we ship it tommorow"}]
    )

    assert "ship it tomorrow" in result.text
    assert remote.calls == [], "the worker answered; nothing should have been delegated"


async def test_a_self_sufficient_brief_is_untouched(tmp_path) -> None:
    """No extra worker turn, no attachment, no event — the common path."""
    local = FakeLocal(["DELEGATE write a haiku about a migrating zebrafish"])
    remote = FakeRemote("claude")
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(local=local, remotes=[remote]))

    result = await router.chat_messages([{"role": "user", "content": "poem please"}])

    assert len(local.prompt_history) == 1
    assert [e for e in result.events if e.type == "brief_incomplete"] == []
    sent = "\n".join(m["content"] for m in remote.calls[0]["messages"])
    assert "The material this refers to" not in sent


async def test_the_callers_other_turns_still_do_not_cross(tmp_path) -> None:
    """An attachment is the material the brief pointed at — not the transcript.

    This is the line between repairing a brief and reverting to forwarding the
    conversation, which is the bug `WORKER-MODES.md` §5 was written about.
    """
    material = _lease()
    local = FakeLocal(["DELEGATE summarise the document I gave you"])
    remote = FakeRemote("claude")
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(local=local, remotes=[remote]))

    await router.chat_messages(
        [
            {"role": "user", "content": f"summarise this lease:\n{material}"},
            {"role": "assistant", "content": "which clauses matter?"},
            {"role": "user", "content": "the ones about PENGUIN9 and my landlord Priya"},
        ]
    )

    sent = "\n".join(m["content"] for m in remote.calls[0]["messages"])
    assert "clause 0" in sent
    assert "clause 4" not in sent, "only a thin slice of the referenced document crosses"
    assert "PENGUIN9" not in sent
    assert "Priya" not in sent


async def test_the_gate_runs_over_attached_material(tmp_path) -> None:
    """An attached document is redacted exactly like an authored brief.

    The floor is underneath both, and this is the test that proves attaching
    material did not route around it.
    """
    material = "\n".join(
        [
            "the staging key is sk-live-6yte96abcdefghijklmnopqrstuvwxyz0123",
            "contact dana@acme-portal.example for the rollback window",
            "deploy notes for the quarter, retained for audit purposes only",
        ]
        + [f"step {i}: restart the ingest workers and wait for the queue to drain." for i in range(10)]
    )
    local = FakeLocal(["DELEGATE review the deploy notes I pasted and flag anything unsafe"])
    remote = FakeRemote("claude")
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(local=local, remotes=[remote]))

    result = await router.chat_messages([{"role": "user", "content": material}])

    sent = "\n".join(m["content"] for m in remote.calls[0]["messages"])
    assert "restart the ingest" in sent, "the material should have been attached"
    assert "sk-live-6yte96abcdefghijklmnopqrstuvwxyz0123" not in sent
    assert "dana@acme-portal.example" not in sent
    gate = [e for e in result.events if e.type == "privacy_sanitized"]
    assert gate and gate[0].data["outcome"] in ("redacted", "generalised")
