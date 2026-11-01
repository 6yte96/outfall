"""Shadow decision records (`contracts/decision_record.py`, lens P4).

Three things these tests protect:

1. **No task text in a record.** A shadow log that captured prompts would be a
   second copy of everything the privacy gate exists to protect.
2. **Shadow means shadow.** Writing a record must not change routing; a turn that
   delegated before still delegates.
3. **The signals are the product's.** `recovered` marks a turn that followed a
   failed tool, because that is the observable the escalation policy will use.
"""

from __future__ import annotations

import asyncio
import json
import os
import stat

import httpx
import pytest

from outfall.contracts.decision_record import (
    MAX_DECLARED_CHARS,
    DeclaredAssessment,
    build_decision_record,
    estimate_complexity,
    summarise,
    tool_results_look_failed,
)
from outfall.core.decisions import DecisionLog
from outfall.core.router import ChatMessagesOptions, ChatOptions, Outfall, RouterDeps
from outfall.gateway.gateway import LlmGateway
from outfall.providers.remote.base import IRemoteProvider, ProviderCallOptions, ProviderCallResult

from .helpers import FakeLocal

TOOL = {
    "type": "function",
    "function": {
        "name": "read",
        "description": "Read a file",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
    },
}


class AnsweringRemote(IRemoteProvider):
    type = "openai-compat"

    def __init__(self, name: str = "remote") -> None:
        self.name = name
        self.calls = 0

    async def call(
        self, model: str, messages: list[dict], options: ProviderCallOptions | None = None
    ) -> ProviderCallResult:
        self.calls += 1
        return ProviderCallResult(
            content="an answer from the frontier", model=model, tokens_in=100, tokens_out=50, cost=0.0, latency_ms=1
        )


def _worker(brief: str) -> FakeLocal:
    return FakeLocal([f"DELEGATE {brief}"])


def _config(tmp_path, extra: dict | None = None) -> str:
    body = {
        "privacy": {"enabled": True, "mode": "redact", "blockOnCritical": True},
        **(extra or {}),
    }
    p = str(tmp_path / "config.json")
    with open(p, "w") as f:
        json.dump(body, f)
    return p


def _records(tmp_path) -> list[dict]:
    path = str(tmp_path / "config.json.decisions.jsonl")
    if not os.path.exists(path):
        return []
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


# ---------------------------------------------------------------------------
# The estimate
# ---------------------------------------------------------------------------


def test_a_short_turn_scores_low() -> None:
    est = estimate_complexity([{"role": "user", "content": "hi"}], None)
    assert est.score == 0.0
    assert est.signals == []
    assert est.tools == 0


def test_long_context_deep_history_and_tools_raise_the_score() -> None:
    messages = [{"role": "user", "content": "x" * 4000}]
    messages += [{"role": "user", "content": "more"} for _ in range(9)]
    est = estimate_complexity(messages, [TOOL] * 4)
    assert est.score > 0.5
    assert "long_context" in est.signals
    assert "deep_history" in est.signals
    assert "many_tools" in est.signals


def test_a_failed_tool_result_is_a_signal() -> None:
    messages = [
        {"role": "user", "content": "build it"},
        {"role": "tool", "tool_call_id": "c1", "content": "Error: command not found: cargo"},
    ]
    assert tool_results_look_failed(messages) is True
    est = estimate_complexity(messages, [TOOL])
    assert "tool_error" in est.signals


def test_a_successful_tool_result_is_not_a_signal() -> None:
    messages = [
        {"role": "user", "content": "build it"},
        {"role": "tool", "tool_call_id": "c1", "content": "ok, 3 files changed"},
    ]
    assert tool_results_look_failed(messages) is False
    assert "tool_error" not in estimate_complexity(messages, [TOOL]).signals


# ---------------------------------------------------------------------------
# The record itself
# ---------------------------------------------------------------------------


def test_a_record_never_contains_task_text() -> None:
    secret = "ZEBRAFISH9 the customer is alice@corp.example on settle-01.prod.internal"
    rec = build_decision_record(
        ts="2026-11-01T00:00:00Z",
        task_id="t1",
        messages=[{"role": "user", "content": secret}],
        tools=[TOOL],
        turn_kind="prose",
        mode="delegate",
        reason="worker delegated the work",
        outcome_kind="delegated",
        crossed=True,
        crossing={"crossedChars": 120, "keptFraction": 0.92, "taskChars": 1500, "taskId": "t1"},
    )
    blob = json.dumps(rec.model_dump(by_alias=True))
    assert "ZEBRAFISH9" not in blob
    assert "alice@corp.example" not in blob
    assert "settle-01.prod.internal" not in blob


def test_a_delegated_record_carries_the_brief_tier_and_kept_fraction() -> None:
    rec = build_decision_record(
        ts="2026-11-01T00:00:00Z",
        task_id="t1",
        messages=[{"role": "user", "content": "x"}],
        tools=None,
        turn_kind="prose",
        mode="delegate",
        reason="worker delegated the work",
        outcome_kind="delegated",
        crossed=True,
        crossing={"crossedChars": 246, "keptFraction": 0.919, "taskId": "t1"},
    )
    assert rec.crossing.tier == "brief"
    assert rec.crossing.chars == 246
    assert rec.crossing.keptFraction == 0.919
    assert rec.crossing.ledgerId == "t1"
    assert rec.lesson.candidate is True
    assert rec.lesson.state == "quarantined"


def test_an_answered_record_has_no_crossing_and_no_lesson() -> None:
    rec = build_decision_record(
        ts="2026-11-01T00:00:00Z",
        task_id="t1",
        messages=[{"role": "user", "content": "2+2"}],
        tools=None,
        turn_kind="prose",
        mode="answer",
        reason="worker answered",
        outcome_kind="answered",
    )
    assert rec.crossing.tier is None
    assert rec.crossing.ledgerId is None
    assert rec.lesson.candidate is False
    assert rec.lesson.state == "none"


def test_a_declared_assessment_is_capped() -> None:
    rec = build_decision_record(
        ts="2026-11-01T00:00:00Z",
        task_id="t1",
        messages=[{"role": "user", "content": "x"}],
        tools=None,
        turn_kind="tool",
        mode="help",
        reason="worker asked for instruction",
        outcome_kind="helped",
        declared=DeclaredAssessment(mode="help", why="a" * 5000, confidence=0.4),
    )
    assert rec.selfAssessment.declared is not None
    assert len(rec.selfAssessment.declared.why) == MAX_DECLARED_CHARS


def test_summarise_counts_modes_outcomes_and_candidates() -> None:
    base = {
        "turn": {"kind": "prose", "tools": 0},
        "selfAssessment": {"inferred": {"score": 0.5}},
        "outcome": {"kind": "answered", "recovered": False},
        "lesson": {"candidate": False},
    }
    records = [
        {**base, "decision": {"mode": "answer"}},
        {**base, "decision": {"mode": "delegate"}, "outcome": {"kind": "delegated", "recovered": True},
         "lesson": {"candidate": True}},
    ]
    out = summarise(records)
    assert out["total"] == 2
    assert out["byMode"] == {"answer": 1, "delegate": 1}
    assert out["lessonCandidates"] == 1
    assert out["recovered"] == 1
    assert out["avgComplexity"] == 0.5


# ---------------------------------------------------------------------------
# The writer
# ---------------------------------------------------------------------------


def test_the_log_is_owner_only_and_reads_back(tmp_path) -> None:
    log = DecisionLog(str(tmp_path / "nested" / "decisions.jsonl"))
    rec = build_decision_record(
        ts="2026-11-01T00:00:00Z",
        task_id="t1",
        messages=[{"role": "user", "content": "x"}],
        tools=None,
        turn_kind="prose",
        mode="answer",
        reason="worker answered",
        outcome_kind="answered",
    )
    log.record(rec)
    path = str(tmp_path / "nested" / "decisions.jsonl")
    mode = stat.S_IMODE(os.stat(path).st_mode)
    assert mode == 0o600
    rows = log.read(10)
    assert len(rows) == 1
    assert rows[0]["decision"]["mode"] == "answer"


def test_a_disabled_log_writes_nothing(tmp_path) -> None:
    log = DecisionLog(None)
    assert log.enabled is False
    log.record(
        build_decision_record(
            ts="2026-11-01T00:00:00Z",
            task_id="t1",
            messages=[],
            tools=None,
            turn_kind="prose",
            mode="answer",
            reason="worker answered",
            outcome_kind="answered",
        )
    )
    assert log.read(10) == []


# ---------------------------------------------------------------------------
# Router wiring — the measurement must exist on every exit
# ---------------------------------------------------------------------------


async def test_a_local_answer_is_recorded_as_an_answer(tmp_path) -> None:
    router = await Outfall.init(_config(tmp_path), RouterDeps(local=FakeLocal(["42"])))
    try:
        res = await router.chat("what is 12+30")
        assert "42" in res.text
    finally:
        await router.stop()

    rows = _records(tmp_path)
    assert len(rows) == 1
    assert rows[0]["turn"]["kind"] == "prose"
    assert rows[0]["decision"]["mode"] == "answer"
    assert rows[0]["outcome"]["kind"] == "answered"


async def test_a_tool_turn_is_recorded_as_a_tool_turn(tmp_path) -> None:
    call = {
        "id": "c1",
        "type": "function",
        "function": {"name": "read", "arguments": '{"path": "a"}'},
    }
    from outfall.providers.local.base import GenerateResult

    local = FakeLocal([GenerateResult(text="", tool_calls=[call])])
    router = await Outfall.init(_config(tmp_path), RouterDeps(local=local))
    try:
        await router.chat_messages(
            [{"role": "user", "content": "list files"}], ChatMessagesOptions(tools=[TOOL])
        )
    finally:
        await router.stop()

    rows = _records(tmp_path)
    assert len(rows) == 1
    assert rows[0]["turn"]["kind"] == "tool"
    assert rows[0]["turn"]["tools"] == 1


async def test_a_delegation_is_recorded_with_its_crossing(tmp_path) -> None:
    remote = AnsweringRemote()
    router = await Outfall.init(
        _config(tmp_path), RouterDeps(local=_worker("sketch an exactly-once ledger"), remotes=[remote])
    )
    router.config.delegation = {
        "targets": [{"taskPattern": ".*", "provider": "remote", "model": "m"}],
        "defaults": {"maxCost": 0.1, "maxIterations": 3, "timeoutSec": 120},
    }
    try:
        res = await router.chat("design a distributed settlement system")
        assert res.crossed is True
    finally:
        await router.stop()

    rows = _records(tmp_path)
    assert len(rows) == 1
    assert rows[0]["decision"]["mode"] == "delegate"
    assert rows[0]["outcome"]["kind"] == "delegated"
    assert rows[0]["crossing"]["tier"] == "brief"
    assert rows[0]["crossing"]["ledgerId"]


async def test_a_private_turn_is_recorded_as_stayed(tmp_path) -> None:
    router = await Outfall.init(_config(tmp_path), RouterDeps(local=FakeLocal(["secret answer"])))
    try:
        res = await router.chat("private", ChatOptions(private=True))
        assert res.private is True
    finally:
        await router.stop()

    rows = _records(tmp_path)
    assert rows[0]["outcome"]["kind"] == "stayed"


async def test_recording_does_not_change_routing(tmp_path) -> None:
    """Shadow means shadow: same decision with the log on and off."""
    async def run(enabled: bool) -> tuple[bool, int]:
        remote = AnsweringRemote()
        cfg = _config(tmp_path / ("on" if enabled else "off"), {"decisionLog": {"enabled": enabled}})
        router = await Outfall.init(
            cfg, RouterDeps(local=_worker("sketch an exactly-once ledger"), remotes=[remote])
        )
        router.config.delegation = {
            "targets": [{"taskPattern": ".*", "provider": "remote", "model": "m"}],
            "defaults": {"maxCost": 0.1, "maxIterations": 3, "timeoutSec": 120},
        }
        try:
            res = await router.chat("design a distributed settlement system")
            return res.crossed, remote.calls
        finally:
            await router.stop()

    (tmp_path / "on").mkdir()
    (tmp_path / "off").mkdir()
    assert await run(True) == await run(False)


# ---------------------------------------------------------------------------
# The reader
# ---------------------------------------------------------------------------


async def test_the_decisions_endpoint_serves_records_and_a_summary(tmp_path) -> None:
    router = await Outfall.init(_config(tmp_path), RouterDeps(local=FakeLocal(["42"])))
    gw = LlmGateway(router, port=0, auth_token="test-token")
    await gw.start()
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            await client.post(
                f"{gw.url}/v1/chat/completions",
                headers={"Authorization": "Bearer test-token"},
                json={"model": "router", "messages": [{"role": "user", "content": "hi"}]},
            )
            res = await client.get(
                f"{gw.url}/api/decisions?limit=10", headers={"Authorization": "Bearer test-token"}
            )
        assert res.status_code == 200
        body = res.json()
        assert body["enabled"] is True
        assert len(body["records"]) >= 1
        assert body["summary"]["total"] >= 1
        assert body["records"][-1]["decision"]["mode"] == "answer"
    finally:
        await gw.close()
        await router.stop()


# ---------------------------------------------------------------------------
# The declared move — the worker's own statement, recorded not obeyed
# ---------------------------------------------------------------------------


async def test_a_delegation_records_the_workers_own_declaration(tmp_path) -> None:
    remote = AnsweringRemote()
    router = await Outfall.init(
        _config(tmp_path), RouterDeps(local=_worker("sketch an exactly-once ledger"), remotes=[remote])
    )
    router.config.delegation = {
        "targets": [{"taskPattern": ".*", "provider": "remote", "model": "m"}],
        "defaults": {"maxCost": 0.1, "maxIterations": 3, "timeoutSec": 120},
    }
    try:
        await router.chat("design a distributed settlement system")
    finally:
        await router.stop()

    declared = _records(tmp_path)[0]["selfAssessment"]["declared"]
    assert declared["mode"] == "delegate"
    assert declared["why"], "a delegation carries the brief that crossed"
    assert len(declared["why"]) <= MAX_DECLARED_CHARS


async def test_a_local_answer_records_an_answer_declaration(tmp_path) -> None:
    router = await Outfall.init(_config(tmp_path), RouterDeps(local=FakeLocal(["42"])))
    try:
        await router.chat("what is 12+30")
    finally:
        await router.stop()
    assert _records(tmp_path)[0]["selfAssessment"]["declared"]["mode"] == "answer"


async def test_a_tool_turn_has_no_declared_move(tmp_path) -> None:
    """The harness owns a relay turn, so there is no worker move to record."""
    from outfall.providers.local.base import GenerateResult

    call = {"id": "c1", "type": "function", "function": {"name": "read", "arguments": '{"path": "a"}'}}
    local = FakeLocal([GenerateResult(text="", tool_calls=[call])])
    router = await Outfall.init(_config(tmp_path), RouterDeps(local=local))
    try:
        await router.chat_messages([{"role": "user", "content": "list"}], ChatMessagesOptions(tools=[TOOL]))
    finally:
        await router.stop()
    assert _records(tmp_path)[0]["selfAssessment"]["declared"] is None


async def test_a_private_turn_has_no_declared_move(tmp_path) -> None:
    router = await Outfall.init(_config(tmp_path), RouterDeps(local=FakeLocal(["secret"])))
    try:
        await router.chat("private", ChatOptions(private=True))
    finally:
        await router.stop()
    assert _records(tmp_path)[0]["selfAssessment"]["declared"] is None


async def test_the_declaration_is_recorded_but_does_not_change_routing(tmp_path) -> None:
    """D1: a declaration is an opinion, not a command."""
    remote = AnsweringRemote()
    router = await Outfall.init(
        _config(tmp_path), RouterDeps(local=FakeLocal(["answered locally"]), remotes=[remote])
    )
    router.config.delegation = {
        "targets": [{"taskPattern": ".*", "provider": "remote", "model": "m"}],
        "defaults": {"maxCost": 0.1, "maxIterations": 3, "timeoutSec": 120},
    }
    try:
        res = await router.chat("simple question")
        assert res.crossed is False
        assert remote.calls == 0
    finally:
        await router.stop()
    row = _records(tmp_path)[0]
    assert row["decision"]["mode"] == "answer"
    assert row["selfAssessment"]["declared"]["mode"] == "answer"


# ---------------------------------------------------------------------------
# Cancellation and recovery — the two gaps the first eval exposed
# ---------------------------------------------------------------------------


async def test_a_cancelled_turn_is_still_recorded(tmp_path, monkeypatch) -> None:  # noqa: ANN001
    """A client that disconnects must not make the turn vanish from the log.

    In the first 10-task run one hard turn ran past the client timeout and left
    no record at all, so the report silently under-counted the turns that failed.
    """
    router = await Outfall.init(_config(tmp_path), RouterDeps(local=FakeLocal(["x"])))

    async def boom(messages, opts):  # noqa: ANN001, ANN202
        raise asyncio.CancelledError()

    monkeypatch.setattr(router, "_chat_messages", boom)
    with pytest.raises(asyncio.CancelledError):
        await router.chat_messages([{"role": "user", "content": "a hard one"}])
    await router.stop()

    rows = _records(tmp_path)
    assert len(rows) == 1
    assert rows[0]["outcome"]["kind"] == "cancelled"
    assert rows[0]["decision"]["mode"] == "unknown"
    assert rows[0]["taskId"], "a cancelled turn still has the id its caller saw"


async def test_a_turn_after_a_failed_tool_is_marked_recovered(tmp_path) -> None:
    """This is the number Mode 1 exists to move."""
    call = {"id": "c1", "type": "function", "function": {"name": "read", "arguments": '{"path": "a"}'}}
    messages = [
        {"role": "user", "content": "read the file"},
        {"role": "assistant", "content": "", "tool_calls": [call]},
        {"role": "tool", "tool_call_id": "c1", "content": "Error: no such file: a"},
        {"role": "user", "content": "try again"},
    ]
    router = await Outfall.init(_config(tmp_path), RouterDeps(local=FakeLocal(["ok"])))
    try:
        await router.chat_messages(messages, ChatMessagesOptions(tools=[TOOL]))
    finally:
        await router.stop()

    row = _records(tmp_path)[0]
    assert row["outcome"]["recovered"] is True
    assert row["turn"]["kind"] == "tool"
    assert "tool_error" in row["selfAssessment"]["inferred"]["signals"]
