"""Port of `test/fallback.test.ts` — failover chains, quota gating, compression."""

from __future__ import annotations

import time

from outfall.core.router import ChatMessagesOptions, Outfall, RouterDeps
from outfall.providers.remote.base import IRemoteProvider, ProviderCallOptions, ProviderCallResult


class MidStreamRemote(IRemoteProvider):
    """Streams a couple of deltas, then fails like a reset connection."""

    type = "openai-compat"

    def __init__(self, name: str, chunks: tuple[str, ...] = ("first ", "second")) -> None:
        self.name = name
        self.chunks = chunks
        self.calls = 0

    async def call(
        self,
        model: str,
        messages: list[dict],
        options: ProviderCallOptions | None = None,
    ) -> ProviderCallResult:
        self.calls += 1
        if options and options.on_token:
            for chunk in self.chunks:
                maybe = options.on_token(chunk)
                if maybe is not None:
                    await maybe
        raise RuntimeError("connection reset by peer")


class FlakyRemote(IRemoteProvider):
    type = "openai-compat"

    def __init__(self, name: str, fail_first: int = 1) -> None:
        self.name = name
        self.fail_first = fail_first
        self.calls = 0

    async def call(
        self,
        model: str,
        messages: list[dict],
        options: ProviderCallOptions | None = None,
    ) -> ProviderCallResult:
        self.calls += 1
        if self.calls <= self.fail_first:
            raise RuntimeError("boom (rate limited)")
        return ProviderCallResult(
            content=f"ok from {self.name}",
            model=model,
            tokens_in=10,
            tokens_out=5,
            cost=0.001,
            latency_ms=1,
        )


def _cfg_path(tmp_path) -> str:
    return str(tmp_path / "config.json")


async def test_fails_over_to_target_fallback_on_error(tmp_path) -> None:
    primary = FlakyRemote("primary", 1)
    backup = FlakyRemote("backup", 0)
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(remotes=[primary, backup]))
    router.config.delegation = {
        "targets": [
            {
                "taskPattern": "complex",
                "provider": "primary",
                "model": "p",
                "fallback": [{"provider": "backup", "model": "b"}],
            }
        ],
        "defaults": {"maxCost": 0.1, "maxIterations": 3, "timeoutSec": 120},
    }

    res = await router.chat("complex thing")
    assert primary.calls == 1
    assert backup.calls == 1
    assert "ok from backup" in res.text
    assert any(e.type == "fallback" for e in res.events)
    await router.stop()


async def test_falls_to_global_fallback_chain(tmp_path) -> None:
    a = FlakyRemote("tier-a", 1)
    b = FlakyRemote("tier-b", 1)
    c = FlakyRemote("tier-c", 0)
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(remotes=[a, b, c]))
    router.config.delegation = {
        "targets": [{"taskPattern": "code review", "provider": "tier-a", "model": "a"}],
        "fallback": [{"provider": "tier-b", "model": "b"}, {"provider": "tier-c", "model": "c"}],
        "defaults": {"maxCost": 0.1, "maxIterations": 3, "timeoutSec": 120},
    }

    res = await router.chat("please code review")
    assert a.calls == 1
    assert b.calls == 1
    assert c.calls == 1
    assert "ok from tier-c" in res.text
    assert len([e for e in res.events if e.type == "fallback"]) == 2
    await router.stop()


async def test_skips_quota_exhausted_providers(tmp_path) -> None:
    remote = FlakyRemote("quota-provider", 0)
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(remotes=[remote]))
    router.quota.set_quotas({"quota-provider": {"window": "daily", "tokenLimit": 100}})
    router.quota.record("quota-provider", 100)

    res = await router.chat("will be skipped")
    assert remote.calls == 0
    assert any(e.type == "quota_skip" for e in res.events)
    assert "Delegation failed" in res.text
    await router.stop()


async def test_records_remote_usage_against_quotas_on_success(tmp_path) -> None:
    remote = FlakyRemote("metered", 0)
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(remotes=[remote]))
    router.quota.set_quotas({"metered": {"window": "daily", "tokenLimit": 1000}})
    router.config.delegation = {
        "targets": [],
        "fallback": [{"provider": "metered", "model": "m"}],
        "defaults": {"maxCost": 0.1, "maxIterations": 3, "timeoutSec": 120},
    }

    await router.chat("billing check")
    assert router.quota.state("metered") is not None
    assert router.quota.state("metered").used > 0
    await router.stop()


async def test_delegation_timeout_failure(tmp_path) -> None:
    class HangingRemote(IRemoteProvider):
        type = "openai-compat"
        name = "hang"

        async def call(
            self,
            model: str,
            messages: list[dict],
            options: ProviderCallOptions | None = None,
        ) -> ProviderCallResult:
            import asyncio

            await asyncio.sleep(60)
            return ProviderCallResult(content="never")

    remote = HangingRemote()
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(remotes=[remote]))
    router.config.delegation = {
        "targets": [],
        "fallback": [{"provider": "hang", "model": "h"}],
        "defaults": {"maxCost": 0.1, "maxIterations": 3, "timeoutSec": 1},
    }

    start = time.time()

    res = await router.chat("slow task")
    assert "Delegation failed" in res.text
    assert time.time() - start < 30  # timeout (1s) fired; did not hang 60s
    await router.stop()


async def test_fallback_event_names_the_error_class(tmp_path) -> None:
    """A 429, a timeout and a bad key must be distinguishable in the log."""
    primary = FlakyRemote("primary", 1)
    backup = FlakyRemote("backup", 0)
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(remotes=[primary, backup]))
    router.config.delegation = {
        "targets": [
            {
                "taskPattern": "complex",
                "provider": "primary",
                "model": "p",
                "fallback": [{"provider": "backup", "model": "b"}],
            }
        ],
        "defaults": {"maxCost": 0.1, "maxIterations": 3, "timeoutSec": 120},
    }

    res = await router.chat("complex thing")
    fallback = next(e for e in res.events if e.type == "fallback")
    assert fallback.data["errorClass"] == "RuntimeError"
    assert "rate limited" in str(fallback.data["error"])
    await router.stop()


async def test_midstream_failure_ends_turn_instead_of_gluing_fallback(tmp_path) -> None:
    """`_delegate` used to append the next provider to half an answer.

    Once `RehydratingTap` has sent a delta, SSE cannot take it back. The second
    provider must not run, and the client gets an explicit error instead of two
    overlapping answers.
    """
    primary = MidStreamRemote("primary")
    backup = FlakyRemote("backup", 0)
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(remotes=[primary, backup]))
    router.config.delegation = {
        "targets": [],
        "fallback": [{"provider": "primary", "model": "p"}, {"provider": "backup", "model": "b"}],
        "defaults": {"maxCost": 0.1, "maxIterations": 3, "timeoutSec": 120},
    }

    chunks: list[str] = []
    res = await router.chat_messages(
        [{"role": "user", "content": "complex thing"}],
        ChatMessagesOptions(on_token=chunks.append),
    )
    assert primary.calls == 1
    assert backup.calls == 0
    assert chunks == ["first ", "second"]
    assert res.text == ""
    err = next(e for e in res.events if e.type == "error")
    assert err.data["midStream"] is True
    assert err.data["errorClass"] == "RuntimeError"
    assert "connection reset" in str(err.data["error"])
    await router.stop()


async def test_midstream_failure_in_agentic_relay_does_not_glue_fallback(tmp_path) -> None:
    """The harness relay loop has the same commitment as `_delegate`."""
    primary = MidStreamRemote("primary")
    backup = FlakyRemote("backup", 0)
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(remotes=[primary, backup]))
    router.config.delegation = {
        "targets": [],
        "fallback": [{"provider": "primary", "model": "p"}, {"provider": "backup", "model": "b"}],
        "defaults": {"maxCost": 0.1, "maxIterations": 3, "timeoutSec": 120},
    }

    chunks: list[str] = []
    res = await router.chat_messages(
        [{"role": "user", "content": "use a tool"}],
        ChatMessagesOptions(
            on_token=chunks.append,
            tools=[{"type": "function", "function": {"name": "read", "parameters": {}}}],
        ),
    )
    assert primary.calls == 1
    assert backup.calls == 0
    assert chunks == ["first ", "second"]
    assert res.text == ""
    assert any(e.type == "error" and e.data.get("midStream") for e in res.events)
    await router.stop()


async def test_parallel_delegations_respect_one_quota_slot(tmp_path) -> None:
    """Five concurrent turns against room for one: only one reaches the provider.

    The old check-then-record was separated by network time, so every parallel
    request passed and the provider was overspent by five answers.
    """
    import asyncio

    class SlowRemote(IRemoteProvider):
        type = "openai-compat"
        name = "metered"

        def __init__(self) -> None:
            self.calls = 0

        async def call(
            self,
            model: str,
            messages: list[dict],
            options: ProviderCallOptions | None = None,
        ) -> ProviderCallResult:
            self.calls += 1
            await asyncio.sleep(0.05)
            return ProviderCallResult(
                content="ok", model=model, tokens_in=10, tokens_out=5, cost=0.001
            )

    remote = SlowRemote()
    router = await Outfall.init(_cfg_path(tmp_path), RouterDeps(remotes=[remote]))
    router.quota.set_quotas({"metered": {"window": "daily", "tokenLimit": 600}})
    router.config.delegation = {
        "targets": [],
        "fallback": [{"provider": "metered", "model": "m"}],
        "defaults": {"maxCost": 0.1, "maxIterations": 3, "timeoutSec": 120},
    }

    results = await asyncio.gather(*(router.chat(f"billing check {i}") for i in range(5)))
    assert remote.calls == 1
    assert sum("ok" in r.text for r in results) == 1
    assert sum("Delegation failed" in r.text for r in results) == 4
    await router.stop()
