"""Port of `src/providers/registry.ts` — multi-account provider registry.

Each configured account gets its own provider instance; calls round-robin
across them and fail over to the next account on error.
"""

from __future__ import annotations

import builtins
from dataclasses import dataclass, field

from alone_router.contracts import ProviderConfig

from .remote.anthropic import AnthropicConfig, AnthropicProvider
from .remote.base import IRemoteProvider, ProviderCallOptions, ProviderCallResult
from .remote.openai_compat import OpenAICompatConfig, OpenAICompatProvider

type ConfiguredProvider = IRemoteProvider | ProviderConfig


@dataclass
class Pool:
    instances: list[IRemoteProvider] = field(default_factory=list)
    cursor: int = 0
    labels: list[str] = field(default_factory=list)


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
            self._pools[cfg.name] = Pool(instances=instances, cursor=0, labels=labels)
            self._instances.extend(instances)
            return
        p = config
        self._pools[p.name] = Pool(instances=[p], cursor=0, labels=[p.name])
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
        pool = self._pools.get(provider_name)
        if not pool or not pool.instances:
            raise KeyError(f"Remote provider not found: {provider_name}")
        n = len(pool.instances)
        for attempt in range(n):
            idx = pool.cursor % n
            pool.cursor = (pool.cursor + 1) % n
            try:
                return await pool.instances[idx].call(model, messages, options)
            except Exception as exc:
                if attempt == n - 1:
                    raise
                print(f"[alone-router] {provider_name} account {idx + 1} failed, failing over: {exc}")
        raise KeyError(f"Remote provider not found: {provider_name}")

    async def aclose(self) -> None:
        for inst in list(self._instances):
            closer = getattr(inst, "aclose", None)
            if closer is not None:
                await closer()
        self._instances.clear()
        self._pools.clear()


__all__ = ["RemoteProviderRegistry", "account_keys", "build_provider"]
