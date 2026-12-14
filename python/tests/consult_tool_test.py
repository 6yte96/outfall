"""The router-injected frontier-consult tool.

The tool is Outfall's, not the harness's: it is appended to the worker's tool
surface, the router intercepts the call, performs the guide crossing (gate +
receipt) and hands the procedure back as a tool result. The harness never sees
the call, which is the authorship rule these tests pin.
"""

from __future__ import annotations

import itertools
import json

import pytest

from outfall.core.consult import (
    CONSULT_TOOL_NAME,
    consult_tool,
    parse_consult_call,
    should_offer,
)
from outfall.core.router import ChatMessagesOptions, Outfall, RouterDeps
from outfall.privacy.crossing import read_crossings
from outfall.providers.local.base import GenerateResult

from .helpers import FakeLocal, FakeRemote

TOOL = {
    "type": "function",
    "function": {
        "name": "bash",
        "description": "Run a shell command",
        "parameters": {"type": "object", "properties": {"command": {"type": "string"}}},
    },
}


def _cfg(tmp_path, *, with_teacher: bool = True) -> str:
    body: dict = {
        "privacy": {"enabled": True, "mode": "redact", "blockOnCritical": True},
        "knowledge": {
            "dir": str(tmp_path / "knowledge"),
            "topK": 3,
            "maxNotes": 10,
            "stalenessDays": 30,
        },
    }
    body["providers"] = [
        {
            "name": "teacher",
            "type": "openai-compat",
            "models": ["t"],
            "apiKey": "sk-x",
            "enabled": True,
        }
    ]
    if with_teacher:
        body["teacher"] = {
            "targets": [{"provider": "teacher", "model": "t"}],
            "maxAsksPerTask": 2,
        }
    p = str(tmp_path / "config.json")
    with open(p, "w") as f:
        json.dump(body, f)
    return p


def _consult(call_id: str = "c1", **arguments) -> dict:
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": CONSULT_TOOL_NAME, "arguments": json.dumps(arguments)},
    }


def _tool_names(local: FakeLocal) -> list[str]:
    assert local.last_options is not None and local.last_options.tools
    return [t["function"]["name"] for t in local.last_options.tools]


# ---------------------------------------------------------------------------
# The pure surface
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("relay", "tools_offered", "can_delegate", "has_teacher"),
    list(itertools.product([False, True], repeat=4)),
)
def test_should_offer_truth_table(
    relay: bool, tools_offered: bool, can_delegate: bool, has_teacher: bool
) -> None:
    assert should_offer(
        relay=relay,
        tools_offered=tools_offered,
        can_delegate=can_delegate,
        has_teacher=has_teacher,
    ) is (relay and tools_offered and can_delegate and has_teacher)


def test_consult_tool_is_a_minimal_function_definition() -> None:
    tool = consult_tool()
    assert tool["type"] == "function"
    fn = tool["function"]
    assert fn["name"] == CONSULT_TOOL_NAME
    assert "frontier" in fn["description"]
    assert fn["parameters"]["required"] == ["question"]
    assert set(fn["parameters"]["properties"]) == {"question", "context"}


def test_parse_consult_call_valid() -> None:
    assert parse_consult_call(_consult(question="how do I fix this?")) == (
        "how do I fix this?",
        "",
    )
    assert parse_consult_call(
        _consult(question="how?", context="the test fails on import")
    ) == ("how?", "the test fails on import")
    # Arguments may already be a parsed object, not JSON text.
    parsed = {
        "id": "c",
        "function": {"name": CONSULT_TOOL_NAME, "arguments": {"question": "q"}},
    }
    assert parse_consult_call(parsed) == ("q", "")


def test_parse_consult_call_rejects_what_it_cannot_use() -> None:
    assert parse_consult_call(_consult(question="ok")) is not None
    # A different tool is not ours.
    assert (
        parse_consult_call(
            {"id": "c", "function": {"name": "bash", "arguments": '{"command": "ls"}'}}
        )
        is None
    )
    # Missing / empty question.
    assert parse_consult_call(_consult(context="no question")) is None
    assert parse_consult_call(_consult(question="   ")) is None
    # Malformed JSON in arguments.
    assert (
        parse_consult_call(
            {"id": "c", "function": {"name": CONSULT_TOOL_NAME, "arguments": "{not json"}}
        )
        is None
    )
    # Wrong types.
    assert parse_consult_call(_consult(question=42)) is None
    assert parse_consult_call(_consult(question="q", context=["x"])) is None


# ---------------------------------------------------------------------------
# The relay turn: the call is intercepted, the harness never sees it
# ---------------------------------------------------------------------------


async def test_a_consult_call_is_crossed_and_the_harness_sees_only_the_answer(
    tmp_path,
) -> None:
    procedure = "Run pytest -q, then read the first traceback line."
    local = FakeLocal(
        [
            GenerateResult(text="", tool_calls=[_consult(question="fix the failing test")]),
            "Here is the fix: add the missing import.",
        ]
    )
    teacher = FakeRemote("teacher", result=procedure)
    router = await Outfall.init(_cfg(tmp_path), RouterDeps(local=local, remotes=[teacher]))
    try:
        res = await router.chat_messages(
            [{"role": "user", "content": "fix the failing test"}],
            ChatMessagesOptions(tools=[TOOL]),
        )
    finally:
        await router.stop()

    # The harness gets the final answer, never the consult call.
    assert res.tool_calls is None
    assert res.text == "Here is the fix: add the missing import."
    # Exactly one teacher call, and the prepared record preceded it.
    assert len(teacher.calls) == 1
    rows = read_crossings(str(tmp_path / "config.json.crossings.jsonl"), limit=50)
    ask_rows = [r for r in rows if r.get("kind") == "ask"]
    assert [r["event"] for r in ask_rows] == ["prepared", "result"]
    assert ask_rows[0]["reason"].startswith("fix the failing test")
    # The worker's second generate saw the procedure as a tool result.
    second_prompt = local.prompt_history[1]
    assert any(
        m.get("role") == "tool" and procedure in str(m.get("content"))
        for m in second_prompt
    )
    # The consult tool was offered last, after the harness's own tool.
    assert _tool_names(local) == ["bash", CONSULT_TOOL_NAME]


async def test_a_second_consult_in_one_turn_is_not_executed(tmp_path) -> None:
    local = FakeLocal(
        [
            GenerateResult(text="", tool_calls=[_consult("c1", question="first")]),
            GenerateResult(text="", tool_calls=[_consult("c2", question="second")]),
        ]
    )
    teacher = FakeRemote("teacher", result="the procedure")
    router = await Outfall.init(_cfg(tmp_path), RouterDeps(local=local, remotes=[teacher]))
    try:
        res = await router.chat_messages(
            [{"role": "user", "content": "do the thing"}],
            ChatMessagesOptions(tools=[TOOL]),
        )
    finally:
        await router.stop()

    assert len(teacher.calls) == 1, "only the first consult may cross"
    assert res.tool_calls is None, "the refused call is never relayed"
    assert "one consult" in res.text


async def test_invalid_consult_arguments_get_a_validation_result(tmp_path) -> None:
    bad = {
        "id": "c1",
        "type": "function",
        "function": {"name": CONSULT_TOOL_NAME, "arguments": "{not json"},
    }
    local = FakeLocal([GenerateResult(text="", tool_calls=[bad]), "I will answer myself."])
    teacher = FakeRemote("teacher", result="unused")
    router = await Outfall.init(_cfg(tmp_path), RouterDeps(local=local, remotes=[teacher]))
    try:
        res = await router.chat_messages(
            [{"role": "user", "content": "do the thing"}],
            ChatMessagesOptions(tools=[TOOL]),
        )
    finally:
        await router.stop()

    assert teacher.calls == []
    assert res.tool_calls is None
    assert res.text == "I will answer myself."
    second_prompt = local.prompt_history[1]
    assert any(
        m.get("role") == "tool" and "arguments are invalid" in str(m.get("content"))
        for m in second_prompt
    )


# ---------------------------------------------------------------------------
# When the tool is not offered
# ---------------------------------------------------------------------------


async def test_private_mode_does_not_offer_the_consult_tool(tmp_path) -> None:
    local = FakeLocal(["local answer"])
    teacher = FakeRemote("teacher", result="unused")
    router = await Outfall.init(_cfg(tmp_path), RouterDeps(local=local, remotes=[teacher]))
    try:
        await router.chat_messages(
            [{"role": "user", "content": "secret task"}],
            ChatMessagesOptions(tools=[TOOL], private=True),
        )
    finally:
        await router.stop()

    assert _tool_names(local) == ["bash"]
    assert teacher.calls == []


async def test_forced_local_does_not_offer_the_consult_tool(tmp_path) -> None:
    local = FakeLocal(["local answer"])
    teacher = FakeRemote("teacher", result="unused")
    router = await Outfall.init(_cfg(tmp_path), RouterDeps(local=local, remotes=[teacher]))
    try:
        await router.chat_messages(
            [{"role": "user", "content": "task"}],
            ChatMessagesOptions(tools=[TOOL], target={"mode": "worker-only"}),
        )
    finally:
        await router.stop()

    assert _tool_names(local) == ["bash"]
    assert teacher.calls == []


async def test_no_teacher_does_not_offer_the_consult_tool(tmp_path) -> None:
    local = FakeLocal(["local answer"])
    teacher = FakeRemote("teacher", result="unused")
    router = await Outfall.init(
        _cfg(tmp_path, with_teacher=False), RouterDeps(local=local, remotes=[teacher])
    )
    try:
        await router.chat_messages(
            [{"role": "user", "content": "task"}],
            ChatMessagesOptions(tools=[TOOL]),
        )
    finally:
        await router.stop()

    assert _tool_names(local) == ["bash"]
    assert teacher.calls == []


async def test_two_consults_in_one_batch_are_both_kept_from_the_harness(tmp_path) -> None:
    """QA P1: the second call in the same batch was relayed to the harness."""
    local = FakeLocal(
        [
            GenerateResult(
                text="",
                tool_calls=[_consult("c1", question="first"), _consult("c2", question="second")],
            ),
            "final answer",
        ]
    )
    teacher = FakeRemote("teacher", result="the procedure")
    router = await Outfall.init(_cfg(tmp_path), RouterDeps(local=local, remotes=[teacher]))
    try:
        res = await router.chat_messages(
            [{"role": "user", "content": "do the thing"}],
            ChatMessagesOptions(tools=[TOOL]),
        )
    finally:
        await router.stop()

    assert res.tool_calls is None, "no consult call may reach the harness"
    assert len(teacher.calls) == 1, "one crossing, not two"
    # The second call got a refusal as a tool result, not a crossing.
    second_prompt = local.prompt_history[1]
    refusals = [
        m for m in second_prompt if m.get("role") == "tool" and m.get("tool_call_id") == "c2"
    ]
    assert refusals and "not available again" in refusals[0]["content"]


async def test_private_mode_never_crosses_for_a_worker_emitted_consult(tmp_path) -> None:
    """QA P1: interception ran even when the tool was not offered."""
    local = FakeLocal(
        [
            GenerateResult(text="", tool_calls=[_consult(question="help me")]),
            "done privately",
        ]
    )
    teacher = FakeRemote("teacher", result="unused")
    router = await Outfall.init(_cfg(tmp_path), RouterDeps(local=local, remotes=[teacher]))
    try:
        res = await router.chat_messages(
            [{"role": "user", "content": "do the thing"}],
            ChatMessagesOptions(tools=[TOOL], private=True),
        )
    finally:
        await router.stop()

    assert teacher.calls == [], "private mode crosses nothing"
    assert res.tool_calls is None
    assert res.private is True
    rows = read_crossings(str(tmp_path / "config.json.crossings.jsonl"), limit=50)
    assert [r for r in rows if r.get("kind") == "ask"] == []
    second_prompt = local.prompt_history[1]
    assert any(
        m.get("role") == "tool" and "not available in this mode" in str(m.get("content"))
        for m in second_prompt
    )


async def test_model_local_never_crosses_for_a_worker_emitted_consult(tmp_path) -> None:
    local = FakeLocal(
        [
            GenerateResult(text="", tool_calls=[_consult(question="help me")]),
            "done locally",
        ]
    )
    teacher = FakeRemote("teacher", result="unused")
    router = await Outfall.init(_cfg(tmp_path), RouterDeps(local=local, remotes=[teacher]))
    try:
        res = await router.chat_messages(
            [{"role": "user", "content": "do the thing"}],
            ChatMessagesOptions(tools=[TOOL], target={"mode": "worker-only"}),
        )
    finally:
        await router.stop()

    assert teacher.calls == []
    assert res.tool_calls is None


async def test_an_invalid_consult_does_not_drop_a_real_call_in_the_same_batch(tmp_path) -> None:
    """QA P2: the validation branch `continue`d and lost the sibling call."""
    bad = {
        "id": "c1",
        "type": "function",
        "function": {"name": CONSULT_TOOL_NAME, "arguments": "{not json"},
    }
    real = {
        "id": "b1",
        "type": "function",
        "function": {"name": "bash", "arguments": json.dumps({"command": "ls"})},
    }
    local = FakeLocal([GenerateResult(text="", tool_calls=[bad, real])])
    teacher = FakeRemote("teacher", result="unused")
    router = await Outfall.init(_cfg(tmp_path), RouterDeps(local=local, remotes=[teacher]))
    try:
        res = await router.chat_messages(
            [{"role": "user", "content": "do the thing"}],
            ChatMessagesOptions(tools=[TOOL]),
        )
    finally:
        await router.stop()

    assert teacher.calls == []
    assert res.tool_calls is not None
    assert [c["function"]["name"] for c in res.tool_calls] == ["bash"]


async def test_auto_ask_does_not_cross_in_private_mode(tmp_path) -> None:
    """The pre-existing hole QA flagged: _relay_guide ignored private."""
    import json as _json

    body = {
        "providers": [
            {"name": "teacher", "type": "openai-compat", "models": ["t"], "apiKey": "sk-x", "enabled": True}
        ],
        "teacher": {"targets": [{"provider": "teacher", "model": "t"}], "autoAsk": "on-tool-error"},
        "privacy": {"enabled": True, "mode": "redact"},
    }
    cfg = tmp_path / "private.json"
    cfg.write_text(_json.dumps(body))
    failed = [{"role": "tool", "tool_call_id": "x", "content": "Traceback: boom"}]
    local = FakeLocal(["I will handle it myself."])
    teacher = FakeRemote("teacher", result="unused")
    router = await Outfall.init(str(cfg), RouterDeps(local=local, remotes=[teacher]))
    try:
        await router.chat_messages(
            [{"role": "user", "content": "fix it"}, *failed],
            ChatMessagesOptions(tools=[TOOL], private=True),
        )
    finally:
        await router.stop()

    assert teacher.calls == [], "a private turn must not auto-ask the teacher"


async def test_a_cache_served_consult_is_not_reported_as_crossed(tmp_path) -> None:
    """A knowledge hit answers locally: no provider call, no new ledger row."""
    import json as _json
    import os as _os

    from outfall.core.knowledge import KnowledgeStore

    kdir = tmp_path / "knowledge"
    kdir.mkdir()
    KnowledgeStore(str(kdir), top_k=3, max_notes=10, staleness_days=30).write(
        "help me", [], "cached instruction"
    )
    body = {
        "providers": [
            {"name": "teacher", "type": "openai-compat", "models": ["t"], "apiKey": "sk-x", "enabled": True}
        ],
        "teacher": {"targets": [{"provider": "teacher", "model": "t"}], "maxAsksPerTask": 2},
        "privacy": {"enabled": True, "mode": "redact"},
        "knowledge": {"dir": str(kdir), "topK": 3, "maxNotes": 10, "stalenessDays": 30},
    }
    cfg = tmp_path / "cache.json"
    cfg.write_text(_json.dumps(body))
    local = FakeLocal(
        [
            GenerateResult(text="", tool_calls=[_consult(question="help me")]),
            "answered from the cached instruction",
        ]
    )
    teacher = FakeRemote("teacher", result="unused")
    router = await Outfall.init(str(cfg), RouterDeps(local=local, remotes=[teacher]))
    try:
        res = await router.chat_messages(
            [{"role": "user", "content": "help me"}], ChatMessagesOptions(tools=[TOOL])
        )
    finally:
        await router.stop()

    assert teacher.calls == []
    assert res.crossed is False, "a cache hit did not cross"
    assert _os.path.exists(str(tmp_path / "cache.json.crossings.jsonl")) is False
