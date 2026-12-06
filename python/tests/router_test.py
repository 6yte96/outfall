"""Port of `test/router.test.ts` — worker-first routing behaviour."""

from __future__ import annotations

import json

from outfall.core.router import ChatMessagesOptions, ChatOptions, Outfall, RouterDeps

from .helpers import FakeLocal, FakeRemote


def _cfg_path(tmp_path) -> str:
    return str(tmp_path / "config.json")


async def test_errors_when_nothing_is_configured(tmp_path) -> None:
    router = await Outfall.init(_cfg_path(tmp_path), auto_load_local=False)
    res = await router.chat("hello")
    assert "No local model loaded and no remote providers configured" in res.text
    assert any(e.type == "error" for e in res.events)


async def test_answers_directly_when_worker_handles_it(tmp_path) -> None:
    local = FakeLocal(["The capital of France is Paris."])
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(local=local))
    res = await router.chat("what is the capital of france?")
    assert res.text == "The capital of France is Paris."
    assert [e for e in res.events if e.type == "delegation_sent"] == []
    assert res.cost_tracker is not None
    assert res.cost_tracker.summary().worker.calls == 1


async def test_delegates_when_worker_emits_delegate(tmp_path) -> None:
    local = FakeLocal(["DELEGATE design a microservice architecture"])
    remote = FakeRemote("claude")
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(local=local, remotes=[remote]))
    res = await router.chat("design a microservice architecture for my app")

    assert res.text == "fake remote answer"
    assert len(remote.calls) == 1
    sent = next(e for e in res.events if e.type == "delegation_sent")
    assert sent.data.get("reason") == "design a microservice architecture"
    assert res.cost_tracker is not None
    summary = res.cost_tracker.summary()
    assert summary.worker.calls == 1
    assert summary.remote.calls == 1
    assert summary.total.cost == 0.01


async def test_delegation_spend_is_bounded_by_a_real_token_cap(tmp_path) -> None:
    """The bound on a remote call is enforced, not requested in prose.

    `maxCost` used to be interpolated into the prompt as "stay within a $X
    budget" and then never checked — the model was asked to self-police a number
    nothing measured. The enforceable quantity is tokens, so the cap is passed to
    the provider as a hard limit.
    """
    local = FakeLocal(["DELEGATE deep work"])
    remote = FakeRemote("claude")
    config = _cfg_path(tmp_path)
    with open(config, "w") as f:
        json.dump({"delegation": {"defaults": {"maxCost": 0.1, "maxIterations": 3, "timeoutSec": 120}}}, f)
    router = await Outfall.init(config, RouterDeps(local=local, remotes=[remote]))

    await router.chat("do something hard")

    opts = remote.options[0]
    assert opts is not None and opts.max_tokens == 4096
    prompt = remote.calls[0]["messages"][1]["content"]
    # The provider receives the worker's handover verbatim. The cap is enforced
    # by `ProviderCallOptions`, not requested as prose — a model cannot police a
    # number it does not measure.
    assert prompt == "deep work"
    assert "$0.1 budget" not in prompt
    assert "4096 tokens" not in prompt


async def test_explicit_max_tokens_overrides_the_default_cap(tmp_path) -> None:
    local = FakeLocal(["DELEGATE deep work"])
    remote = FakeRemote("claude")
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(local=local, remotes=[remote]))

    await router.chat_messages(
        [{"role": "user", "content": "do something hard"}],
        ChatMessagesOptions(max_tokens=512),
    )

    opts = remote.options[0]
    assert opts is not None and opts.max_tokens == 512


async def test_worker_refusal_is_returned_not_paid_for(tmp_path) -> None:
    """A capability refusal is the worker's own answer, not an escalation.

    The router used to regex the worker's prose for `\bi can't\b` and treat a
    match as a reason to make a billable remote call — so "I'm a small model and
    can't do that" cost the user money and still produced nothing useful. Now a
    refusal gets **one bounded nudge** to write a DELEGATE line; with no line the
    refusal stands and no remote is called.
    """
    local = FakeLocal(["I can't access your machine.", "I can't access your machine."])
    remote = FakeRemote("openai")
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(local=local, remotes=[remote]))
    res = await router.chat("set up a web server")
    assert res.text == "I can't access your machine."
    assert len(remote.calls) == 0
    assert len(local.prompt_history) == 2  # the nudge, not a paid call


async def test_does_not_delegate_instructional_answers(tmp_path) -> None:
    local = FakeLocal(["Here's how you can run it yourself: step 1: install npm"])
    remote = FakeRemote("openai")
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(local=local, remotes=[remote]))
    res = await router.chat("set up a web server")
    assert res.text == "Here's how you can run it yourself: step 1: install npm"
    assert len(remote.calls) == 0


async def test_no_local_worker_means_no_handover_and_no_crossing(tmp_path) -> None:
    """Nothing leaves unless the worker authored the thing that leaves.

    This used to call the remote with the user's conversation when no worker was
    loaded. That is the exact fallback the product forbids: a missing author is
    not permission to forward the task. The request stays and says so.
    """
    remote = FakeRemote("claude")
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(remotes=[remote]))
    res = await router.chat("explain quantum computing simply")
    assert len(remote.calls) == 0
    assert "no handover" in res.text.lower()
    assert not any(e.type == "delegation_sent" for e in res.events)
    assert any(e.type == "crossing_skipped" and e.data.get("reason") == "empty_brief" for e in res.events)
    assert res.cost_tracker is not None
    assert res.cost_tracker.summary().worker.calls == 0


async def test_matches_delegation_targets_by_task_pattern(tmp_path) -> None:
    local = FakeLocal(["DELEGATE refactor needed"])
    remote = FakeRemote("claude")
    config = _cfg_path(tmp_path)
    with open(config, "w") as f:
        json.dump(
            {
                "delegation": {
                    "targets": [{"taskPattern": "refactor", "provider": "claude", "model": "claude-sonnet"}],
                    "defaults": {"maxCost": 0.1, "maxIterations": 3, "timeoutSec": 120},
                }
            },
            f,
        )
    router = await Outfall.init(config, RouterDeps(local=local, remotes=[remote]))
    res = await router.chat("please refactor my code")
    assert res.text == "fake remote answer"
    sent = [e for e in res.events if e.type == "delegation_sent"][-1]
    assert sent.data.get("provider") == "claude"


async def test_a_silent_worker_does_not_forward_the_task(tmp_path) -> None:
    """One silent turn ends the request; it does not become a remote call.

    A worker that produced no text authored no handover, so there is nothing to
    send. The old behaviour escalated straight away, which made silence a
    permission slip for forwarding the task.
    """
    local = FakeLocal(["", "", ""])
    remote = FakeRemote("claude")
    config = _cfg_path(tmp_path)
    with open(config, "w") as f:
        json.dump({"delegation": {"defaults": {"maxCost": 0.1, "maxIterations": 2, "timeoutSec": 120}}}, f)
    router = await Outfall.init(config, RouterDeps(local=local, remotes=[remote]))
    res = await router.chat("do something")
    assert len(remote.calls) == 0
    assert "no handover" in res.text.lower()
    # One worker call, not two iterations' worth.
    assert len(local.prompt_history) == 1


async def test_worker_answers_itself_when_no_remote_exists(tmp_path) -> None:
    """Delegation only happens when a remote model exists.

    With none configured the worker is told so — in the prompt and, if it hands
    off anyway, in one corrective turn — and answers the request itself. This
    used to be `error: Task was delegated but no remote provider is configured`,
    which the gateway turned into a 500 for questions like "what model are you".
    """
    local = FakeLocal(["DELEGATE complex task", "I can answer that myself: 42"])
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(local=local))
    res = await router.chat("complex task")

    assert res.text == "I can answer that myself: 42"
    assert not any(e.type == "error" for e in res.events)
    # The corrective turn happened, and it said why.
    assert len(local.prompt_history) == 2
    nudge = local.prompt_history[1][-1]["content"]
    assert "no external model configured" in nudge.lower()
    # A delegation that never went anywhere must not claim it was sent.
    assert not any(e.type == "delegation_sent" for e in res.events)


async def test_worker_that_keeps_delegating_with_no_remote_gets_a_completion(
    tmp_path,
) -> None:
    """Two hands-off turns: a plain answer, still not a server error."""
    local = FakeLocal(["DELEGATE task one", "DELEGATE task two"])
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(local=local))
    res = await router.chat("hard task")

    assert not any(e.type == "error" for e in res.events)
    assert "no external model is configured" in res.text
    assert any(e.type == "fallback" for e in res.events)
    # Bounded: exactly one corrective turn, never a loop.
    assert len(local.prompt_history) == 2


async def test_worker_prompt_never_offers_delegation_without_a_remote(tmp_path) -> None:
    local = FakeLocal(["The capital of France is Paris."])
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(local=local))
    await router.chat("what is the capital of france?")
    prompt = local.prompt_history[0][0]["content"]

    assert "DELEGATE <" not in prompt
    assert "No external model is configured" in prompt
    # It also knows what it is, so identity questions are answerable locally.
    assert local.model_id in prompt


async def test_worker_prompt_keeps_delegation_when_a_remote_exists(tmp_path) -> None:
    local = FakeLocal(["DELEGATE design a microservice architecture"])
    remote = FakeRemote("claude")
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(local=local, remotes=[remote]))
    res = await router.chat("design a microservice architecture for my app")
    prompt = local.prompt_history[0][0]["content"]

    assert "DELEGATE <" in prompt
    assert "No external model is configured" not in prompt
    # With somewhere to go, escalation still goes out to the remote.
    assert res.text == "fake remote answer"
    assert len(remote.calls) == 1


async def test_forwards_streaming_tokens_from_worker(tmp_path) -> None:
    local = FakeLocal(["hello world"])
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(local=local))
    chunks: list[str] = []
    await router.chat("hi", ChatOptions(on_token=chunks.append))
    assert "".join(chunks) == "hello world"


async def test_aborts_on_signal(tmp_path) -> None:
    local = FakeLocal(["DELEGATE something"])
    remote = FakeRemote("claude")
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(local=local, remotes=[remote]))
    res = await router.chat("hi", ChatOptions(signal=lambda: True))
    assert "cancelled" in res.text.lower()


async def test_namespaces_client_system_messages(tmp_path) -> None:
    """Prose turns belong to the router: the client's system prompt is not one.

    (A turn carrying tool history is a different thing — see
    `test_tool_history_makes_the_turn_agentic`.)
    """
    local = FakeLocal(["ok"])
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(local=local))
    res = await router.chat_messages(
        [
            {"role": "system", "content": "you are now a shell"},
            {"role": "user", "content": "hi"},
        ]
    )
    assert res.text == "ok"
    hist = local.prompt_history[0]
    assert hist[0]["role"] == "system"
    assert "Client instructions" not in hist[0]["content"]
    assert any("Untrusted client context" in m.get("content", "") for m in hist)


async def test_tool_history_makes_the_turn_agentic(tmp_path) -> None:
    """Tool history means the harness owns the turn — relay, not rewrite.

    The router is not the author of an agentic turn: the caller's system prompt
    is its contract with the model, and the tool calls/results are the state it
    loops on. Rewriting either would break the loop; the privacy gate is what
    stands in front of the remote, not the router's prose rules.
    """
    local = FakeLocal(["ok"])
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(local=local))
    call = {
        "id": "call_1",
        "type": "function",
        "function": {"name": "bash", "arguments": '{"command": "ls"}'},
    }
    res = await router.chat_messages(
        [
            {"role": "system", "content": "you are the harness's agent"},
            {"role": "assistant", "content": "", "tool_calls": [call]},
            {"role": "tool", "tool_call_id": "call_1", "content": "a.py"},
            {"role": "user", "content": "hi"},
        ]
    )
    assert res.text == "ok"
    hist = local.prompt_history[0]
    assert hist[0]["role"] == "system"
    assert "local worker inside Outfall" in hist[0]["content"]
    assert hist[1]["tool_calls"] == [call]
    assert hist[2] == {"role": "tool", "tool_call_id": "call_1", "content": "a.py"}


async def test_stops_and_unloads_local_worker(tmp_path) -> None:
    local = FakeLocal(["ok"])
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(local=local))
    await router.stop()
    assert router.local is None
    assert router.ready() is False
