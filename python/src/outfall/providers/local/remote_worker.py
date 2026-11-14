"""Port of `src/providers/local/remote-worker.ts`.

Runs the "local" worker through any remote OpenAI-compatible endpoint. The
worker model stays a small model — the privacy layer guards everything that
reaches frontier providers, and nothing else does.
"""

from __future__ import annotations

import time
from typing import Literal

from outfall.providers.remote.base import (
    IRemoteProvider,
    ProviderCallOptions,
)

from .base import GenerateOptions, GenerateResult, ILocalProvider, LoadOptions, ModelStats

#: The window assumed for a hosted endpoint that says nothing about its own.
DEFAULT_CONTEXT_MAX = 8192


class RemoteWorkerProvider(ILocalProvider):
    type = "openai"

    #: How long a probe result is trusted. `/api/status` polls every 10 s; a
    #: dead tunnel must not look alive, and a live one must not be hit per poll.
    PROBE_TTL_SEC = 10.0

    def __init__(
        self,
        remote: IRemoteProvider,
        model_id: str,
        reasoning_effort: str | None = None,
        context_max: int = DEFAULT_CONTEXT_MAX,
    ) -> None:
        self._remote = remote
        self.model_id = model_id
        #: The operator's `local.nCtx`, not a guess. A hosted worker can hold far
        #: more than 8192 (one measured Ollama model reports 8192 while the
        #: operator raised the window to 65536), and the router refuses a turn
        #: that does not fit the number reported here.
        self._context_max = context_max
        self._reasoning_effort = reasoning_effort
        self._loaded = False
        self._total_tokens = 0
        self._total_latency = 0
        self._total_calls = 0
        self._probe_at = 0.0
        self._probe_error: str | None = None

    async def probe(self) -> None:
        now = time.monotonic()
        if now - self._probe_at < self.PROBE_TTL_SEC:
            return
        self._probe_at = now
        probe = getattr(self._remote, "probe", None)
        if not callable(probe):
            return
        try:
            self._probe_error = await probe()
        except Exception as err:  # noqa: BLE001 - any failure is "unreachable"
            self._probe_error = str(err) or type(err).__name__

    async def load(self, model_path: str, options: LoadOptions | None = None) -> None:
        if options and options.n_ctx:
            self._context_max = options.n_ctx
        self._loaded = True

    async def unload(self) -> None:
        self._loaded = False

    async def generate(
        self,
        messages: list[dict],
        options: GenerateOptions | None = None,
    ) -> GenerateResult:
        if not self._loaded:
            raise RuntimeError("Model not loaded")
        opts = options or GenerateOptions()
        res = await self._remote.call(
            self.model_id,
            messages,
            ProviderCallOptions(
                max_tokens=opts.max_tokens,
                temperature=opts.temperature,
                top_p=opts.top_p,
                top_k=opts.top_k,
                stop=opts.stop,
                seed=opts.seed,
                stream=opts.on_token is not None,
                on_token=opts.on_token,
                tools=opts.tools,
                tool_choice=opts.tool_choice,
                parallel_tool_calls=opts.parallel_tool_calls,
                reasoning_effort=self._reasoning_effort,
            ),
        )
        self._total_tokens += res.tokens_out
        self._total_latency += res.latency_ms
        self._total_calls += 1
        return GenerateResult(
            text=res.content,
            tokens_in=res.tokens_in,
            tokens_out=res.tokens_out,
            latency_ms=res.latency_ms,
            model_id=self.model_id,
            tool_calls=res.tool_calls,
        )

    def stats(self) -> ModelStats:
        status: Literal["ready", "loading", "error"]
        if self._probe_error is not None:
            status = "error"
        elif self._loaded:
            status = "ready"
        else:
            status = "loading"
        return ModelStats(
            model_id=self.model_id,
            status=status,
            memory_usage_mb=0,
            context_used=0,
            context_max=self._context_max,
            total_tokens_generated=self._total_tokens,
            avg_latency_ms=round(self._total_latency / self._total_calls) if self._total_calls else 0,
            error=self._probe_error,
        )


__all__ = ["RemoteWorkerProvider"]
