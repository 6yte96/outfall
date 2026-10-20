"""Port of `test/helpers.ts` — fake local/remote providers for tests."""

from __future__ import annotations

import re

from outfall.providers.local.base import (
    GenerateOptions,
    GenerateResult,
    ILocalProvider,
    LoadOptions,
    ModelStats,
)
from outfall.providers.remote.base import (
    IRemoteProvider,
    ProviderCallOptions,
    ProviderCallResult,
)


class FakeLocal(ILocalProvider):
    type = "fake-local"

    def __init__(self, responses: list[str | GenerateResult] | None = None, context_max: int = 8192) -> None:
        self.responses: list[str | GenerateResult] = list(responses or [])
        self.model_id = "fake-1.5b"
        self.context_max = context_max
        self.prompt_history: list[list[dict]] = []
        self.last_options: GenerateOptions | None = None

    async def load(self, model_path: str, options: LoadOptions | None = None) -> None:
        self.model_id = model_path

    async def unload(self) -> None:
        pass

    async def generate(
        self,
        messages: list[dict],
        options: GenerateOptions | None = None,
    ) -> GenerateResult:
        self.prompt_history.append(messages)
        self.last_options = options
        item = self.responses.pop(0) if self.responses else "Answer: fallback"
        if isinstance(item, GenerateResult):
            result = item
        else:
            result = GenerateResult(
                text=item,
                tokens_in=5,
                tokens_out=len(item),
                latency_ms=10,
                model_id=self.model_id,
            )
        if options and options.on_token and result.text:
            for chunk in re.findall(r".{1,3}", result.text, flags=re.DOTALL):
                res = options.on_token(chunk)
                if res is not None:
                    await res
        return result

    def stats(self) -> ModelStats:
        return ModelStats(
            model_id=self.model_id,
            status="ready",
            memory_usage_mb=0,
            context_used=0,
            context_max=self.context_max,
            total_tokens_generated=0,
            avg_latency_ms=10,
        )


class FakeRemote(IRemoteProvider):
    type = "openai-compat"

    def __init__(
        self, name: str, result: str = "fake remote answer", tool_calls: list[dict] | None = None
    ) -> None:
        self.name = name
        self.result = result
        self.tool_calls = list(tool_calls or [])
        self.calls: list[dict] = []
        self.options: list[ProviderCallOptions | None] = []

    async def call(
        self,
        model: str,
        messages: list[dict],
        options: ProviderCallOptions | None = None,
    ) -> ProviderCallResult:
        self.calls.append({"model": model, "messages": messages})
        self.options.append(options)
        return ProviderCallResult(
            content=self.result,
            model=model,
            tokens_in=50,
            tokens_out=30,
            cost=0.01,
            latency_ms=500,
            tool_calls=list(self.tool_calls),
        )


__all__ = ["FakeLocal", "FakeRemote"]
