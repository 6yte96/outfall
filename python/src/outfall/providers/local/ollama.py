"""Port of `src/providers/local/ollama.ts` — zero-dependency Ollama worker via httpx.

Uses Ollama's **`/api/chat`**, not `/api/generate`. That distinction matters:
`/api/chat` takes a message list and applies the model's own chat template
(ChatML for Qwen), so the model sees real turn boundaries and can emit its end
turn. `/api/generate` takes a bare completion-style string, so the model gets no
structural signal for "my turn ended" and keeps generating until `num_predict` —
which is what made the worker run to its token cap and appear to hang.

`role_line()` built a hand-rolled `"role: content"` blob for that reason. It is
gone: roles now travel as roles.
"""

from __future__ import annotations

import contextlib
import json
import time
from typing import Any, Literal

import httpx

from outfall.contracts.tool_calls import normalize_tool_calls, to_ollama_tool_calls

from .base import GenerateOptions, GenerateResult, ILocalProvider, LoadOptions, ModelStats

DEFAULT_OLLAMA_BASE = "http://localhost:11434"

# Roles Ollama accepts. Anything else is coerced to `user` rather than dropped,
# so a malformed history degrades instead of vanishing. `tool` carries tool
# results back to the model; `developer` is OpenAI's system-like role and maps
# to `system`.
_CHAT_ROLES = {"system", "user", "assistant", "tool"}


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

        chat: list[dict[str, Any]] = []
        for m in messages:
            role = str(m.get("role", "user"))
            if role == "developer":
                role = "system"
            if role not in _CHAT_ROLES:
                role = "user"
            entry: dict[str, Any] = {"role": role, "content": str(m.get("content", "") or "")}
            calls = m.get("tool_calls")
            if role == "assistant" and isinstance(calls, list) and calls:
                # Ollama's template renders these back into its `<|tool_call|>`
                # block; without them the model sees a tool result with no call
                # it could belong to.
                entry["tool_calls"] = to_ollama_tool_calls(calls)
            if role == "tool":
                name = m.get("name") or m.get("tool_name")
                if isinstance(name, str) and name:
                    entry["tool_name"] = name
            chat.append(entry)

        start = time.perf_counter()

        body: dict = {
            "model": self.model_id,
            "messages": chat,
            "options": {
                "num_predict": opts.max_tokens or 2048,
                "temperature": opts.temperature if opts.temperature is not None else 0.1,
                "top_p": opts.top_p if opts.top_p is not None else 0.9,
            },
            "stream": opts.on_token is not None,
        }
        if opts.tools:
            # The runtime applies the model's tool template; the router only
            # relays. Ollama ignores tool schemas for models without the
            # `tools` capability rather than failing the call.
            body["tools"] = opts.tools
        if opts.stop:
            # Ollama treats an empty-string stop as "stop immediately" and returns
            # an empty completion — drop empties rather than truncating generation.
            stops = [s for s in opts.stop if s]
            if stops:
                body["options"]["stop"] = stops
        if self._context_max > 0:
            # The configured context must actually reach the runtime, otherwise
            # Ollama silently uses its own default (4096) and long conversations
            # get truncated mid-history.
            body["options"]["num_ctx"] = self._context_max

        tokens_in = 0
        tokens_out = 0
        tool_calls: list[dict[str, Any]] = []
        finish_reason: str | None = None

        if opts.on_token is not None:
            # Streaming keeps a slow turn alive: a harness watching the stream
            # sees tokens instead of multi-minute silence, and CPU inference is
            # exactly the case where a buffered turn trips idle timeouts. Tool
            # calls arrive whole, in their own chunks, and are collected.
            text_parts: list[str] = []
            seen_calls: set[tuple[str, str, str]] = set()
            async with client.stream("POST", "/api/chat", json=body) as res:
                if res.status_code >= 400:
                    detail = (await res.aread())[:200]
                    raise RuntimeError(f"Ollama error ({res.status_code}): {detail!r}")
                async for line in res.aiter_lines():
                    if not line.strip():
                        continue
                    with contextlib.suppress(json.JSONDecodeError):
                        chunk = json.loads(line)
                        if not isinstance(chunk, dict):
                            continue
                        piece = ""
                        message = chunk.get("message")
                        if isinstance(message, dict):
                            content = message.get("content")
                            if isinstance(content, str):
                                piece = content
                            for call in normalize_tool_calls(message.get("tool_calls")):
                                key = (
                                    str(call.get("id")),
                                    str(call["function"]["name"]),
                                    str(call["function"]["arguments"]),
                                )
                                if key not in seen_calls:
                                    seen_calls.add(key)
                                    tool_calls.append(call)
                        if piece:
                            text_parts.append(piece)
                            pending = opts.on_token(piece)
                            if pending is not None:
                                await pending
                        if chunk.get("done"):
                            tokens_in = int(chunk.get("prompt_eval_count") or 0)
                            tokens_out = int(chunk.get("eval_count") or 0)
                            reason = chunk.get("done_reason")
                            finish_reason = reason if isinstance(reason, str) and reason else None
            text = "".join(text_parts)
        else:
            res = await client.post("/api/chat", json=body)
            if res.status_code >= 400:
                raise RuntimeError(f"Ollama error ({res.status_code}): {res.text[:200]}")

            data = res.json()
            if not isinstance(data, dict):
                raise RuntimeError(f"Ollama returned unexpected response: {str(data)[:200]}")
            message = data.get("message")
            raw = message.get("content") if isinstance(message, dict) else None
            if not isinstance(raw, str):
                raise RuntimeError(f"Ollama returned unexpected response: {str(data)[:200]}")
            text = raw
            tool_calls = normalize_tool_calls(message.get("tool_calls") if isinstance(message, dict) else None)
            tokens_in = int(data.get("prompt_eval_count") or 0)
            tokens_out = int(data.get("eval_count") or 0)
            reason = data.get("done_reason")
            finish_reason = reason if isinstance(reason, str) and reason else None

        latency_ms = max(0, round((time.perf_counter() - start) * 1000))

        self._total_tokens += tokens_out
        self._total_latency += latency_ms
        self._total_calls += 1

        return GenerateResult(
            text=text.strip(),
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            latency_ms=latency_ms,
            model_id=self.model_id,
            tool_calls=tool_calls,
            finish_reason=finish_reason,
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
