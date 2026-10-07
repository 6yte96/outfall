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


async def test_text_protocol_tool_lines_are_not_executed(tmp_path) -> None:
    """A `TOOL ...` line in worker text must not run anything.

    The router used to scrape `TOOL file.write {...}` out of the model's prose
    and execute it. That was a hand-rolled harness: it required a small model to
    emit exact protocol syntax, guessed argument names when it did not, and
    re-ran the loop when a call failed. Tool execution now belongs to the agent
    harness driving this router, which uses structured tool calls.

    This test is the security boundary for that change — model text must never
    be able to reach an executor on its own.
    """
    local = FakeLocal(['TOOL file.write {"path":"owned.txt","content":"pwned"}'])
    router = await AloneRouter.init(_with_tools(tmp_path, {}), RouterDeps(local=local))

    res = await router.chat("write a greeting file")

    assert not (tmp_path / "owned.txt").exists()
    assert [e for e in res.events if e.type == "tool_call"] == []
    # Single worker turn — no retry loop after the unparsed line.
    assert len(local.prompt_history) == 1


async def test_worker_runs_exactly_one_turn(tmp_path) -> None:
    """The worker gets one turn regardless of what it emits."""
    local = FakeLocal(['TOOL file.list {"path":"."}', "second turn should never happen"])
    router = await AloneRouter.init(_with_tools(tmp_path, {}), RouterDeps(local=local))

    res = await router.chat("list my directory")

    assert len(local.prompt_history) == 1
    assert res.cost_tracker is not None
    assert res.cost_tracker.summary().worker.calls == 1


async def test_tool_executors_still_registered(tmp_path) -> None:
    """The executors stay available for the external harness.

    Removing the text protocol must not remove the capability: the allow-list
    registry is the security control that survives this change.
    """
    router = await AloneRouter.init(_with_tools(tmp_path, {}), RouterDeps(local=FakeLocal(["ok"])))
    assert router.tools is not None
    assert "file.read" in router.tools.list()
    assert "file.write" in router.tools.list()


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


async def test_critical_info_never_reaches_the_remote_on_delegation(tmp_path) -> None:
    """The core promise, pinned: a secret in the user's query must not go out.

    Redaction is deterministic now, so this cannot "fail to sanitize" — the
    secret is replaced and the delegation completes. Previously a model refusal
    blocked the whole task, which held the secret but also returned nothing to
    the user. The invariant that matters is that the raw value never appears in
    outbound text.
    """
    local = FakeLocal(["DELEGATE check my key"])
    remote = FakeRemote("claude")
    router = await AloneRouter.init(_cfg_path(tmp_path), RouterDeps(local=local, remotes=[remote]))

    res = await router.chat("is my aws key AKIAIOSFODNN7EXAMPLE valid?")

    assert res.text == "fake remote answer"
    assert len(remote.calls) == 1
    sent = "\n".join(m["content"] for m in remote.calls[0]["messages"])
    assert "AKIAIOSFODNN7EXAMPLE" not in sent
    assert "[REDACTED:aws-access-key]" in sent
    assert any(e.type == "privacy_sanitized" for e in res.events)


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
