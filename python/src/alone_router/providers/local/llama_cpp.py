"""Optional llama-cpp-python worker (replaces `node-llama-cpp`).

Only imported when `local.provider` is `node-llama-cpp`. Requires the optional
`llama-cpp-python` dependency; the router falls back to a console error when it
is missing.
"""

from __future__ import annotations

import contextlib
import time
from typing import Any

from .base import GenerateOptions, GenerateResult, ILocalProvider, LoadOptions, ModelStats


class LlamaCppProvider(ILocalProvider):
    type = "node-llama-cpp"

    def __init__(self, llm: Any) -> None:
        self._llm = llm  # llama_cpp.Llama instance (duck-typed to avoid hard dep)
        self.model_id: str = ""
        self._loaded = False
        self._total_tokens = 0
        self._total_latency = 0
        self._total_calls = 0
        self._context_max = 8192

    async def load(self, model_path: str, options: LoadOptions | None = None) -> None:
        self.model_id = model_path
        if options and options.n_ctx:
            self._context_max = options.n_ctx
        self._loaded = True

    async def unload(self) -> None:
        self._loaded = False
        llm = getattr(self, "_llm", None)
        if llm is not None:
            with contextlib.suppress(Exception):
                llm.close()

    @staticmethod
    def _role_line(msg: dict) -> str:
        role = msg.get("role", "")
        content = msg.get("content", "")
        if role in ("system", "user", "assistant", "tool"):
            return f"{role}: {content}"
        return str(content)

    async def generate(
        self,
        messages: list[dict],
        options: GenerateOptions | None = None,
    ) -> GenerateResult:
        if not self._loaded:
            raise RuntimeError("Model not loaded")
        opts = options or GenerateOptions()
        "\n".join(LlamaCppProvider._role_line(m) for m in messages)
        start = time.perf_counter()

        def _run() -> Any:
            return self._llm.create_chat_completion(
                messages=messages,
                max_tokens=opts.max_tokens or 2048,
                temperature=opts.temperature if opts.temperature is not None else 0.1,
                stop=opts.stop or [],
            )

        data = await __import__("asyncio").to_thread(_run)
        content = ""
        choices = data.get("choices") or []
        if choices:
            msg = choices[0].get("message") or {}
            content = msg.get("content") or ""
        usage = data.get("usage") or {}
        tokens_in = int(usage.get("prompt_tokens") or 0)
        tokens_out = int(usage.get("completion_tokens") or 0)
        latency_ms = max(0, round((time.perf_counter() - start) * 1000))

        self._total_tokens += tokens_out
        self._total_latency += latency_ms
        self._total_calls += 1
        return GenerateResult(
            text=content.strip(),
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            latency_ms=latency_ms,
            model_id=self.model_id,
        )

    def stats(self) -> ModelStats:
        return ModelStats(
            model_id=self.model_id,
            status="ready" if self._loaded else "loading",
            memory_usage_mb=0,
            context_used=0,
            context_max=self._context_max,
            total_tokens_generated=self._total_tokens,
            avg_latency_ms=round(self._total_latency / self._total_calls) if self._total_calls else 0,
        )


__all__ = ["LlamaCppProvider"]
