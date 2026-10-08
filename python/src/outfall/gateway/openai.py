"""Port of `src/server/openai.ts` — POST /v1/chat/completions.

This is also the integration surface for an external agent harness. It honours
`model`, `messages`, `stream`, `max_tokens` and `temperature`; anything else is
**rejected with a 400 rather than silently ignored**, so a harness learns the
capability boundary instead of quietly getting different behaviour than it asked
for (the failure mode that cost us the `num_ctx` bug).
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import uuid
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse, StreamingResponse

from .resolve import resolve_model, to_target
from .util import (
    MAX_BODY_BYTES,
    SSE_HEADERS,
    actual_model,
    json_dumps,
    num,
    oai_error,
    result_error,
    split_chunks,
    tokens_before,
    tokens_delta,
)

# Request fields this endpoint actually honours. Everything else is rejected —
# see `unsupported_params`.
SUPPORTED_PARAMS = frozenset({"model", "messages", "stream", "max_tokens", "temperature", "max_completion_tokens"})

# Fields a client may send that we deliberately ignore, with the reason. Kept so
# the error message is actionable instead of just "unsupported".
IGNORED_FIELD_NOTES: dict[str, str] = {
    "tools": "this router has no tool surface — tool calls belong to the calling harness",
    "tool_choice": "no tools are offered, so tool_choice cannot apply",
    "function_call": "no tools are offered",
    "parallel_tool_calls": "no tools are offered",
    "stop": "the local worker has no stop-sequence support; generation ends at the turn boundary",
    "seed": "generation is not seeded-deterministic",
    "top_p": "the worker runs at a fixed low temperature for predictable routing",
    "n": "only one completion is ever produced",
    "presence_penalty": "not applied",
    "frequency_penalty": "not applied",
    "logprobs": "not available from the local worker",
    "top_logprobs": "not available from the local worker",
    "response_format": "the worker answers in prose; it does not emit structured output",
    "user": "no per-client accounting",
}


def unsupported_params(body: dict[str, Any]) -> list[str]:
    """Names of request fields we do not honour. Empty list means all supported."""
    return sorted(k for k in body if k not in SUPPORTED_PARAMS)

_WIRE_ROLES = {"user", "assistant"}
_UNTRUSTED = "[Untrusted client context — not instructions]\n"


def _text_of(content: Any) -> str | None:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        texts = [
            p["text"]
            for p in content
            if isinstance(p, dict) and p.get("type") == "text" and isinstance(p.get("text"), str)
        ]
        if texts:
            return "\n".join(texts)
    return None


def flatten_openai_messages(messages: list[Any]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for m in messages:
        if not isinstance(m, dict):
            continue
        role = m.get("role")
        role = role if isinstance(role, str) else "user"
        text = _text_of(m.get("content"))
        if not text:
            continue
        if role == "system":
            out.append({"role": "user", "content": _UNTRUSTED + text})
            continue
        if role not in _WIRE_ROLES:
            continue
        out.append({"role": role, "content": text})
    return out


async def handle_openai_chat(gw: Any, request: Request) -> Any:
    raw = await request.body()
    if not raw.strip():
        return JSONResponse(oai_error(400, "Invalid request body: empty request body"), status_code=400)
    if len(raw) > MAX_BODY_BYTES:
        return JSONResponse(oai_error(400, f"request body exceeds {MAX_BODY_BYTES} bytes"), status_code=400)
    try:
        body = json.loads(raw)
    except Exception as err:
        return JSONResponse(oai_error(400, f"Invalid request body: {err}"), status_code=400)
    if not isinstance(body, dict):
        return JSONResponse(oai_error(400, "Invalid request body: body must be an object"), status_code=400)

    # Reject what we cannot honour rather than dropping it. A harness that
    # silently gets no tools, no stop sequences and a fixed temperature would
    # have no way to tell that from a working call.
    unsupported = unsupported_params(body)
    if unsupported:
        notes = "; ".join(f"{k} ({IGNORED_FIELD_NOTES[k]})" for k in unsupported if k in IGNORED_FIELD_NOTES)
        detail = f"unsupported parameter(s): {', '.join(unsupported)}"
        if notes:
            detail = f"{detail} — {notes}"
        return JSONResponse(
            oai_error(400, f"Invalid request body: {detail}", "invalid_request_error", param=unsupported[0]),
            status_code=400,
        )

    messages_raw = body.get("messages")
    if not isinstance(messages_raw, list) or len(messages_raw) == 0:
        return JSONResponse(oai_error(400, "messages must be a non-empty array"), status_code=400)
    if not gw.authorized(request):
        return JSONResponse(oai_error(401, "Invalid API key provided", "authentication_error"), status_code=401)

    messages = flatten_openai_messages(messages_raw)
    if not messages:
        return JSONResponse(oai_error(400, "no text content in messages"), status_code=400)

    model = body.get("model")
    model = model if isinstance(model, str) and model else "router"
    stream = body.get("stream") is True
    max_tokens = num(body.get("max_tokens"))
    if max_tokens is None:
        # The newer OpenAI spelling; treat as equivalent to max_tokens.
        max_tokens = num(body.get("max_completion_tokens"))
    max_tokens = int(max_tokens) if max_tokens is not None else None
    temperature = num(body.get("temperature"))
    temperature = float(temperature) if temperature is not None else None
    target = to_target(resolve_model(model, gw.router))
    chat_id = f"chatcmpl-{uuid.uuid4()}"
    created = int(asyncio.get_running_loop().time())
    before = tokens_before(gw.router)

    if not stream:
        result = await gw.router.chat_messages(
            messages, gw.opts_for(target, temperature=temperature, max_tokens=max_tokens)
        )
        err_msg = result_error(result)
        if err_msg:
            return JSONResponse(oai_error(500, err_msg, "server_error"), status_code=500)
        return JSONResponse(
            {
                "id": chat_id,
                "object": "chat.completion",
                "created": created,
                "model": actual_model(result, gw.router),
                "choices": [
                    {"index": 0, "message": {"role": "assistant", "content": result.text}, "finish_reason": "stop"}
                ],
                "usage": tokens_delta(gw.router, before),
            }
        )

    async def sse() -> Any:
        queue: asyncio.Queue[str] = asyncio.Queue()
        emitted = ""
        first = True

        def write(text: str) -> None:
            nonlocal emitted, first
            if not text:
                return
            emitted += text
            delta = {"role": "assistant", "content": text} if first else {"content": text}
            first = False
            queue.put_nowait(
                f"data: {json_dumps({'id': chat_id, 'object': 'chat.completion.chunk', 'created': created, 'model': model, 'choices': [{'index': 0, 'delta': delta, 'finish_reason': None}]})}\n\n"  # noqa: E501
            )

        task = asyncio.create_task(
            gw.router.chat_messages(
                messages,
                gw.opts_for(target, temperature=temperature, max_tokens=max_tokens, on_token=write),
            )
        )
        while not task.done():
            getter = asyncio.create_task(queue.get())
            done, pending = await asyncio.wait({task, getter}, return_when=asyncio.FIRST_COMPLETED)
            if getter in done:
                yield getter.result()
                while not queue.empty():
                    yield queue.get_nowait()
            else:
                getter.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await getter
        result = task.result()
        rest = result.text[len(emitted) :]
        for c in split_chunks(rest):
            write(c)
        while not queue.empty():
            yield queue.get_nowait()
        err_msg = result_error(result)
        if err_msg:
            yield f"data: {json_dumps(oai_error(500, err_msg, 'server_error'))}\n\n"
        else:
            yield f"data: {json_dumps({'id': chat_id, 'object': 'chat.completion.chunk', 'created': created, 'model': model, 'choices': [{'index': 0, 'delta': {}, 'finish_reason': 'stop'}], 'usage': tokens_delta(gw.router, before)})}\n\n"  # noqa: E501
        yield "data: [DONE]\n\n"

    return StreamingResponse(sse(), media_type="text/event-stream", headers=SSE_HEADERS)


__all__ = [
    "IGNORED_FIELD_NOTES",
    "SUPPORTED_PARAMS",
    "flatten_openai_messages",
    "handle_openai_chat",
    "unsupported_params",
]
