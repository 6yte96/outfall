"""Port of `src/providers/remote/openai-compat.ts` — OpenAI-compatible provider.

Thin `httpx` wrapper replacing the `openai` SDK. One shared pooled
`AsyncClient` per provider so connections/keep-alives are reused across calls.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any

import httpx

from outfall import __version__
from outfall.contracts.tool_calls import arguments_text, normalize_tool_calls

from .base import (
    IRemoteProvider,
    ProviderCallOptions,
    ProviderCallResult,
    _elapsed,
    _run_token_cb,
    estimate_cost,
)
from .sse import iter_sse_json

#: Some OpenAI-compatible hosts sit behind a bot filter that rejects the default
#: httpx signature (Groq answers Cloudflare 1010 without a UA). Identify the
#: product instead of masquerading as a browser; an `outfall/...` UA is accepted.
USER_AGENT = f"outfall/{__version__}"

DEFAULT_OPENAI_BASE = "https://api.openai.com/v1"
MAX_TOKENS = 4096
TEMPERATURE = 0.1

#: Host-side transient statuses. 429 is deliberately absent: the registry owns
#: rate limits (failover, cooldown), so retrying one account here would hide it.
RETRYABLE_STATUS = (500, 502, 503, 504)
RETRY_ATTEMPTS = 3


async def _retry_delay(attempt: int, response: Any = None) -> None:
    import asyncio
    import contextlib

    wait = 2**attempt
    if response is not None:
        with contextlib.suppress(TypeError, ValueError):
            wait = float(response.headers.get("retry-after") or wait)
    await asyncio.sleep(min(wait, 20))

# httpx's defaults are 5s for every phase, which is a trap for this provider:
# it is used for local workers on slow CPUs and for workers that do not live on
# this machine at all, where one turn can take minutes. Delegation calls are
# already bounded by the router (`asyncio.timeout(timeout_sec)`); a worker turn
# is bounded by the client's cancel scope, which propagates into httpx. So the
# read phase is unlimited unless a caller asks otherwise, and the phases that
# should never hang are given room.
CONNECT_TIMEOUT_SEC = 15.0
WRITE_TIMEOUT_SEC = 60.0


@dataclass
class OpenAICompatConfig:
    name: str
    api_key: str
    base_url: str | None = None
    models: list[str] = None  # type: ignore[assignment]
    default_model: str | None = None
    pricing: tuple[float, float] | None = None
    # Read timeout in seconds. None (the default) means "as long as it takes".
    timeout_sec: float | None = None
    #: Default `reasoning_effort` for this provider's calls; a caller-level
    #: option still wins. None sends no field.
    reasoning_effort: str | None = None
    #: Default sampling temperature. None keeps TEMPERATURE (0.1); a host that
    #: accepts only one value (SubQ requires 1) sets it in its provider config.
    temperature: float | None = None
    #: Retry a transient 5xx before failing. Off by default: a registry-managed
    #: remote should fail over to another account instead. The single-host
    #: worker turns it on.
    retry_transient: bool = False


class OpenAICompatProvider(IRemoteProvider):
    type = "openai-compat"

    def __init__(self, config: OpenAICompatConfig) -> None:
        self.name = config.name
        self._config = config
        self._client = httpx.AsyncClient(
            base_url=config.base_url or DEFAULT_OPENAI_BASE,
            headers={
                "Authorization": f"Bearer {config.api_key}",
                "User-Agent": USER_AGENT,
                "Accept": "application/json",
            },
            timeout=httpx.Timeout(
                connect=CONNECT_TIMEOUT_SEC,
                read=config.timeout_sec,
                write=WRITE_TIMEOUT_SEC,
                pool=CONNECT_TIMEOUT_SEC,
            ),
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def probe(self) -> str | None:
        """Is the endpoint answering? None when it is, an error string when not.

        `stats()` used to report "ready" from a flag set at load time, so a
        worker behind a dead tunnel looked alive forever. This is a short
        `GET /models` — the one request every OpenAI-compatible host serves —
        and the caller decides how often to ask.
        """
        try:
            res = await self._client.get("/models", timeout=3.0)
            res.raise_for_status()
        except Exception as err:
            return str(err) or type(err).__name__
        return None

    async def call(
        self,
        model: str,
        messages: list[dict],
        options: ProviderCallOptions | None = None,
    ) -> ProviderCallResult:
        opts = options or ProviderCallOptions()
        start = time.perf_counter()
        base: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "max_tokens": opts.max_tokens or MAX_TOKENS,
            "temperature": (
                opts.temperature
                if opts.temperature is not None
                else (self._config.temperature if self._config.temperature is not None else TEMPERATURE)
            ),
        }
        # OpenAI's chat schema has no top_k; sending it to a strict
        # OpenAI-compatible provider is a 400, not a hint. Anthropic and the
        # local llama.cpp host apply it where their wire supports it.
        for key, value in (
            ("top_p", opts.top_p),
            ("stop", opts.stop),
            ("seed", opts.seed),
        ):
            if value is not None:
                base[key] = value
        if opts.tools:
            # Forwarded verbatim. The provider upstream decides whether to call
            # one; the router relays whatever comes back and executes nothing.
            base["tools"] = opts.tools
            if opts.tool_choice is not None:
                base["tool_choice"] = opts.tool_choice
            if opts.parallel_tool_calls is not None:
                base["parallel_tool_calls"] = opts.parallel_tool_calls
        effort: str | None = (
            opts.reasoning_effort if opts.reasoning_effort is not None else self._config.reasoning_effort
        )
        if effort is not None:
            # Opt-in, and only meaningful to hosts that know the field (Ollama
            # maps "none" to think=false). Omitted unless configured.
            base["reasoning_effort"] = effort

        content: list[str] = []
        tokens_in = 0
        tokens_out = 0
        actual_model = model
        tool_calls: list[dict[str, Any]] = []

        if opts.stream:
            base["stream"] = True
            base["stream_options"] = {"include_usage": True}
            # Indexed slots: OpenAI streams tool calls as fragments — id and
            # name once, `function.arguments` split across chunks.
            tool_acc: dict[int, dict[str, str]] = {}
            # Retry a transient host status before any chunk is consumed; a
            # failure once tokens have gone out is not retried (it would
            # duplicate them).
            attempts = RETRY_ATTEMPTS if self._config.retry_transient else 1
            for _attempt in range(attempts):
                async with self._client.stream("POST", "/chat/completions", json=base) as resp:
                    if resp.status_code in RETRYABLE_STATUS and _attempt + 1 < attempts:
                        await _retry_delay(_attempt, resp)
                        continue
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
                            for pos, tc in enumerate(delta.get("tool_calls") or []):
                                if not isinstance(tc, dict):
                                    continue
                                idx = tc.get("index")
                                if not isinstance(idx, int):
                                    idx = pos
                                slot = tool_acc.setdefault(idx, {"id": "", "name": "", "args": ""})
                                cid = tc.get("id")
                                if isinstance(cid, str) and cid:
                                    slot["id"] = cid
                                fn = tc.get("function")
                                if isinstance(fn, dict):
                                    nm = fn.get("name")
                                    if isinstance(nm, str) and nm:
                                        slot["name"] = nm
                                    args = fn.get("arguments")
                                    if isinstance(args, str):
                                        slot["args"] += args
                                    elif args is not None:
                                        slot["args"] += arguments_text(args)
                break
            tool_calls = normalize_tool_calls(
                [
                    {"id": s["id"], "function": {"name": s["name"], "arguments": s["args"]}}
                    for _, s in sorted(tool_acc.items())
                ]
            )
        else:
            attempts = RETRY_ATTEMPTS if self._config.retry_transient else 1
            for _attempt in range(attempts):
                resp = await self._client.post("/chat/completions", json=base)
                if resp.status_code in RETRYABLE_STATUS and _attempt + 1 < attempts:
                    await _retry_delay(_attempt, resp)
                    continue
                resp.raise_for_status()
                break
            data = resp.json()
            actual_model = data.get("model") or model
            choices = data.get("choices") or []
            if choices:
                message = choices[0].get("message") or {}
                content.append(message.get("content") or "")
                tool_calls = normalize_tool_calls(message.get("tool_calls"))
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
            tool_calls=tool_calls,
        )


__all__ = ["DEFAULT_OPENAI_BASE", "MAX_TOKENS", "OpenAICompatConfig", "OpenAICompatProvider", "TEMPERATURE"]
