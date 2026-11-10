"""Port of `src/providers/local/remote-worker.ts`.

Runs the "local" worker through any remote OpenAI-compatible endpoint. The
worker model stays a small model — the privacy layer guards everything that
reaches frontier providers, and nothing else does.
"""

from __future__ import annotations

from outfall.providers.remote.base import (
    IRemoteProvider,
    ProviderCallOptions,
)

from .base import GenerateOptions, GenerateResult, ILocalProvider, LoadOptions, ModelStats


class RemoteWorkerProvider(ILocalProvider):
    type = "openai"

    def __init__(self, remote: IRemoteProvider, model_id: str, reasoning_effort: str | None = None) -> None:
        self._remote = remote
        self.model_id = model_id
        self._reasoning_effort = reasoning_effort
        self._loaded = False
        self._total_tokens = 0
        self._total_latency = 0
        self._total_calls = 0

    async def load(self, model_path: str, options: LoadOptions | None = None) -> None:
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
                stream=opts.on_token is not None,
                on_token=opts.on_token,
                tools=opts.tools,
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
        return ModelStats(
            model_id=self.model_id,
            status="ready" if self._loaded else "loading",
            memory_usage_mb=0,
            context_used=0,
            context_max=8192,
            total_tokens_generated=self._total_tokens,
            avg_latency_ms=round(self._total_latency / self._total_calls) if self._total_calls else 0,
        )


__all__ = ["RemoteWorkerProvider"]
