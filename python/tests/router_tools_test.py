"""Port of `test/router-tools.test.ts` — tool loop + privacy gate in the router."""

from __future__ import annotations

import json

from alone_router.core.router import AloneRouter, RouterDeps

from .helpers import FakeLocal, FakeRemote


def _cfg_path(tmp_path) -> str:
    return str(tmp_path / "config.json")


def _with_tools(tmp_path, tools: dict) -> str:
    config = _cfg_path(tmp_path)
    body = {
        "tools": {
            "enabled": True,
            "allowList": ["file.read", "file.write", "file.list", "search.grep"],
            "cwd": str(tmp_path),
            **tools,
        }
    }
    with open(config, "w") as f:
        json.dump(body, f)
    return config


async def test_executes_tool_calls_and_feeds_results_back(tmp_path) -> None:
    local = FakeLocal(['TOOL file.write {"path":"greeting.txt","content":"hello from the worker"}', "done"])
    router = await AloneRouter.init(_with_tools(tmp_path, {}), RouterDeps(local=local))

    res = await router.chat("write a greeting file")

    assert res.text == "done"
    tool_calls = [e for e in res.events if e.type == "tool_call"]
    assert len(tool_calls) == 1
    assert tool_calls[0].data.get("name") == "file.write"
    tool_results = [e for e in res.events if e.type == "tool_result"]
    assert tool_results[0].data.get("name") == "file.write"
    assert tool_results[0].data.get("ok") is True
    assert any(m.get("role") == "tool" and "tool:file.write" in m.get("content", "") for m in local.prompt_history[-1])
    assert (tmp_path / "greeting.txt").read_text() == "hello from the worker"


async def test_worker_chains_tool_calls_across_iterations(tmp_path) -> None:
    local = FakeLocal(
        [
            'TOOL file.write {"path":"a.txt","content":"42"}',
            'TOOL file.read {"path":"a.txt"}',
            "the value is 42",
        ]
    )
    router = await AloneRouter.init(_with_tools(tmp_path, {}), RouterDeps(local=local))

    res = await router.chat("store 42 and read it back")

    assert res.text == "the value is 42"
    assert len([e for e in res.events if e.type == "tool_call"]) == 2
    assert res.cost_tracker is not None
    assert res.cost_tracker.summary().worker.calls == 3


async def test_errors_when_worker_requests_tools_but_disabled(tmp_path) -> None:
    local = FakeLocal(['TOOL shell.run {"command":"ls"}'])
    config = _cfg_path(tmp_path)
    with open(config, "w") as f:
        json.dump({"tools": {"enabled": False, "allowList": [], "cwd": "/tmp"}}, f)
    router = await AloneRouter.init(config, RouterDeps(local=local))

    res = await router.chat("list my directory")

    assert "no tools are enabled" in res.text
    assert any(e.type == "error" for e in res.events)


async def test_feeds_unknown_tool_results_back(tmp_path) -> None:
    local = FakeLocal(['TOOL shell.run {"command":"ls"}', "shell isn't available, but that's fine"])
    router = await AloneRouter.init(_with_tools(tmp_path, {}), RouterDeps(local=local))

    res = await router.chat("list my directory")

    assert res.text == "shell isn't available, but that's fine"
    assert any(
        m.get("role") == "tool" and "Unknown tool: shell.run" in m.get("content", "") for m in local.prompt_history[-1]
    )


async def test_answers_directly_when_no_tools_requested(tmp_path) -> None:
    local = FakeLocal(["plain answer"])
    router = await AloneRouter.init(_with_tools(tmp_path, {}), RouterDeps(local=local))

    res = await router.chat("hi")

    assert res.text == "plain answer"
    assert [e for e in res.events if e.type == "tool_call"] == []


async def test_sanitizes_outbound_delegation_content(tmp_path) -> None:
    local = FakeLocal(["DELEGATE research needed"])
    remote = FakeRemote("claude")
    router = await AloneRouter.init(_cfg_path(tmp_path), RouterDeps(local=local, remotes=[remote]))

    res = await router.chat("analyze this contract: contact alice@corp.com")

    assert res.text == "fake remote answer"
    sanitized = next((e for e in res.events if e.type == "privacy_sanitized"), None)
    assert sanitized is not None
    assert sanitized.data.get("outcome") == "redacted"
    sent = "\n".join(m["content"] for m in remote.calls[0]["messages"])
    assert "alice@corp.com" not in sent
    assert "[REDACTED:email]" in sent


async def test_blocks_outbound_when_critical_info_cannot_be_sanitized(tmp_path) -> None:
    local = FakeLocal(["DELEGATE check my key"])
    remote = FakeRemote("claude")
    router = await AloneRouter.init(_cfg_path(tmp_path), RouterDeps(local=local, remotes=[remote]))

    res = await router.chat("is my aws key AKIAIOSFODNN7EXAMPLE valid?")

    assert "blocked" in res.text.lower()
    assert remote.calls == []
    assert any(e.type == "error" and "blocked" in e.data.get("error", "").lower() for e in res.events)


async def test_skips_privacy_gate_in_legacy_mode(tmp_path) -> None:
    local = FakeLocal(["DELEGATE research needed"])
    remote = FakeRemote("claude")
    config = _cfg_path(tmp_path)
    with open(config, "w") as f:
        json.dump({"legacyDelegation": True}, f)
    router = await AloneRouter.init(config, RouterDeps(local=local, remotes=[remote]))

    res = await router.chat("analyze this: contact alice@corp.com")

    assert res.text == "fake remote answer"
    assert not any(e.type == "privacy_sanitized" for e in res.events)
    sent = "\n".join(m["content"] for m in remote.calls[0]["messages"])
    assert "alice@corp.com" in sent
