"""Port of `src/providers/remote/types.ts` — remote provider interface."""

from __future__ import annotations

import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

# on_token may be sync or async; the provider awaits result if awaitable.
TokenCallback = Callable[[str], Awaitable[None] | None]


@dataclass
class ProviderCallOptions:
    max_tokens: int | None = None
    temperature: float | None = None
    top_p: float | None = None
    top_k: int | None = None
    stop: list[str] | None = None
    seed: int | None = None
    stream: bool = False
    on_token: TokenCallback | None = None
    # Tool definitions forwarded verbatim on the wire (OpenAI `tools` schema).
    # The provider relays them; it never interprets or executes them.
    tools: list[dict[str, Any]] | None = None
    tool_choice: Any = None
    # OpenAI's `parallel_tool_calls: false` means at most one call this turn.
    parallel_tool_calls: bool | None = None
    #: Passed through as `reasoning_effort` when set (Ollama: "none" disables
    #: a thinking model's hidden reasoning on the OpenAI-compatible endpoint).
    reasoning_effort: str | None = None
    # Reserved: cancellation is handled by the caller's async task/cancel scope,
    # which propagates into httpx automatically.


@dataclass
class ProviderCallResult:
    content: str = ""
    model: str = ""
    tokens_in: int = 0
    tokens_out: int = 0
    cost: float = 0.0
    latency_ms: int = 0
    # Canonical OpenAI-shaped calls — see contracts/tool_calls.py.
    tool_calls: list[dict[str, Any]] = field(default_factory=list)


class IRemoteProvider(Protocol):
    type: Literal["anthropic", "openai-compat"]
    name: str

    async def call(
        self,
        model: str,
        messages: list[dict],
        options: ProviderCallOptions | None = None,
    ) -> ProviderCallResult: ...


def estimate_cost(
    tokens_in: int,
    tokens_out: int,
    pricing: tuple[float, float] | None,
) -> float:
    """Compute cost from (input_per_mtok, output_per_mtok); 0 when no pricing."""
    if not pricing:
        return 0.0
    input_per_mtok, output_per_mtok = pricing
    return (tokens_in / 1_000_000) * input_per_mtok + (tokens_out / 1_000_000) * output_per_mtok


def _elapsed(start: float) -> int:
    return max(0, round((time.perf_counter() - start) * 1000))


async def _run_token_cb(cb: TokenCallback, chunk: str) -> None:
    res = cb(chunk)
    if res is not None:
        await res


__all__ = [
    "IRemoteProvider",
    "ProviderCallOptions",
    "ProviderCallResult",
    "TokenCallback",
    "_elapsed",
    "_run_token_cb",
    "estimate_cost",
]
