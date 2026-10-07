"""Router privacy gate, and the guarantee that the router has no tool surface.

Port of `test/router-tools.test.ts`. The tool-loop tests that used to live here
are gone: the router no longer parses tool calls out of model text, and there is
no tool registry, executor, or allow-list to configure. The remaining tests pin
the two properties that matter — the gate is deterministic, and the router
cannot execute anything the model writes.
"""

from __future__ import annotations

import json

from alone_router.core.router import AloneRouter, RouterDeps

from .helpers import FakeLocal, FakeRemote


def _cfg_path(tmp_path) -> str:
    return str(tmp_path / "config.json")


def _with_tools(tmp_path, tools: dict) -> str:
    """A config that still carries a legacy `tools` block.

    Old config files on disk will have one. It must be accepted and ignored —
    silently ignored, not fatally rejected — so upgrading does not break a
    working install.
    """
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


async def test_router_has_no_tool_surface(tmp_path) -> None:
    """No registry, no executor, nothing to allow-list."""
    router = await AloneRouter.init(_cfg_path(tmp_path), RouterDeps(local=FakeLocal(["ok"])))
    assert not hasattr(router, "tools")
    assert not hasattr(router, "_rebuild_tools")
    await router.stop()


async def test_legacy_tools_config_is_accepted_and_ignored(tmp_path) -> None:
    """An existing config with a `tools` block still loads."""
    router = await AloneRouter.init(_with_tools(tmp_path, {}), RouterDeps(local=FakeLocal(["ok"])))
    res = await router.chat("hi")
    assert res.text == "ok"
    await router.stop()


async def test_tool_lines_in_worker_text_are_inert(tmp_path) -> None:
    """A `TOOL ...` line is just text, and it must not run anything.

    The router used to scrape this syntax out of the model's prose and execute
    it. Removing that harness is only safe while this holds: whatever a model
    writes, the router does not act on it.
    """
    local = FakeLocal(['TOOL file.write {"path":"owned.txt","content":"pwned"}'])
    router = await AloneRouter.init(_with_tools(tmp_path, {}), RouterDeps(local=local))

    res = await router.chat("write a greeting file")

    assert not (tmp_path / "owned.txt").exists()
    assert [e for e in res.events if e.type in ("tool_call", "tool_result")] == []
    assert len(local.prompt_history) == 1


async def test_worker_runs_exactly_one_turn(tmp_path) -> None:
    """The worker gets one turn regardless of what it emits."""
    local = FakeLocal(['TOOL file.list {"path":"."}', "second turn should never happen"])
    router = await AloneRouter.init(_with_tools(tmp_path, {}), RouterDeps(local=local))

    res = await router.chat("list my directory")

    assert len(local.prompt_history) == 1
    assert res.cost_tracker is not None
    assert res.cost_tracker.summary().worker.calls == 1


async def test_answers_directly_without_a_tool_turn(tmp_path) -> None:
    local = FakeLocal(["plain answer"])
    router = await AloneRouter.init(_with_tools(tmp_path, {}), RouterDeps(local=local))

    res = await router.chat("hi")

    assert res.text == "plain answer"
    assert [e for e in res.events if e.type in ("tool_call", "tool_result")] == []


async def test_sanitizes_outbound_delegation_content(tmp_path) -> None:
    local = FakeLocal(["DELEGATE research needed"])
    remote = FakeRemote("claude")
    router = await AloneRouter.init(_cfg_path(tmp_path), RouterDeps(local=local, remotes=[remote]))

    res = await router.chat("analyze this contract: contact alice@corp.com")

    assert res.text == "fake remote answer"
    sanitized = next((e for e in res.events if e.type == "privacy_sanitized"), None)
    assert sanitized is not None
    assert sanitized.data.get("outcome") == "generalised"
    sent = "\n".join(m["content"] for m in remote.calls[0]["messages"])
    assert "alice@corp.com" not in sent
    # The generalisation stage removes the email before the credential detector
    # runs, so it never reaches the `redacted` stage here.
    assert "[email]" in sent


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
