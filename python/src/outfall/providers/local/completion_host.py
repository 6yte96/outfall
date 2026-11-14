"""A worker host that is only a completion engine.

Nothing is rendered or parsed on the far side: outfall sends the prompt bytes
from `contracts/worker_protocol.py` and reads the reply with the same module's
parser. That is the arrangement in which "what we trained is what we run" is a
property of the code rather than a hope, and it is the only arrangement that
survives what the runtimes actually do — see the protocol module's docstring for
the measurements.

Speaks to any OpenAI-compatible `/completions` endpoint: a managed or remote
llama.cpp server, vLLM, TGI, a codespace. Chat-shaped hosts that do their own
templating are `local.provider: "openai"`.
"""

from __future__ import annotations

import time
from typing import Any, Literal

import httpx

from outfall.contracts.tool_grammar import tool_call_grammar
from outfall.contracts.tool_surface import forced_tool_name, tools_for_choice
from outfall.contracts.worker_protocol import (
    history_tool_names,
    parse_worker_reply,
    render_worker_prompt,
)
from outfall.providers.remote.base import TokenCallback, _elapsed, _run_token_cb
from outfall.providers.remote.sse import iter_sse_json

from .base import GenerateOptions, GenerateResult, ILocalProvider, LoadOptions, ModelStats

DEFAULT_N_CTX = 8192
DEFAULT_MAX_TOKENS = 512
STOP_SEQUENCES = ["<|end|>"]
CONNECT_TIMEOUT_SEC = 15.0
WRITE_TIMEOUT_SEC = 60.0


class CompletionHostProvider(ILocalProvider):
    type = "completions"

    #: How long a probe result is trusted; `/api/status` polls every 10 s.
    PROBE_TTL_SEC = 10.0

    def __init__(
        self,
        base_url: str,
        model_id: str = "worker",
        timeout_sec: float | None = None,
        api_key: str | None = None,
        grammar: bool = True,
    ) -> None:
        self.model_id = model_id
        #: Send a GBNF grammar with a tools turn, so a malformed call cannot be
        #: sampled at all (docs/history/ROADMAP.md §2). Off is the baseline arm: the
        #: release bar is measured both ways, and a host that rejects an unknown
        #: `grammar` field needs a way out that is not a code change.
        self.grammar = grammar
        self._base_url = base_url.rstrip("/")
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else None
        # Same trap as the remote providers: httpx's 5s default would kill a
        # worker on a slow CPU or a slow link. The read phase is unlimited
        # unless a caller asks otherwise; the caller's cancel scope is the bound.
        self._client = httpx.AsyncClient(
            base_url=self._base_url,
            headers=headers,
            timeout=httpx.Timeout(
                connect=CONNECT_TIMEOUT_SEC,
                read=timeout_sec,
                write=WRITE_TIMEOUT_SEC,
                pool=CONNECT_TIMEOUT_SEC,
            ),
        )
        self._loaded = False
        self._n_ctx = DEFAULT_N_CTX
        self._total_tokens = 0
        self._total_latency_ms = 0
        self._calls = 0
        self._probe_at = 0.0
        self._probe_error: str | None = None

    async def probe(self) -> None:
        """Confirm the host still answers; `stats()` reports what it found.

        A server behind a tunnel that died is not "ready", however it was
        launched. `GET /models` is served by llama.cpp and every
        OpenAI-compatible host, so this is the cheapest real check.
        """
        now = time.monotonic()
        if now - self._probe_at < self.PROBE_TTL_SEC:
            return
        self._probe_at = now
        try:
            res = await self._client.get("/models", timeout=3.0)
            res.raise_for_status()
            self._probe_error = None
        except Exception as err:  # noqa: BLE001 - any failure is "unreachable"
            self._probe_error = str(err) or type(err).__name__

    async def load(self, model_path: str, options: LoadOptions | None = None) -> None:
        if model_path:
            self.model_id = model_path
        if options and options.n_ctx:
            self._n_ctx = options.n_ctx
        self._loaded = True

    async def unload(self) -> None:
        self._loaded = False
        await self._client.aclose()

    async def generate(
        self,
        messages: list[dict],
        options: GenerateOptions | None = None,
    ) -> GenerateResult:
        opts = options or GenerateOptions()
        start = time.perf_counter()
        # The surface the turn actually offers. `tool_choice: "none"` removes
        # it, a named tool narrows it, and the compact form keeps a small
        # worker's context for the conversation instead of the schemas.
        tools = tools_for_choice(opts.tools, opts.tool_choice) or None
        prompt = render_worker_prompt(messages, tools)
        body: dict[str, Any] = {
            "model": self.model_id,
            "prompt": prompt,
            "max_tokens": opts.max_tokens or DEFAULT_MAX_TOKENS,
            "temperature": opts.temperature if opts.temperature is not None else 0.1,
            # The protocol terminator is never optional; the caller's stops ride
            # alongside it rather than replacing it.
            "stop": [*STOP_SEQUENCES, *(opts.stop or [])],
            "cache_prompt": True,
        }
        if opts.top_p is not None:
            body["top_p"] = opts.top_p
        if opts.top_k is not None:
            body["top_k"] = opts.top_k
        if opts.seed is not None:
            body["seed"] = opts.seed
        # llama.cpp constrains sampling to this grammar, which makes the
        # measured shape failures unsamplable rather than merely rejected
        # afterwards: a call cannot carry a fabricated result, name a tool
        # nobody offered, or invent an argument key. Prose stays reachable, so
        # whether to call at all remains the model's decision — unless the
        # caller used `tool_choice: "required"`, which is their decision, not
        # the router's.
        grammar = (
            tool_call_grammar(
                tools,
                require_call=bool(opts.tool_choice == "required" or forced_tool_name(opts.tool_choice)),
                max_calls=1 if opts.parallel_tool_calls is False else None,
            )
            if self.grammar
            else None
        )
        if grammar is not None:
            body["grammar"] = grammar
        # A call is the *whole* reply, so a streamed prefix could be call text:
        # the caller would receive the JSON as content and then again as a call.
        # With tools offered the reply is classified before anything is handed
        # over; a text answer only waits for its own generation, which is short.
        if opts.on_token and not opts.tools:
            text, tokens_in, tokens_out, finish = await self._stream(body, opts.on_token)
        else:
            text, tokens_in, tokens_out, finish = await self._once(body)

        reply = parse_worker_reply(text, tools, extra_names=history_tool_names(messages))
        latency_ms = _elapsed(start)
        self._calls += 1
        self._total_tokens += tokens_out
        self._total_latency_ms += latency_ms
        return GenerateResult(
            text=reply.text,
            tool_calls=reply.tool_calls,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            latency_ms=latency_ms,
            model_id=self.model_id,
            finish_reason="tool_calls" if reply.tool_calls else finish,
        )

    async def _once(self, body: dict[str, Any]) -> tuple[str, int, int, str | None]:
        response = await self._client.post("/completions", json=body)
        response.raise_for_status()
        data = response.json()
        choice = (data.get("choices") or [{}])[0]
        usage = data.get("usage") or {}
        finish = choice.get("finish_reason")
        return (
            str(choice.get("text") or ""),
            int(usage.get("prompt_tokens") or 0),
            int(usage.get("completion_tokens") or 0),
            finish if isinstance(finish, str) else None,
        )

    async def _stream(
        self, body: dict[str, Any], on_token: TokenCallback
    ) -> tuple[str, int, int, str | None]:
        payload = {**body, "stream": True, "stream_options": {"include_usage": True}}
        chunks: list[str] = []
        tokens_in = 0
        tokens_out = 0
        finish: str | None = None
        async with self._client.stream("POST", "/completions", json=payload) as response:
            response.raise_for_status()
            async for data in iter_sse_json(response.aiter_text()):
                usage = data.get("usage")
                if isinstance(usage, dict):
                    tokens_in = int(usage.get("prompt_tokens") or tokens_in or 0)
                    tokens_out = int(usage.get("completion_tokens") or tokens_out or 0)
                choices = data.get("choices")
                if not isinstance(choices, list) or not choices:
                    continue
                choice = choices[0]
                piece = choice.get("text")
                if piece:
                    chunks.append(str(piece))
                    await _run_token_cb(on_token, str(piece))
                reason = choice.get("finish_reason")
                if isinstance(reason, str) and reason:
                    finish = reason
        return "".join(chunks), tokens_in, tokens_out, finish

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
            context_max=self._n_ctx,
            total_tokens_generated=self._total_tokens,
            avg_latency_ms=self._total_latency_ms // self._calls if self._calls else 0,
            error=self._probe_error,
        )


__all__ = ["CompletionHostProvider"]
