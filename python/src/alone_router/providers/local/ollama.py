"""Port of `src/providers/local/ollama.ts` — zero-dependency Ollama worker via httpx."""

from __future__ import annotations

import time
from typing import Literal

import httpx

from .base import GenerateOptions, GenerateResult, ILocalProvider, LoadOptions, ModelStats

DEFAULT_OLLAMA_BASE = "http://localhost:11434"


class OllamaProvider(ILocalProvider):
    type = "ollama"

    def __init__(self) -> None:
        self.model_id: str = ""
        self._base_url: str = DEFAULT_OLLAMA_BASE
        self._client: httpx.AsyncClient | None = None
        self._loaded = False
        self._total_tokens = 0
        self._total_latency = 0
        self._total_calls = 0
        self._error: str | None = None
        self._context_max = 8192

    async def load(self, model_path: str, options: LoadOptions | None = None) -> None:
        self.model_id = model_path
        self._base_url = options.base_url if options and options.base_url else DEFAULT_OLLAMA_BASE
        if options and options.n_ctx is not None:
            self._context_max = options.n_ctx

        self._client = httpx.AsyncClient(base_url=self._base_url, timeout=None)
        res = await self._client.get("/api/tags", timeout=10)
        if res.status_code >= 400:
            await self.aclose()
            raise RuntimeError(f"Ollama not reachable at {self._base_url}")

        found = False
        try:
            data = res.json()
            found = any(
                isinstance(m, dict) and str(m.get("name", "")).startswith(model_path)
                for m in (data.get("models") or [])
            )
        except Exception:
            found = False
        if not found:
            print(f'Model "{model_path}" not found in Ollama. Pull it: ollama pull {model_path}')

        self._loaded = True

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    async def unload(self) -> None:
        await self.aclose()
        self._loaded = False

    def _client_or_raise(self) -> httpx.AsyncClient:
        if not self._loaded or self._client is None:
            raise RuntimeError("Model not loaded")
        return self._client

    async def generate(
        self,
        messages: list[dict],
        options: GenerateOptions | None = None,
    ) -> GenerateResult:
        opts = options or GenerateOptions()
        client = self._client_or_raise()

        def role_line(msg: dict) -> str:
            role = msg.get("role", "")
            content = msg.get("content", "")
            if role in ("system", "user", "assistant", "tool"):
                return f"{role}: {content}"
            return str(content)

        prompt = "\n".join(role_line(m) for m in messages)
        start = time.perf_counter()

        body: dict = {
            "model": self.model_id,
            "prompt": prompt,
            "options": {
                "num_predict": opts.max_tokens or 2048,
                "temperature": opts.temperature if opts.temperature is not None else 0.1,
                "top_p": opts.top_p if opts.top_p is not None else 0.9,
            },
            "stream": False,
        }
        if opts.stop:
            # Ollama treats an empty-string stop as "stop immediately" and returns
            # an empty completion — drop empties rather than truncating generation.
            stops = [s for s in opts.stop if s]
            if stops:
                body["options"]["stop"] = stops
        if self._context_max > 0:
            # The configured context must actually reach the runtime, otherwise
            # Ollama silently uses its own default (4096) and long tool loops
            # get truncated mid-conversation.
            body["options"]["num_ctx"] = self._context_max

        res = await client.post("/api/generate", json=body)
        if res.status_code >= 400:
            raise RuntimeError(f"Ollama error ({res.status_code}): {res.text[:200]}")

        data = res.json()
        if not isinstance(data, dict) or not isinstance(data.get("response"), str):
            raise RuntimeError(f"Ollama returned unexpected response: {str(data)[:200]}")

        latency_ms = max(0, round((time.perf_counter() - start) * 1000))
        tokens_in = int(data.get("prompt_eval_count") or 0)
        tokens_out = int(data.get("eval_count") or 0)

        self._total_tokens += tokens_out
        self._total_latency += latency_ms
        self._total_calls += 1

        return GenerateResult(
            text=data["response"].strip(),
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            latency_ms=latency_ms,
            model_id=self.model_id,
        )

    def stats(self) -> ModelStats:
        status: Literal["ready", "loading", "error"] = (
            "error" if self._error else ("ready" if self._loaded else "loading")
        )
        return ModelStats(
            model_id=self.model_id,
            status=status,
            memory_usage_mb=0,
            context_used=0,
            context_max=self._context_max,
            total_tokens_generated=self._total_tokens,
            avg_latency_ms=round(self._total_latency / self._total_calls) if self._total_calls else 0,
            error=self._error,
        )


__all__ = ["DEFAULT_OLLAMA_BASE", "OllamaProvider"]
