"""The escalation policy and Mode 1 on a relay turn.

The policy is pure, so it is tested as a table. Mode 1 on a relay turn is the part
the eval said was missing: two recovery turns were retried blind, because the
harness owns the loop and the worker had no way to ask.
"""

from __future__ import annotations

import json

from outfall.core.escalation import Signals, decide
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


def _cfg(tmp_path, *, auto_ask: str = "on-tool-error", with_teacher: bool = True) -> str:
    body: dict = {
        "privacy": {"enabled": True, "mode": "redact", "blockOnCritical": True},
        "knowledge": {"dir": str(tmp_path / "knowledge"), "topK": 3, "maxNotes": 10, "stalenessDays": 30},
    }
    if with_teacher:
        body["providers"] = [
            {
                "name": "teacher",
                "type": "openai-compat",
                "models": ["t"],
                "apiKey": "sk-x",
                "enabled": True,
            }
        ]
        body["teacher"] = {
            "targets": [{"provider": "teacher", "model": "t"}],
            "maxAsksPerTask": 1,
            "autoAsk": auto_ask,
        }
    p = str(tmp_path / "config.json")
    with open(p, "w") as f:
        json.dump(body, f)
    return p


def _recovery_messages() -> list[dict]:
    call = {"id": "c1", "type": "function", "function": {"name": "bash", "arguments": '{"command":"ls"}'}}
    return [
        {"role": "user", "content": "list the project files"},
        {"role": "assistant", "content": "", "tool_calls": [call]},
        {"role": "tool", "tool_call_id": "c1", "content": "Error: command not found: ls"},
    ]


# ---------------------------------------------------------------------------
# The policy table
# ---------------------------------------------------------------------------


def test_a_recovery_turn_with_a_teacher_borrows_instruction() -> None:
    d = decide(Signals(relay=True, recovered=True, teacher=True))
    assert (d.mode, d.rule) == ("help", "recovery-help")


def test_a_recovery_turn_without_a_teacher_stays_local() -> None:
    d = decide(Signals(relay=True, recovered=True, teacher=False))
    assert (d.mode, d.rule) == ("answer", "recovery-no-teacher")


def test_a_relay_turn_that_did_not_stumble_just_runs() -> None:
    assert decide(Signals(relay=True)).mode == "answer"


def test_a_declared_delegation_is_honoured() -> None:
    d = decide(Signals(declared="delegate"))
    assert (d.mode, d.rule) == ("delegate", "worker-declared")


def test_the_score_is_a_prior_and_never_overrides_an_answer() -> None:
    """The eval showed the estimate is flat; it must not steal the decision."""
    d = decide(Signals(score=0.95, declared="answer"))
    assert d.mode == "answer"
    assert d.rule == "answered-despite-complexity"


def test_the_default_is_an_answer() -> None:
    assert decide(Signals()).rule == "worker-answered"


# ---------------------------------------------------------------------------
# Mode 1 on a relay turn
# ---------------------------------------------------------------------------


async def test_a_failed_tool_gets_a_guide_and_stays_local(tmp_path) -> None:
    teacher = FakeRemote("teacher", result="run `ls -la` instead; the bare name is aliased away")
    local = FakeLocal(["the files are a.py and b.py"])
    router = await Outfall.init(_cfg(tmp_path), RouterDeps(local=local, remotes=[teacher]))
    try:
        res = await router.chat_messages(_recovery_messages(), ChatMessagesOptions(tools=[TOOL]))
    finally:
        await router.stop()

    assert res.helped is True
    # The teacher call was prepared/recorded and did happen, so the result
    # reports the crossing even though the work stays local.
    assert res.crossed is True
    assert res.crossing is not None
    # The guide went to the worker, not to the client.
    prompt = local.prompt_history[0]
    assert any("A teacher returned this instruction" in str(m.get("content")) for m in prompt)

    rows = read_crossings(str(tmp_path / "config.json.crossings.jsonl"), limit=10)
    prepared = [r for r in rows if r["event"] == "prepared"]
    assert prepared and prepared[0]["kind"] == "ask"
    assert prepared[0]["attempt"] == 1


async def test_the_guide_is_bounded_by_max_asks_per_task(tmp_path) -> None:
    teacher = FakeRemote("teacher", result="guide")
    local = FakeLocal(["ok", "ok"])
    router = await Outfall.init(_cfg(tmp_path), RouterDeps(local=local, remotes=[teacher]))
    try:
        opts = ChatMessagesOptions(tools=[TOOL], task_id="one-task")
        await router.chat_messages(_recovery_messages(), opts)
        await router.chat_messages(_recovery_messages(), opts)
    finally:
        await router.stop()
    assert len(teacher.calls) == 1, "maxAsksPerTask=1 means one ask for the task"


async def test_auto_ask_off_means_no_teacher_call(tmp_path) -> None:
    teacher = FakeRemote("teacher", result="guide")
    local = FakeLocal(["retried blind"])
    router = await Outfall.init(
        _cfg(tmp_path, auto_ask="off"), RouterDeps(local=local, remotes=[teacher])
    )
    try:
        res = await router.chat_messages(_recovery_messages(), ChatMessagesOptions(tools=[TOOL]))
    finally:
        await router.stop()
    assert res.helped is False
    assert teacher.calls == []


async def test_the_help_is_recorded_as_a_help_decision(tmp_path) -> None:
    teacher = FakeRemote("teacher", result="guide")
    router = await Outfall.init(
        _cfg(tmp_path), RouterDeps(local=FakeLocal(["ok"]), remotes=[teacher])
    )
    try:
        await router.chat_messages(_recovery_messages(), ChatMessagesOptions(tools=[TOOL]))
    finally:
        await router.stop()

    path = tmp_path / "config.json.decisions.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    assert rows[0]["decision"]["mode"] == "help"
    assert rows[0]["decision"]["reason"] == "recovery-help"
    assert rows[0]["outcome"]["kind"] == "helped"
    assert rows[0]["outcome"]["recovered"] is True
