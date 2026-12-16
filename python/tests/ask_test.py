"""ASK/AID competency-aid tests — envelope parsing, worker auto-ask, teacher
chain, knowledge recall, budgets, user-ask, validation, audit."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta

import pytest

from outfall.cli.chat import _ask_args, describe
from outfall.cli.validate import validate_issues
from outfall.contracts import RouterEvent
from outfall.core.decision import canonical_envelope, parse_ask
from outfall.core.knowledge import KnowledgeStore, signature_for
from outfall.core.router import ChatMessagesOptions, Outfall, RouterDeps
from outfall.privacy.crossing import read_crossings

from .helpers import FakeLocal, FakeRemote

TOOL = {
    "type": "function",
    "function": {
        "name": "bash",
        "description": "Run a shell command",
        "parameters": {"type": "object", "properties": {"command": {"type": "string"}}},
    },
}


def _privacy_paths(tmp_path) -> dict:
    return {
        "enabled": True,
        "mode": "redact",
        "blockOnCritical": True,
        "auditLogPath": str(tmp_path / "audit.jsonl"),
        "crossingLogPath": str(tmp_path / "crossings.jsonl"),
    }


def _cfg(tmp_path, **extra) -> str:
    base = {
        "knowledge": {
            "dir": str(tmp_path / "knowledge"),
            "topK": 3,
            "maxNotes": 10,
            "stalenessDays": 30,
        },
        **extra,
    }
    p = str(tmp_path / "config.json")
    with open(p, "w") as f:
        json.dump(base, f)
    return p


def _teacher_cfg(tmp_path, **extra) -> str:
    cfg = {
        "providers": [
            {
                "name": "deepseek",
                "type": "openai-compat",
                "models": ["deepseek-chat"],
                "apiKey": "sk-x",
                "enabled": True,
            }
        ],
        "teacher": {
            "targets": [{"provider": "deepseek", "model": "deepseek-chat"}],
            "maxAsksPerTask": 2,
        },
    }
    cfg.update(extra)
    return _cfg(tmp_path, **cfg)


ASK_LINE = 'ASK {"goal":"find weather in berlin","tools":["web_search"],"attempt":null,"errorClass":null}'


# ---------------------------------------------------------------------------
# Envelope parsing
# ---------------------------------------------------------------------------


def test_parse_ask_valid() -> None:
    parsed = parse_ask(ASK_LINE)
    assert parsed is not None and parsed.ok
    assert parsed.payload == {
        "goal": "find weather in berlin",
        "tools": ["web_search"],
        "attempt": None,
        "errorClass": None,
    }


def test_parse_ask_no_signal() -> None:
    assert parse_ask("just a normal answer") is None
    assert parse_ask("DELEGATE something") is None


def test_parse_ask_ignores_trailing_prose() -> None:
    parsed = parse_ask(ASK_LINE + "\nand then I will wait")
    assert parsed is not None and parsed.ok
    assert parsed.payload is not None
    assert parsed.payload["goal"] == "find weather in berlin"


def test_parse_ask_rejects_bad_payloads() -> None:
    assert parse_ask("ASK not-json").ok is False  # ASK line without JSON → rejected
    assert parse_ask("ASK").ok is False  # bare ASK → rejected
    assert parse_ask('ASK {"tools":["a"]}').ok is False  # missing goal
    assert parse_ask('ASK {"goal":"hi"}').ok is False  # missing tools
    assert parse_ask('ASK {"goal":"x"*301,"tools":["a"]}').ok is False  # goal long
    assert parse_ask('ASK {"goal":"hi","tools":["a"],"secret":"leak"}').ok is False  # extras → reject
    assert parse_ask('ASK {"goal":"hi","tools":["a"],"attempt":42}').ok is False  # wrong type


def test_canonical_envelope_reexports() -> None:
    env = canonical_envelope({"goal": "x", "tools": ["a"], "attempt": None, "errorClass": None})
    assert json.loads(env) == {"goal": "x", "tools": ["a"], "attempt": None, "errorClass": None}


# ---------------------------------------------------------------------------
# Knowledge store
# ---------------------------------------------------------------------------


def test_knowledge_store_write_recall(tmp_path) -> None:
    store = KnowledgeStore(str(tmp_path / "k"), top_k=3, max_notes=10, staleness_days=30)
    sig = store.write("find weather in berlin", ["web_search"], "call web_search", {"provider": "p"})
    assert sig == signature_for("find weather in berlin", ["web_search"])
    notes = store.recall("find weather in Paris", ["web_search"])
    assert len(notes) == 1
    assert notes[0]["instruction"] == "call web_search"
    assert notes[0]["uses"] == 1  # fuzzy recall serves without touching


def test_knowledge_store_stale_not_served(tmp_path) -> None:
    store = KnowledgeStore(str(tmp_path / "k"), top_k=3, max_notes=10, staleness_days=30)
    old = (datetime.now(UTC) - timedelta(days=40)).isoformat().replace("+00:00", "Z")
    os.makedirs(str(tmp_path / "k"), exist_ok=True)
    note = {
        "signature": signature_for("old task", ["a"]),
        "goal": "old task",
        "tools": ["a"],
        "instruction": "stale",
        "source": {},
        "ts": old,
        "uses": 3,
        "last_used": old,
    }
    with open(os.path.join(str(tmp_path / "k"), note["signature"] + ".json"), "w") as f:
        json.dump(note, f)
    assert store.recall("old task", ["a"]) == []


def test_knowledge_store_rotation(tmp_path) -> None:
    store = KnowledgeStore(str(tmp_path / "k"), top_k=3, max_notes=2, staleness_days=30)
    store.write("one", ["a"], "i1")
    store.write("two", ["b"], "i2")
    store.write("three", ["c"], "i3")
    assert len(os.listdir(str(tmp_path / "k"))) == 2


# ---------------------------------------------------------------------------
# Worker auto-ask end to end
# ---------------------------------------------------------------------------


async def test_worker_auto_asks_and_gets_one_recovery_turn(tmp_path) -> None:
    """The worker reaches for a guide on its own, and gets one turn to use it.

    This replaced `test_worker_no_longer_auto_asks`. Auto-ask had been removed
    with the multi-turn loop it depended on, which left Mode 1 reachable only via
    `?ask` — the user had to tell the worker to ask. An untrained worker then
    emitted a bare `DELEGATE` with no reason instead, which is the behaviour the
    worker-identity dataset now trains against.

    The recovery turn is what makes it work: the worker asks, the AID comes back,
    and the worker gets exactly one more turn to act on it. One, not a loop —
    an open-ended tool loop is what burned the iteration budget on a trivial
    question in the first place.
    """
    local = FakeLocal([ASK_LINE, "It's 14C and raining in Berlin."])
    remote = FakeRemote("deepseek", result="call web_search(query='weather berlin')")
    router = await Outfall.init(_teacher_cfg(tmp_path), RouterDeps(local=local, remotes=[remote]))
    result = await router.chat("what's the weather in berlin?")
    await router.stop()

    assert any(ev.type == "ask_sent" for ev in result.events)
    assert any(ev.type == "ask_result" for ev in result.events)
    # The teacher was consulted, then the worker ran a second turn.
    assert len(remote.calls) == 1
    assert len(local.prompt_history) == 2
    # The AID came back as a tool message, so the guide is what the worker saw.
    assert any(m.get("role") == "tool" and "AID" in m.get("content", "")
               for m in local.prompt_history[1])
    # A teacher call happened, so the result must report the crossing.
    assert result.crossed is True
    assert result.crossing is not None


async def test_auto_ask_marks_result_crossed_when_teacher_called(tmp_path) -> None:
    """A recovered auto-ask turn reports the crossing it actually made."""
    cfg = _teacher_cfg(tmp_path, privacy=_privacy_paths(tmp_path))
    local = FakeLocal([ASK_LINE, "It's 14C and raining in Berlin."])
    remote = FakeRemote("deepseek", result="call web_search(query='weather berlin')")
    router = await Outfall.init(cfg, RouterDeps(local=local, remotes=[remote]))
    try:
        result = await router.chat_messages(
            [{"role": "user", "content": "what's the weather in berlin?"}],
            ChatMessagesOptions(target={"mode": "auto"}),
        )
    finally:
        await router.stop()

    assert len(remote.calls) == 1
    assert result.crossed is True
    assert result.crossing is not None
    rows = read_crossings(str(tmp_path / "crossings.jsonl"), limit=50)
    ask_rows = [r for r in rows if r.get("kind") == "ask"]
    assert [r["event"] for r in ask_rows] == ["prepared", "result"]


@pytest.mark.parametrize("target_mode", ["auto", "worker-only"])
async def test_private_prose_ask_never_reaches_teacher_or_ledger(
    tmp_path, target_mode: str
) -> None:
    """P0: a private prose ASK must not reach sanitizer, teacher or ledger."""
    cfg = _teacher_cfg(tmp_path, privacy=_privacy_paths(tmp_path))
    local = FakeLocal([ASK_LINE, "final local answer"])
    remote = FakeRemote("deepseek", result="teacher guide")
    router = await Outfall.init(cfg, RouterDeps(local=local, remotes=[remote]))
    try:
        result = await router.chat_messages(
            [{"role": "user", "content": "private task"}],
            ChatMessagesOptions(target={"mode": target_mode}, private=True),
        )
    finally:
        await router.stop()

    assert remote.calls == []
    assert len(local.prompt_history) == 1
    assert result.private is True
    assert result.crossed is False
    assert "ASK" not in result.text and "goal" not in result.text
    assert "private" in result.text.lower()
    assert read_crossings(str(tmp_path / "crossings.jsonl"), limit=50) == []
    audit = tmp_path / "audit.jsonl"
    assert not audit.exists() or audit.read_text().strip() == ""
    assert not any(ev.type in {"ask_sent", "ask_result", "crossing_recorded"} for ev in result.events)


async def test_forced_local_prose_ask_never_reaches_teacher_or_ledger(tmp_path) -> None:
    """P1: model: local prose ASK must never call the teacher or cross."""
    cfg = _teacher_cfg(tmp_path, privacy=_privacy_paths(tmp_path))
    local = FakeLocal([ASK_LINE, "final local answer"])
    remote = FakeRemote("deepseek", result="teacher guide")
    router = await Outfall.init(cfg, RouterDeps(local=local, remotes=[remote]))
    try:
        result = await router.chat_messages(
            [{"role": "user", "content": "hard task"}],
            ChatMessagesOptions(target={"mode": "worker-only"}),
        )
    finally:
        await router.stop()

    assert remote.calls == []
    assert len(local.prompt_history) == 1
    assert result.crossed is False
    assert "ASK" not in result.text and "goal" not in result.text
    assert "local worker only" in result.text.lower()
    assert read_crossings(str(tmp_path / "crossings.jsonl"), limit=50) == []
    audit = tmp_path / "audit.jsonl"
    assert not audit.exists() or audit.read_text().strip() == ""
    assert not any(ev.type in {"ask_sent", "ask_result", "crossing_recorded"} for ev in result.events)


async def test_forced_local_tool_turn_auto_ask_never_reaches_teacher(tmp_path) -> None:
    """P1: model: local tool turn with autoAsk must not call the teacher."""
    teacher = {
        "targets": [{"provider": "deepseek", "model": "deepseek-chat"}],
        "maxAsksPerTask": 2,
        "autoAsk": "on-tool-error",
    }
    cfg = _teacher_cfg(tmp_path, teacher=teacher, privacy=_privacy_paths(tmp_path))
    local = FakeLocal(["I will handle it myself."])
    remote = FakeRemote("deepseek", result="teacher instruction")
    router = await Outfall.init(cfg, RouterDeps(local=local, remotes=[remote]))
    failed = [{"role": "tool", "tool_call_id": "call_1", "content": "Traceback: boom"}]
    try:
        result = await router.chat_messages(
            [{"role": "user", "content": "fix it"}, *failed],
            ChatMessagesOptions(tools=[TOOL], target={"mode": "worker-only"}),
        )
    finally:
        await router.stop()

    assert remote.calls == []
    assert result.text == "I will handle it myself."
    assert result.crossed is False
    assert read_crossings(str(tmp_path / "crossings.jsonl"), limit=50) == []
    audit = tmp_path / "audit.jsonl"
    assert not audit.exists() or audit.read_text().strip() == ""
    assert not any(ev.type in {"ask_sent", "ask_result", "crossing_recorded"} for ev in result.events)


async def test_auto_ask_is_bounded_to_one_recovery_turn(tmp_path) -> None:
    """Asking again after the guide escalates rather than looping.

    A worker that cannot be satisfied by a guide must not be able to burn the
    iteration budget asking repeatedly — that failure is why the original loop
    was deleted.

    The second ask is the end of the road for the teacher path. It used to
    escalate into a frontier call; now it stops, because the worker authored no
    handover. Silence is not permission to forward the task.
    """
    local = FakeLocal([ASK_LINE, ASK_LINE, ASK_LINE])
    remote = FakeRemote("deepseek", result="call web_search(query='weather berlin')")
    router = await Outfall.init(_teacher_cfg(tmp_path), RouterDeps(local=local, remotes=[remote]))
    result = await router.chat("what's the weather in berlin?")
    await router.stop()

    assert len(local.prompt_history) == 2  # asked, recovered once, then stopped
    # Only the teacher was called. The second ASK has no worker-authored
    # handover, so it cannot become a frontier call — that is the boundary this
    # path used to cross by falling back to the conversation.
    assert len(remote.calls) == 1
    assert "no handover" in result.text.lower()
    assert "ASK" not in result.text


async def test_malformed_ask_falls_through_instead_of_looping(tmp_path) -> None:
    """A bad envelope is reported and ignored; the request does not leak.

    Falling through is the safe direction: the worker stops rather than
    stalling, and the rejected envelope never becomes the answer. With no
    worker-authored handover there is nothing to send, so the task stays.
    """
    # A disallowed field, which parse_ask rejects outright. (An empty `tools`
    # list is *valid* — the envelope just names nothing.)
    local = FakeLocal(
        ['ASK {"goal": "x", "tools": ["bash"], "files": ["/home/dana/acme"]}']
    )
    remote = FakeRemote("deepseek", result="call web_search(query='weather berlin')")
    router = await Outfall.init(_teacher_cfg(tmp_path), RouterDeps(local=local, remotes=[remote]))
    result = await router.chat("what's the weather in berlin?")
    await router.stop()

    assert any(ev.type == "ask_rejected" for ev in result.events)
    assert not any(ev.type == "ask_sent" for ev in result.events)
    assert len(local.prompt_history) == 1  # no recovery turn for a bad envelope
    assert remote.calls == []
    assert "no handover" in result.text.lower()
    assert "ASK" not in result.text


async def test_escalation_after_the_recovery_turn_is_not_lost(tmp_path) -> None:
    """Ask, get the guide, then escalate — the escalation must survive.

    The recovery turn can decide the work still needs a frontier model. That
    brief lands on `state.delegate_brief`, but the outer turn was still holding
    the original `ASK {...}` text, so it fell through the DELEGATE check and
    returned the raw envelope to the user as if it were an answer. The
    escalation vanished with no error anywhere.
    """
    local = FakeLocal([
        ASK_LINE,
        "DELEGATE Explain how to reduce swap thrashing on a Linux host",
    ])
    remote = FakeRemote("deepseek", result="call web_search(query='weather berlin')")
    router = await Outfall.init(_teacher_cfg(tmp_path), RouterDeps(local=local, remotes=[remote]))
    result = await router.chat("what's the weather in berlin?")
    await router.stop()

    assert any(ev.type == "delegation_sent" for ev in result.events)
    # Teacher first, then the frontier. They share a provider in this config, so
    # the delegation is the *last* call.
    assert len(remote.calls) == 2
    frontier_payload = json.dumps(remote.calls[-1]["messages"])
    assert "swap thrashing" in frontier_payload
    # And the ASK envelope was never handed to the user as prose.
    assert "ASK" not in result.text
    assert "goal" not in result.text


async def test_user_ask_round_trip_writes_knowledge(tmp_path) -> None:
    """The surviving teacher path: envelope, privacy, audit, knowledge note."""
    local = FakeLocal(["worker would answer this but must not"])
    remote = FakeRemote("deepseek", result="call web_search(query='weather berlin')")
    router = await Outfall.init(_teacher_cfg(tmp_path), RouterDeps(local=local, remotes=[remote]))
    result = await router.chat_messages(
        [{"role": "user", "content": "find weather in berlin"}],
        ChatMessagesOptions(target={"mode": "ask"}),
    )
    await router.stop()

    assert result.text.startswith("[teacher deepseek/deepseek-chat]")
    assert len(remote.calls) == 1
    sent = remote.calls[0]["messages"]
    assert sent[0]["role"] == "system" and "teacher" in sent[0]["content"].lower()
    payload = json.loads(sent[1]["content"].split("ASK envelope: ", 1)[1].split("\n", 1)[0])
    # No tools are allow-listed here, so the envelope carries no tool names.
    assert payload == {"goal": "find weather in berlin", "tools": [], "attempt": None, "errorClass": None}

    kinds = [ev.type for ev in result.events]
    assert "ask_sent" in kinds and "ask_result" in kinds

    notes = router._knowledge.recall("find weather in berlin", [])  # type: ignore[union-attr]
    assert len(notes) == 1


async def test_second_user_ask_served_from_knowledge(tmp_path) -> None:
    local = FakeLocal(["never"])
    remote = FakeRemote("deepseek", result="some instruction")
    router = await Outfall.init(_teacher_cfg(tmp_path), RouterDeps(local=local, remotes=[remote]))
    first = await router.chat_messages(
        [{"role": "user", "content": "find weather in berlin"}],
        ChatMessagesOptions(target={"mode": "ask"}),
    )
    second = await router.chat_messages(
        [{"role": "user", "content": "find weather in berlin"}],
        ChatMessagesOptions(target={"mode": "ask"}),
    )
    await router.stop()

    assert first.text.startswith("[teacher deepseek/deepseek-chat]")
    assert second.text.startswith("[local knowledge]")
    assert "teacher not consulted" in second.text
    assert len(remote.calls) == 1  # second ask served locally
    assert any(ev.type == "knowledge_hit" for ev in second.events)
    assert router.ask_stats()["knowledgeHits"] == 1


async def test_user_ask_without_teacher_is_rejected(tmp_path) -> None:
    """No teacher configured → the ask is rejected, not silently faked."""
    local = FakeLocal(["never"])
    remote = FakeRemote("deepseek", result="nope")
    router = await Outfall.init(
        _cfg(
            tmp_path,
            providers=[
                {
                    "name": "deepseek",
                    "type": "openai-compat",
                    "models": ["deepseek-chat"],
                    "apiKey": "sk-x",
                    "enabled": True,
                }
            ],
        ),
        RouterDeps(local=local, remotes=[remote]),
    )
    result = await router.chat_messages(
        [{"role": "user", "content": "hard task"}],
        ChatMessagesOptions(target={"mode": "ask"}),
    )
    await router.stop()
    assert "ASK failed" in result.text
    assert len(remote.calls) == 0
    assert any(ev.type == "ask_rejected" for ev in result.events)


async def test_user_ask_serves_local_knowledge_with_no_teacher(tmp_path) -> None:
    """Knowledge recall is local, so it must not be gated on a remote existing.

    This path bailed out before recall whenever no provider was configured, which
    made "no remote" look like "no answer exists at all" even when the machine
    already had the lesson cached.
    """
    cfg = _cfg(tmp_path)
    kdir = str(tmp_path / "knowledge")
    os.makedirs(kdir, exist_ok=True)
    KnowledgeStore(kdir, top_k=3, max_notes=10, staleness_days=30).write(
        "find weather in berlin", [], "check the weather app"
    )

    local = FakeLocal(["never"])
    router = await Outfall.init(cfg, RouterDeps(local=local))
    result = await router.chat_messages(
        [{"role": "user", "content": "find weather in berlin"}],
        ChatMessagesOptions(target={"mode": "ask"}),
    )
    await router.stop()

    assert result.text.startswith("[local knowledge]")
    assert "check the weather app" in result.text
    # There is no teacher here, so do not point at `force` — it would do nothing.
    assert "force" not in result.text
    assert len(local.prompt_history) == 0


async def test_ask_with_no_teacher_falls_back_to_the_worker(tmp_path) -> None:
    """A worker that asks a teacher who does not exist still gets answered.

    Previously the request surfaced as "no remote provider is configured", a 500
    for a question the local worker was supposed to handle on its own.
    """
    local = FakeLocal(['ASK {"goal": "find weather"}', "I handle it here: check the weather app."])
    router = await Outfall.init(_cfg(tmp_path), RouterDeps(local=local))
    result = await router.chat_messages([{"role": "user", "content": "find weather"}])
    await router.stop()

    assert result.text == "I handle it here: check the weather app."
    assert not any(ev.type == "error" for ev in result.events)
    # The ask was attempted and reported — then the worker answered itself.
    assert any(ev.type == "ask_rejected" for ev in result.events)


# ---------------------------------------------------------------------------
# User-ask
# ---------------------------------------------------------------------------


async def test_user_ask_goes_to_teacher(tmp_path) -> None:
    local = FakeLocal(["worker would answer this but must not"])
    remote = FakeRemote("deepseek", result="use TOOL web_search with the city name")
    router = await Outfall.init(_teacher_cfg(tmp_path), RouterDeps(local=local, remotes=[remote]))
    result = await router.chat_messages(
        [{"role": "user", "content": "how do i find weather?"}],
        ChatMessagesOptions(target={"mode": "ask"}),
    )
    await router.stop()

    assert result.text.startswith("[teacher deepseek/deepseek-chat]")
    assert len(remote.calls) == 1
    assert len(local.prompt_history) == 0  # worker never ran


async def test_user_ask_force_hits_teacher_despite_knowledge(tmp_path) -> None:
    local = FakeLocal(["never"])
    remote = FakeRemote("deepseek", result="instruction v2")
    router = await Outfall.init(_teacher_cfg(tmp_path), RouterDeps(local=local, remotes=[remote]))
    await router.chat_messages(
        [{"role": "user", "content": "how do i find weather?"}],
        ChatMessagesOptions(target={"mode": "ask"}),
    )
    result = await router.chat_messages(
        [{"role": "user", "content": "how do i find temperature?"}],
        ChatMessagesOptions(target={"mode": "ask", "force": True}),
    )
    await router.stop()

    assert result.text.startswith("[teacher deepseek/deepseek-chat]")
    assert len(remote.calls) == 2  # knowledge skipped under force, new envelope bypasses cache


# ---------------------------------------------------------------------------
# Events → CLI describe
# ---------------------------------------------------------------------------


def test_describe_ask_events() -> None:
    def ev(t: str, data: dict) -> RouterEvent:
        return RouterEvent(type=t, timestamp="t", data=data)

    assert describe(ev("ask_sent", {"goal": "g", "provider": "p", "model": "m"})) == "[ask] g -> p/m"
    assert (
        describe(ev("ask_rejected", {"reason": "no teacher target available"}))
        == "[ask] rejected: no teacher target available"
    )
    assert describe(ev("knowledge_hit", {"signature": "s", "uses": 1})) == "[knowledge] s (uses 1)"
    assert describe(ev("ask_result", {"cache": True})) == "[ask] served from session cache"


def test_ask_args_parser() -> None:
    assert _ask_args("?ask how do I search") == ("how do I search", False)
    assert _ask_args("?ask force tell me everything") == ("tell me everything", True)
    assert _ask_args("?ask") is None
    assert _ask_args("normal message") is None


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------


async def test_validate_issues_teacher(tmp_path) -> None:
    cfg = _cfg(
        tmp_path,
        teacher={
            "targets": [{"provider": "ghost", "model": "m", "fallback": [{"provider": "also-ghost", "model": "b"}]}],
            "maxAsksPerTask": 2,
        },
    )
    router = await Outfall.init(cfg)
    issues = validate_issues(router)
    await router.stop()
    joined = "\n".join(issues)
    assert 'teacher target "ghost/m": provider "ghost" is not configured' in joined
    assert 'fallback provider "also-ghost" is not configured' in joined


async def test_validate_issues_teacher_empty(tmp_path) -> None:
    router = await Outfall.init(_cfg(tmp_path, teacher={"targets": [], "maxAsksPerTask": 2}))
    issues = validate_issues(router)
    await router.stop()
    assert "teacher configured but has no targets" in "\n".join(issues)


# ---------------------------------------------------------------------------
# Audit
# ---------------------------------------------------------------------------


async def test_ask_writes_audit_entry(tmp_path) -> None:
    """Teacher traffic is audited, so an ask is a recorded outbound event."""
    audit_path = str(tmp_path / "audit.jsonl")
    cfg = _teacher_cfg(
        tmp_path,
        privacy={"enabled": True, "mode": "rewrite", "blockOnCritical": True, "auditLogPath": audit_path},
    )
    local = FakeLocal(["never"])
    remote = FakeRemote("deepseek", result="instruction")
    router = await Outfall.init(cfg, RouterDeps(local=local, remotes=[remote]))
    await router.chat_messages(
        [{"role": "user", "content": "task"}],
        ChatMessagesOptions(target={"mode": "ask"}),
    )
    await router.stop()

    with open(audit_path) as f:
        lines = [json.loads(line) for line in f if line.strip()]
    ask_entries = [e for e in lines if e.get("kind") == "ask"]
    assert len(ask_entries) == 1
    assert ask_entries[0]["sentKeys"] == ["goal", "tools"]
    assert ask_entries[0]["targetProvider"] == "deepseek"


async def test_ask_bookkeeping_caches_are_bounded(tmp_path) -> None:
    """A long-lived gateway must not grow ASK state per task id forever.

    Both maps are caches (the envelope dedupe and the per-task ask counter), so
    eviction only costs a repeated ask — never correctness.
    """
    from outfall.core.router import ASK_CACHE_MAX, ASK_COUNTS_MAX

    router = await Outfall.init(_cfg(tmp_path))
    try:
        for i in range(ASK_COUNTS_MAX + 5):
            router._remember_ask_count(f"task-{i}", 1)
        assert len(router._ask_counts) == ASK_COUNTS_MAX
        assert "task-0" not in router._ask_counts
        assert f"task-{ASK_COUNTS_MAX + 4}" in router._ask_counts

        for i in range(ASK_CACHE_MAX + 5):
            router._remember_ask_answer(f"env-{i}", f"id-{i}")
        assert len(router._ask_cache) == ASK_CACHE_MAX
        assert "env-0" not in router._ask_cache
        assert f"env-{ASK_CACHE_MAX + 4}" in router._ask_cache
    finally:
        await router.stop()
