"""Port of `src/providers/registry.ts` — multi-account provider registry.

Each configured account gets its own provider instance; calls round-robin
across them and fail over to the next account on error.

Round-robin alone is not enough: a revoked key keeps being drawn until it
happens to be the one picked, so every request pays a wasted attempt and some
fail outright. Each account therefore carries health and an exponential backoff
(`providers/health.py`), and accounts in cooldown are skipped.
"""

from __future__ import annotations

import builtins
from dataclasses import dataclass, field

from outfall.contracts import ProviderConfig

from .health import AccountHealth, PoolHealth
from .remote.anthropic import AnthropicConfig, AnthropicProvider
from .remote.base import IRemoteProvider, ProviderCallOptions, ProviderCallResult
from .remote.openai_compat import OpenAICompatConfig, OpenAICompatProvider

type ConfiguredProvider = IRemoteProvider | ProviderConfig


@dataclass
class Pool:
    instances: list[IRemoteProvider] = field(default_factory=list)
    cursor: int = 0
    labels: list[str] = field(default_factory=list)
    health: PoolHealth = field(default_factory=lambda: PoolHealth(provider=""))


def build_provider(cfg: ProviderConfig, api_key: str) -> IRemoteProvider:
    pricing = None
    if cfg.pricing is not None:
        pricing = (cfg.pricing.input_per_mtok, cfg.pricing.output_per_mtok)
    if cfg.type == "anthropic":
        return AnthropicProvider(
            AnthropicConfig(
                name=cfg.name,
                api_key=api_key,
                models=cfg.models,
                default_model=cfg.default_model,
                pricing=pricing,
            )
        )
    if cfg.type == "openai-compat":
        return OpenAICompatProvider(
            OpenAICompatConfig(
                name=cfg.name,
                api_key=api_key,
                base_url=cfg.base_url,
                models=cfg.models,
                default_model=cfg.default_model,
                pricing=pricing,
                reasoning_effort=cfg.reasoning_effort,
                temperature=cfg.temperature,
            )
        )
    raise ValueError(f"Unknown remote provider type: {cfg.type}")


def account_keys(cfg: ProviderConfig) -> list[dict[str, str | None]]:
    keys: list[dict[str, str | None]] = []
    if cfg.api_key:
        keys.append({"api_key": cfg.api_key, "name": None})
    for acc in cfg.accounts:
        keys.append({"api_key": acc.api_key, "name": acc.name})
    if not keys:
        keys.append({"api_key": "", "name": None})
    return keys


class RegistryFacade:
    """Duck-typed IRemoteProvider facade; calls round-robin across a pool."""

    def __init__(self, registry: RemoteProviderRegistry, name: str, ptype: str) -> None:
        self.name = name
        self.type = ptype
        self._registry = registry

    async def call(
        self,
        model: str,
        messages: list[dict[str, str]],
        options: ProviderCallOptions | None = None,
    ) -> ProviderCallResult:
        return await self._registry.call(self.name, model, messages, options)


def is_provider(obj: ConfiguredProvider) -> bool:
    return not isinstance(obj, ProviderConfig)


class RemoteProviderRegistry:
    def __init__(self) -> None:
        self._pools: dict[str, Pool] = {}
        self._instances: list[IRemoteProvider] = []

    def register(self, config: ConfiguredProvider) -> None:
        if isinstance(config, ProviderConfig):
            cfg = config
            builders = account_keys(cfg)
            instances: list[IRemoteProvider] = []
            labels: list[str] = []
            for i, account in enumerate(builders):
                label = account["name"] or (cfg.name if len(builders) == 1 else f"{cfg.name}#{i + 1}")
                labels.append(label)
                instances.append(build_provider(cfg, account["api_key"] if isinstance(account["api_key"], str) else ""))
            health = PoolHealth(
                provider=cfg.name, accounts=[AccountHealth(label=lbl) for lbl in labels]
            )
            self._pools[cfg.name] = Pool(instances=instances, cursor=0, labels=labels, health=health)
            self._instances.extend(instances)
            return
        p = config
        self._pools[p.name] = Pool(
            instances=[p],
            cursor=0,
            labels=[p.name],
            health=PoolHealth(provider=p.name, accounts=[AccountHealth(label=p.name)]),
        )
        self._instances.append(p)

    def remove(self, name: str) -> None:
        pool = self._pools.pop(name, None)
        if pool:
            self._instances = [i for i in self._instances if i not in pool.instances]

    def get(self, name: str) -> RegistryFacade | None:
        pool = self._pools.get(name)
        if not pool:
            return None
        ptype = getattr(pool.instances[0], "type", "openai-compat") if pool.instances else "openai-compat"
        return RegistryFacade(self, name, ptype)

    def list(self) -> builtins.list[str]:
        return list(self._pools.keys())

    def accounts(self, name: str) -> builtins.list[str]:
        pool = self._pools.get(name)
        return list(pool.labels) if pool else []

    async def call(
        self,
        provider_name: str,
        model: str,
        messages: builtins.list[dict[str, str]],
        options: ProviderCallOptions | None = None,
    ) -> ProviderCallResult:
        """Call the pool, skipping accounts that are in cooldown.

        Round-robin alone keeps drawing a revoked key until it happens to be the
        one picked, so every request pays a wasted attempt and some fail outright
        even though another account would have worked. Accounts in cooldown are
        skipped; if *every* account is cooling down the soonest to recover is
        tried rather than failing immediately, because a call is better than a
        hard error.
        """
        pool = self._pools.get(provider_name)
        if not pool or not pool.instances:
            raise KeyError(f"Remote provider not found: {provider_name}")
        n = len(pool.instances)
        accounts = pool.health.accounts
        if len(accounts) < n:
            # A pool registered directly with a raw provider, or a config changed
            # underneath us. Pad so indices always line up.
            accounts.extend(AccountHealth(label=f"{provider_name}#{i}") for i in range(len(accounts), n))

        # `order` returns available indices first, then cooling ones by soonest
        # expiry. Start from the round-robin cursor so healthy pools still rotate.
        order = pool.health.order()
        rotated = order[pool.cursor % len(order) :] + order[: pool.cursor % len(order)]
        pool.cursor = (pool.cursor + 1) % max(1, n)

        last_error: Exception | None = None
        for idx in rotated:
            acct = accounts[idx]
            if not acct.available():
                continue
            try:
                result = await pool.instances[idx].call(model, messages, options)
            except Exception as exc:
                acct.record_failure(exc)
                last_error = exc
                label = pool.labels[idx] if idx < len(pool.labels) else f"#{idx + 1}"
                print(
                    f"[outfall] {provider_name}/{label} failed "
                    f"({acct.last_failure_class}), backing off {acct.backoff_level}: {exc}"
                )
                continue
            acct.record_success()
            return result

        if last_error is not None:
            raise last_error
        raise RuntimeError(
            f"Every account for {provider_name} is in backoff; "
            f"next retry in {min(a.cooldown_remaining() for a in accounts):.0f}s"
        )

    def health_summary(self) -> dict[str, builtins.list[dict[str, object]]]:
        """Per-account health for `GET /api/status` and the dashboard."""
        return {name: pool.health.summary() for name, pool in self._pools.items()}

    def pool_health(self, provider_name: str) -> PoolHealth | None:
        pool = self._pools.get(provider_name)
        return pool.health if pool else None

    async def aclose(self) -> None:
        for inst in list(self._instances):
            closer = getattr(inst, "aclose", None)
            if closer is not None:
                await closer()
        self._instances.clear()
        self._pools.clear()


__all__ = ["RemoteProviderRegistry", "account_keys", "build_provider"]
