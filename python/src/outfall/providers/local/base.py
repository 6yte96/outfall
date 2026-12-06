"""Port of `src/providers/local/types.ts` — local worker interface."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

from outfall.providers.remote.base import TokenCallback


@dataclass
class GenerateOptions:
    max_tokens: int | None = None
    temperature: float | None = None
    top_p: float | None = None
    top_k: int | None = None
    stop: list[str] | None = None
    seed: int | None = None
    on_token: TokenCallback | None = None
    # Tool definitions forwarded to the runtime (OpenAI `tools` schema). The
    # worker may emit tool calls; the router relays them back to the harness
    # and executes nothing.
    tools: list[dict[str, Any]] | None = None
    # The caller's `tool_choice`. `none` removes the surface, a named tool
    # narrows it, and `required` makes the grammar insist on a call.
    tool_choice: Any = None
    # OpenAI's `parallel_tool_calls: false` means at most one call this turn.
    parallel_tool_calls: bool | None = None


@dataclass
class GenerateResult:
    text: str = ""
    tokens_in: int = 0
    tokens_out: int = 0
    latency_ms: int = 0
    model_id: str = ""
    # Canonical OpenAI-shaped calls — see contracts/tool_calls.py.
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    # Why generation ended, when the runtime says. `length` means the output cap
    # was hit, which is not a stop and must not be reported as one.
    finish_reason: str | None = None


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
