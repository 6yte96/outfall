"""Router privacy gate, and the guarantee that the router has no tool executor.

Port of `test/router-tools.test.ts`. The tool-loop tests that used to live here
are gone: the router no longer parses tool calls out of model text, and there is
no tool registry, executor, or allow-list to configure. The remaining tests pin
the two properties that matter — the gate is deterministic, and the router
cannot execute anything the model writes.
"""

from __future__ import annotations

import json

from outfall.core.router import Outfall, RouterDeps

from .helpers import FakeLocal, FakeRemote


def _cfg_path(tmp_path) -> str:
    return str(tmp_path / "config.json")


# ---------------------------------------------------------------------------
# Delegation payload — who authors what leaves the machine
#
# The invariant these pin: the worker authors every byte that crosses the
# boundary. Delegation forwards the brief the worker wrote, so a value can only
# escape if the *worker* restates it — and the gate is there for that case.
#
# This group exists because the opposite behaviour shipped once. The brief was
# extracted for the event payload and then dropped, and `_delegate` rebuilt the
# outbound from `state.messages`, so the remote received the user's own
# conversation with the floor applied. Every test in it passed while the worker
# was not an author at all. See docs/WORKER-MODES.md §5.
# ---------------------------------------------------------------------------


async def test_the_workers_brief_is_what_reaches_the_remote(tmp_path) -> None:
    """The brief must survive the `_run_worker` → `_delegate` boundary.

    A marker planted in the brief has to appear in the provider call. This is
    the single assertion that was missing while the brief was being discarded,
    and it is what makes the product's central claim testable.
    """
    marker = "ZEBRAFISH9"
    local = FakeLocal([f"DELEGATE write a haiku about a migrating {marker}"])
    remote = FakeRemote("claude")
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(local=local, remotes=[remote]))

    await router.chat("poem please")

    assert len(remote.calls) == 1
    sent = "\n".join(m["content"] for m in remote.calls[0]["messages"])
    assert marker in sent


async def test_the_users_own_words_do_not_cross_on_delegation(tmp_path) -> None:
    """Delegation sends the brief, not the conversation.

    The user's message stays on the machine by default — that is the stronger
    property, and it only became true when the brief replaced the transcript.
    """
    local = FakeLocal(["DELEGATE draft an apology email about a delayed shipment"])
    remote = FakeRemote("claude")
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(local=local, remotes=[remote]))

    await router.chat("write an apology email to Priya about the delayed shipment")

    sent = "\n".join(m["content"] for m in remote.calls[0]["messages"])
    assert "Priya" not in sent
    assert "apology email" in sent


async def test_without_a_worker_nothing_crosses(tmp_path) -> None:
    """No worker means no author, and no author means no crossing.

    This used to forward the user's conversation as a fallback. That is the exact
    path the product forbids: a missing local model is not permission to send the
    task wholesale, even though the privacy gate would have redacted it.
    """
    remote = FakeRemote("claude")
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(local=None, remotes=[remote]))

    res = await router.chat("summarise the contract in src/secret-plan.docx")

    assert remote.calls == []
    assert "no handover" in res.text.lower()
    assert not any(e.type == "delegation_sent" for e in res.events)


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
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(local=FakeLocal(["ok"])))
    assert not hasattr(router, "tools")
    assert not hasattr(router, "_rebuild_tools")
    await router.stop()


async def test_legacy_tools_config_is_accepted_and_ignored(tmp_path) -> None:
    """An existing config with a `tools` block still loads."""
    router = await Outfall.init(_with_tools(tmp_path, {}), RouterDeps(local=FakeLocal(["ok"])))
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
    router = await Outfall.init(_with_tools(tmp_path, {}), RouterDeps(local=local))

    res = await router.chat("write a greeting file")

    assert not (tmp_path / "owned.txt").exists()
    assert [e for e in res.events if e.type in ("tool_call", "tool_result")] == []
    assert len(local.prompt_history) == 1


async def test_worker_runs_exactly_one_turn(tmp_path) -> None:
    """The worker gets one turn regardless of what it emits."""
    local = FakeLocal(['TOOL file.list {"path":"."}', "second turn should never happen"])
    router = await Outfall.init(_with_tools(tmp_path, {}), RouterDeps(local=local))

    res = await router.chat("list my directory")

    assert len(local.prompt_history) == 1
    assert res.cost_tracker is not None
    assert res.cost_tracker.summary().worker.calls == 1


async def test_answers_directly_without_a_tool_turn(tmp_path) -> None:
    local = FakeLocal(["plain answer"])
    router = await Outfall.init(_with_tools(tmp_path, {}), RouterDeps(local=local))

    res = await router.chat("hi")

    assert res.text == "plain answer"
    assert [e for e in res.events if e.type in ("tool_call", "tool_result")] == []


async def test_sanitizes_outbound_delegation_content(tmp_path) -> None:
    """The floor runs on the worker's brief.

    The sensitive value is placed in the *brief*, not the user's message, because
    that is the real threat model now. Delegation forwards what the worker wrote,
    so the way a secret reaches a remote is a worker that restates the user's
    context — which an untrained or small model does routinely. The worker prompt
    asks it not to; the gate is what makes that ask enforceable.
    """
    local = FakeLocal(["DELEGATE research needed — the user wants to reach alice@corp.com"])
    remote = FakeRemote("claude")
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(local=local, remotes=[remote]))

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
    """The core promise, pinned: a secret must not go out.

    Redaction is deterministic, so this cannot "fail to sanitize" — the secret is
    replaced and the delegation completes. Previously a model refusal blocked the
    whole task, which held the secret but also returned nothing to the user. The
    invariant that matters is that the raw value never appears in outbound text.

    The worker restates the key in its brief, which is how a secret escapes in
    practice. Delegation sends the brief, so that is the path worth guarding.
    """
    local = FakeLocal(["DELEGATE check my key AKIAIOSFODNN7EXAMPLE"])
    remote = FakeRemote("claude")
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(local=local, remotes=[remote]))

    res = await router.chat("is my aws key AKIAIOSFODNN7EXAMPLE valid?")

    assert res.text == "fake remote answer"
    assert len(remote.calls) == 1
    sent = "\n".join(m["content"] for m in remote.calls[0]["messages"])
    assert "AKIAIOSFODNN7EXAMPLE" not in sent
    assert "[REDACTED:aws-access-key]" in sent
    assert any(e.type == "privacy_sanitized" for e in res.events)


async def test_legacy_delegation_no_longer_skips_the_gate(tmp_path) -> None:
    """`legacyDelegation` is accepted, but it must not bypass the gate any more.

    It used to turn the gate off outright — at two independent call sites. The
    only switch now is `privacy.enabled: false`. This pins that flipping the
    legacy flag leaves the floor running and the raw email stay on the machine.
    """
    local = FakeLocal(["DELEGATE research needed — the user wants to reach alice@corp.com"])
    remote = FakeRemote("claude")
    config = _cfg_path(tmp_path)
    with open(config, "w") as f:
        json.dump({"legacyDelegation": True}, f)
    router = await Outfall.init(config, RouterDeps(local=local, remotes=[remote]))

    res = await router.chat("analyze this: contact alice@corp.com")

    assert res.text == "fake remote answer"
    assert any(e.type == "privacy_sanitized" for e in res.events)
    sent = "\n".join(m["content"] for m in remote.calls[0]["messages"])
    assert "alice@corp.com" not in sent


async def test_explicit_privacy_disabled_is_the_only_bypass(tmp_path) -> None:
    """The one switch that turns the gate off is `privacy.enabled: false`.

    Not a legacy flag, not a mode string — the key that names the gate itself.
    When an operator sets it, the raw value demonstrably forwards (otherwise the
    test could not tell "gate off" from "nothing to redact").
    """
    local = FakeLocal(["DELEGATE research needed — the user wants to reach alice@corp.com"])
    remote = FakeRemote("claude")
    config = _cfg_path(tmp_path)
    with open(config, "w") as f:
        json.dump({"privacy": {"enabled": False}}, f)
    router = await Outfall.init(config, RouterDeps(local=local, remotes=[remote]))

    res = await router.chat("analyze this: contact alice@corp.com")

    assert res.text == "fake remote answer"
    assert not any(e.type == "privacy_sanitized" for e in res.events)
    sent = "\n".join(m["content"] for m in remote.calls[0]["messages"])
    assert "alice@corp.com" in sent


async def test_remote_answer_is_rehydrated_for_the_client(tmp_path) -> None:
    """The gate is one-way by construction; the vault makes it round-trip.

    The remote only ever sees `[email]`, so its answer comes back quoting
    `[email]`. Without rehydration every answer that mentions the user's own
    context loses fidelity. The client gets the original back; what crossed
    stays placeholders — both properties in one test.
    """
    local = FakeLocal(["DELEGATE research needed — the user wants to reach alice@corp.com"])
    remote = FakeRemote("claude", result="I have emailed [email] about the plan.")
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(local=local, remotes=[remote]))

    res = await router.chat("analyze this: contact alice@corp.com")

    assert res.text == "I have emailed alice@corp.com about the plan."
    sent = "\n".join(m["content"] for m in remote.calls[0]["messages"])
    assert "alice@corp.com" not in sent
    assert "[email]" in sent


async def test_max_cost_becomes_a_hard_output_token_cap(tmp_path) -> None:
    """A dollar budget is enforced by conversion, not by prose.

    With pricing configured, `maxCost` converts into the hard token cap passed
    to the provider: $0.006 at $3/Mtok output allows 2000 tokens, which is what
    the provider call must carry — not the 4096 default, and not a sentence in
    the prompt asking the model to be careful.
    """
    local = FakeLocal(["DELEGATE write a short summary of the plan"])
    remote = FakeRemote("claude")
    config = _cfg_path(tmp_path)
    with open(config, "w") as f:
        json.dump(
            {
                "providers": [
                    {
                        "name": "claude",
                        "type": "anthropic",
                        "models": ["claude-3"],
                        "apiKey": "test-key",
                        "pricing": {"inputPerMtok": 3, "outputPerMtok": 3},
                    }
                ],
                "delegation": {"defaults": {"maxCost": 0.006, "maxIterations": 3, "timeoutSec": 120}},
            },
            f,
        )
    router = await Outfall.init(config, RouterDeps(local=local, remotes=[remote]))

    await router.chat("summarise the plan")

    assert len(remote.calls) == 1
    opts = remote.options[0]
    assert opts is not None
    # $0.006 at $3/Mtok allows 2000 output tokens, and the brief's own input
    # cost — including the remote system prompt, which now travels exactly as
    # recorded — is deducted first, so the cap lands just under 2000 rather than
    # at the 4096 default. `policy_test.py` pins the exact arithmetic; this pins
    # that the cap the provider actually sees comes from the budget.
    assert 1800 < opts.max_tokens < 2000


async def test_budget_skip_when_input_alone_exceeds_max_cost(tmp_path) -> None:
    """A target the budget cannot afford is skipped before anything leaves.

    Input costs count too: with $1000/Mtok input pricing, the brief alone spends
    more than a $0.001 budget. The right outcome is no call at all — plus a
    `budget_skip` event and an honest error — not a request that is over budget
    before the model writes a token.
    """
    local = FakeLocal(["DELEGATE write a short summary of the plan"])
    remote = FakeRemote("claude")
    config = _cfg_path(tmp_path)
    with open(config, "w") as f:
        json.dump(
            {
                "providers": [
                    {
                        "name": "claude",
                        "type": "anthropic",
                        "models": ["claude-3"],
                        "apiKey": "test-key",
                        "pricing": {"inputPerMtok": 1000, "outputPerMtok": 1000},
                    }
                ],
                "delegation": {"defaults": {"maxCost": 0.001, "maxIterations": 3, "timeoutSec": 120}},
            },
            f,
        )
    router = await Outfall.init(config, RouterDeps(local=local, remotes=[remote]))

    res = await router.chat("summarise the plan")

    assert remote.calls == []
    assert any(e.type == "budget_skip" for e in res.events)
    assert "budget-exhausted" in res.text
