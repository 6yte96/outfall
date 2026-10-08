"""Port of `src/providers/remote/openai-compat.ts` — OpenAI-compatible provider.

Thin `httpx` wrapper replacing the `openai` SDK. One shared pooled
`AsyncClient` per provider so connections/keep-alives are reused across calls.
"""

from __future__ import annotations

import time
from dataclasses import dataclass

import httpx

from .base import (
    IRemoteProvider,
    ProviderCallOptions,
    ProviderCallResult,
    _elapsed,
    _run_token_cb,
    estimate_cost,
)
from .sse import iter_sse_json

DEFAULT_OPENAI_BASE = "https://api.openai.com/v1"
MAX_TOKENS = 4096
TEMPERATURE = 0.1


@dataclass
class OpenAICompatConfig:
    name: str
    api_key: str
    base_url: str | None = None
    models: list[str] = None  # type: ignore[assignment]
    default_model: str | None = None
    pricing: tuple[float, float] | None = None


class OpenAICompatProvider(IRemoteProvider):
    type = "openai-compat"

    def __init__(self, config: OpenAICompatConfig) -> None:
        self.name = config.name
        self._config = config
        self._client = httpx.AsyncClient(
            base_url=config.base_url or DEFAULT_OPENAI_BASE,
            headers={"Authorization": f"Bearer {config.api_key}"},
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def call(
        self,
        model: str,
        messages: list[dict],
        options: ProviderCallOptions | None = None,
    ) -> ProviderCallResult:
        opts = options or ProviderCallOptions()
        start = time.perf_counter()
        base = {
            "model": model,
            "messages": messages,
            "max_tokens": opts.max_tokens or MAX_TOKENS,
            "temperature": opts.temperature if opts.temperature is not None else TEMPERATURE,
        }

        content: list[str] = []
        tokens_in = 0
        tokens_out = 0
        actual_model = model

        if opts.stream:
            base["stream"] = True
            base["stream_options"] = {"include_usage": True}
            async with self._client.stream("POST", "/chat/completions", json=base) as resp:
                resp.raise_for_status()
                async for chunk in iter_sse_json(resp.aiter_text()):
                    c_model = chunk.get("model")
                    if c_model:
                        actual_model = c_model
                    usage = chunk.get("usage")
                    if isinstance(usage, dict):
                        tokens_in = usage.get("prompt_tokens", tokens_in) or tokens_in
                        tokens_out = usage.get("completion_tokens", tokens_out) or tokens_out
                    choices = chunk.get("choices")
                    if choices:
                        delta = choices[0].get("delta") or {}
                        d = delta.get("content")
                        if d:
                            content.append(d)
                            if opts.on_token:
                                await _run_token_cb(opts.on_token, d)
        else:
            resp = await self._client.post("/chat/completions", json=base)
            resp.raise_for_status()
            data = resp.json()
            actual_model = data.get("model") or model
            choices = data.get("choices") or []
            if choices:
                content.append((choices[0].get("message") or {}).get("content") or "")
            usage = data.get("usage") or {}
            tokens_in = usage.get("prompt_tokens", 0) or 0
            tokens_out = usage.get("completion_tokens", 0) or 0

        text = "".join(content)
        pricing = self._config.pricing
        return ProviderCallResult(
            content=text,
            model=actual_model,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost=estimate_cost(tokens_in, tokens_out, pricing),
            latency_ms=_elapsed(start),
        )


__all__ = ["DEFAULT_OPENAI_BASE", "MAX_TOKENS", "OpenAICompatConfig", "OpenAICompatProvider", "TEMPERATURE"]
