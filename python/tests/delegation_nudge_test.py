"""One bounded nudge to delegate: refusals, build tasks, failed tools.

The nudge only asks. A remote call still requires the worker's own DELEGATE
line, so these tests also pin that authorship and the "no remote" case.
"""

from __future__ import annotations

import json

from outfall.core.router import ChatMessagesOptions, Outfall, RouterDeps
from outfall.core.task_shape import looks_complex

from .helpers import FakeLocal, FakeRemote

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "bash",
            "description": "Run a shell command",
            "parameters": {"type": "object", "properties": {"command": {"type": "string"}}},
        },
    }
]


def _config(tmp_path, *, remotes: bool) -> str:  # noqa: ANN001
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"delegation": {"defaults": {"maxCost": 0.2, "maxIterations": 2, "timeoutSec": 30}}}))
    return str(path)


async def test_a_refusal_gets_one_nudge_and_can_delegate(tmp_path) -> None:  # noqa: ANN001
    local = FakeLocal(["I can't do that.", "DELEGATE write a haiku about distributed databases"])
    remote = FakeRemote("claude", result="A haiku about databases")
    router = await Outfall.init(_config(tmp_path, remotes=True), RouterDeps(local=local, remotes=[remote]))

    result = await router.chat("can you help me with this?")

    assert result.crossed is True
    assert "A haiku about databases" in result.text
    assert len(local.prompt_history) == 2
    assert "DELEGATE" in local.prompt_history[1][-1]["content"]


async def test_without_a_remote_the_refusal_stays_local(tmp_path) -> None:  # noqa: ANN001
    local = FakeLocal(["I can't do that."])
    router = await Outfall.init(_config(tmp_path, remotes=False), RouterDeps(local=local))

    result = await router.chat("write a poem")

    assert result.text == "I can't do that."
    assert len(local.prompt_history) == 1


async def test_a_build_task_answered_too_briefly_gets_the_same_nudge(tmp_path) -> None:  # noqa: ANN001
    local = FakeLocal(
        ["Here is a one-line answer.", "DELEGATE build a Next.js page with 3D numbers"]
    )
    remote = FakeRemote("claude", result="A complete page")
    router = await Outfall.init(_config(tmp_path, remotes=True), RouterDeps(local=local, remotes=[remote]))

    result = await router.chat("Build a Next.js app with 3D animated numbers")

    assert result.crossed is True
    assert "A complete page" in result.text
    assert len(local.prompt_history) == 2


async def test_a_failed_tool_result_adds_the_nudge_to_the_worker_prompt(tmp_path) -> None:  # noqa: ANN001
    local = FakeLocal(["DELEGATE replace the failing command", "Answer: done"])
    remote = FakeRemote("claude", result="Use ls instead")
    router = await Outfall.init(_config(tmp_path, remotes=True), RouterDeps(local=local, remotes=[remote]))
    messages = [
        {"role": "user", "content": "list files"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "c1",
                    "type": "function",
                    "function": {"name": "bash", "arguments": '{"command": "bad"}'},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "c1", "content": "Error: command not found"},
    ]

    await router.chat_messages(messages, ChatMessagesOptions(tools=TOOLS))

    sent = "\n".join(str(m.get("content", "")) for m in local.prompt_history[0])
    assert "last tool result failed" in sent


def test_shape_heuristic_is_crude_on_purpose() -> None:
    assert looks_complex("Build a Next.js app with 3D animated numbers")
    assert not looks_complex("What is the capital of France?")
    assert not looks_complex("write a function that adds two numbers")
