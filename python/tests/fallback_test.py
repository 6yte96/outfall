"""Port of `test/fallback.test.ts` — failover chains, quota gating, compression."""

from __future__ import annotations

import time

from alone_router.core.router import AloneRouter, RouterDeps
from alone_router.providers.remote.base import IRemoteProvider, ProviderCallOptions, ProviderCallResult

from .helpers import FakeLocal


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
    router = await AloneRouter.init(_cfg_path(tmp_path), RouterDeps(remotes=[primary, backup]))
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
    router = await AloneRouter.init(_cfg_path(tmp_path), RouterDeps(remotes=[a, b, c]))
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
    router = await AloneRouter.init(_cfg_path(tmp_path), RouterDeps(remotes=[remote]))
    router.quota.set_quotas({"quota-provider": {"window": "daily", "tokenLimit": 100}})
    router.quota.record("quota-provider", 100)

    res = await router.chat("will be skipped")
    assert remote.calls == 0
    assert any(e.type == "quota_skip" for e in res.events)
    assert "Delegation failed" in res.text
    await router.stop()


async def test_records_remote_usage_against_quotas_on_success(tmp_path) -> None:
    remote = FlakyRemote("metered", 0)
    router = await AloneRouter.init(_cfg_path(tmp_path), RouterDeps(remotes=[remote]))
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


async def test_emits_compression_event_and_shrinks_oversized_reads(tmp_path) -> None:
    big_file = tmp_path / "listing.txt"
    big_file.write_text("\n".join(f"./module-{i}/src/index.ts" for i in range(400)))
    local = FakeLocal([f'TOOL file.read {{"path":"{big_file}"}}', "Answer: done"])
    router = await AloneRouter.init(_cfg_path(tmp_path), RouterDeps(local=local))
    router.config.tools = {
        "enabled": True,
        "allowList": ["file.read"],
        "cwd": str(tmp_path),
        "compression": {"enabled": True, "maxInputChars": 50},
    }
    await router.apply_config({"tools": router.config.tools})

    res = await router.chat("read the file")
    comp = next((e for e in res.events if e.type == "compression"), None)
    assert comp is not None
    assert comp.data.get("filter") == "listing"
    assert comp.data.get("savedChars", 0) > 0
    stats = router.compression_stats()
    assert stats.calls == 1
    assert stats.saved_chars == comp.data.get("savedChars")
    await router.stop()


async def test_worker_tool_loop_compression_limit_honored(tmp_path) -> None:
    big_file = tmp_path / "big.log"
    big_file.write_text("\n".join(f"line {i} of the log" for i in range(300)))
    local = FakeLocal([f'TOOL file.read {{"path":"{big_file}"}}', "ok done"])
    router = await AloneRouter.init(_cfg_path(tmp_path), RouterDeps(local=local))
    router.config.tools = {
        "enabled": True,
        "allowList": ["file.read"],
        "cwd": str(tmp_path),
        "compression": {"enabled": False},
    }
    await router.apply_config({"tools": router.config.tools})

    res = await router.chat("read the log")
    assert res.text == "ok done"
    assert [e for e in res.events if e.type == "compression"] == []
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
    router = await AloneRouter.init(_cfg_path(tmp_path), RouterDeps(remotes=[remote]))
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
