"""Port of `src/providers/local/types.ts` — local worker interface."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

from alone_router.providers.remote.base import TokenCallback


@dataclass
class GenerateOptions:
    max_tokens: int | None = None
    temperature: float | None = None
    top_p: float | None = None
    stop: list[str] | None = None
    on_token: TokenCallback | None = None


@dataclass
class GenerateResult:
    text: str = ""
    tokens_in: int = 0
    tokens_out: int = 0
    latency_ms: int = 0
    model_id: str = ""


@dataclass
class ModelStats:
    model_id: str = ""
    status: Literal["ready", "loading", "error"] = "loading"
    memory_usage_mb: int = 0
    context_used: int = 0
    context_max: int = 8192
    total_tokens_generated: int = 0
    avg_latency_ms: int = 0
    error: str | None = None


@dataclass
class LoadOptions:
    n_ctx: int | None = None
    n_gpu_layers: int | None = None
    base_url: str | None = None


class ILocalProvider(Protocol):
    type: str
    model_id: str

    async def load(self, model_path: str, options: LoadOptions | None = None) -> None: ...

    async def unload(self) -> None: ...

    async def generate(
        self,
        messages: list[dict],
        options: GenerateOptions | None = None,
    ) -> GenerateResult: ...

    def stats(self) -> ModelStats: ...


__all__ = [
    "GenerateOptions",
    "GenerateResult",
    "ILocalProvider",
    "LoadOptions",
    "ModelStats",
]
