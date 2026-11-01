"""Port of `src/server/openai.ts` — POST /v1/chat/completions.

This is also the integration surface for an external agent harness. It honours
`model`, `messages`, `stream`, `max_tokens`, `temperature`, `tools` and
`tool_choice`; anything else is **rejected with a 400 rather than silently
ignored**, so a harness learns the capability boundary instead of quietly
getting different behaviour than it asked for (the failure mode that cost us
the `num_ctx` bug).

A request that carries tool definitions — or tool history — is an **agentic
relay turn**: the calling harness owns the loop, so the router passes its
system prompt, its conversation and its tool schemas through, and relays the
model's tool calls back. The router executes nothing.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
import uuid
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse, StreamingResponse

from outfall.contracts.tool_calls import normalize_tool_calls

from .resolve import resolve_model, to_target
from .util import (
    MAX_BODY_BYTES,
    SSE_HEADERS,
    SSE_QUEUE_MAX,
    actual_model,
    enqueue_bounded,
    finish_reason,
    json_dumps,
    num,
    oai_error,
    result_error,
    route_summary,
    split_chunks,
    tokens_before,
    tokens_delta,
)

# Request fields this endpoint actually honours. Everything else is rejected —
# see `unsupported_params`.
SUPPORTED_PARAMS = frozenset(
    {
        "model",
        "messages",
        "stream",
        "max_tokens",
        "temperature",
        "max_completion_tokens",
        "tools",
        "tool_choice",
        "store",
        "stream_options",
        "outfall",
    }
)

# Header spelling of the private marker. `x-outfall-private: true` is the
# harness-facing switch; the body form is `{"outfall": {"private": true}}`.
PRIVATE_HEADER = "x-outfall-private"


def parse_private(body: dict[str, Any], request: Any) -> tuple[bool, str | None]:
    """The request's private marker, from the body object or the header.

    Private is a promise, not a hint: a malformed value is refused rather than
    read as "not private", because silently downgrading it would let a typo
    turn a no-crossing task into a delegating one.
    """
    private = False
    block = body.get("outfall")
    if block is not None:
        if not isinstance(block, dict):
            return False, "outfall must be an object"
        unknown = sorted(k for k in block if k != "private")
        if unknown:
            return False, f"unsupported outfall key(s): {', '.join(unknown)}"
        if "private" in block:
            if not isinstance(block["private"], bool):
                return False, "outfall.private must be a boolean"
            private = block["private"]
    header = request.headers.get(PRIVATE_HEADER)
    if header is not None:
        value = header.strip().lower()
        if value not in ("true", "false", "1", "0"):
            return False, f"{PRIVATE_HEADER} must be true or false"
        private = private or value in ("true", "1")
    return private, None

# Fields a client may send that we deliberately ignore, with the reason. Kept so
# the error message is actionable instead of just "unsupported".
IGNORED_FIELD_NOTES: dict[str, str] = {
    "function_call": "the legacy function_call spelling is not honoured; use tools/tool_choice",
    "parallel_tool_calls": "not forwarded; the model decides how many calls it emits",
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

# Roles a harness may send in an agentic turn. `developer` is OpenAI's
# instruction role and travels as `system`.
_RELAY_ROLES = {"system", "user", "assistant", "tool", "developer"}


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


def validate_tools(tools: Any) -> str | None:
    """None when the tool array is usable, else the problem, named."""
    if not isinstance(tools, list):
        return "tools must be an array"
    for i, t in enumerate(tools):
        if not isinstance(t, dict):
            return f"tools[{i}] must be an object"
        if t.get("type") != "function":
            return f'tools[{i}].type must be "function"'
        fn = t.get("function")
        if not isinstance(fn, dict) or not isinstance(fn.get("name"), str) or not fn.get("name"):
            return f"tools[{i}].function.name must be a non-empty string"
    return None


def validate_stream_options(value: Any) -> str | None:
    """`include_usage` is honoured (usage always rides the final chunk); the rest
    of the object would be a promise this router cannot make."""
    if not isinstance(value, dict):
        return "stream_options must be an object"
    unknown = sorted(k for k in value if k != "include_usage")
    if unknown:
        return f"unsupported stream_options key(s): {', '.join(unknown)}"
    if "include_usage" in value and not isinstance(value["include_usage"], bool):
        return "stream_options.include_usage must be a boolean"
    return None


def relay_messages_from_openai(messages: list[Any]) -> list[dict[str, Any]]:
    """Full-fidelity messages for an agentic turn.

    Unlike `flatten_openai_messages` this keeps the caller's system prompt as a
    system message, assistant `tool_calls`, and `tool` results: the harness's
    protocol history is the model's state, and rewriting it would break the
    loop. Roles outside the OpenAI chat set are rejected rather than coerced —
    a harness sending the legacy `function` role should learn to send `tool`,
    not silently lose the result.
    """
    out: list[dict[str, Any]] = []
    for i, m in enumerate(messages):
        if not isinstance(m, dict):
            raise ValueError(f"messages[{i}] must be an object")
        role = m.get("role")
        if not isinstance(role, str) or role not in _RELAY_ROLES:
            raise ValueError(f"messages[{i}].role: unsupported role {role!r} for an agentic turn")
        if role == "developer":
            role = "system"
        entry: dict[str, Any] = {"role": role}
        text = _text_of(m.get("content"))
        if text is not None:
            entry["content"] = text
        if role == "assistant":
            calls = normalize_tool_calls(m.get("tool_calls"))
            if calls:
                entry.setdefault("content", "")
                entry["tool_calls"] = calls
        if role == "tool":
            tcid = m.get("tool_call_id")
            if isinstance(tcid, str) and tcid:
                entry["tool_call_id"] = tcid
            name = m.get("name")
            if isinstance(name, str) and name:
                entry["name"] = name
        if "content" not in entry and "tool_calls" not in entry:
            continue
        out.append(entry)
    return out


def _is_agentic_turn(messages: list[Any], tools: Any) -> bool:
    """Tools offered, or tool history present — either makes it a relay turn."""
    if isinstance(tools, list) and tools:
        return True
    return any(
        isinstance(m, dict) and (m.get("role") == "tool" or m.get("tool_calls")) for m in messages
    )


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

    private, private_err = parse_private(body, request)
    if private_err:
        return JSONResponse(
            oai_error(400, f"Invalid request body: {private_err}", "invalid_request_error", param="outfall"),
            status_code=400,
        )

    messages_raw = body.get("messages")
    if not isinstance(messages_raw, list) or len(messages_raw) == 0:
        return JSONResponse(oai_error(400, "messages must be a non-empty array"), status_code=400)
    if not gw.authorized(request):
        return JSONResponse(oai_error(401, "Invalid API key provided", "authentication_error"), status_code=401)

    tools_raw = body.get("tools")
    if tools_raw is not None:
        problem = validate_tools(tools_raw)
        if problem:
            return JSONResponse(
                oai_error(400, f"Invalid request body: {problem}", "invalid_request_error", param="tools"),
                status_code=400,
            )
    tool_choice = body.get("tool_choice")
    if tool_choice is not None and not isinstance(tool_choice, (str, dict)):
        return JSONResponse(
            oai_error(
                400,
                "Invalid request body: tool_choice must be a string or object",
                "invalid_request_error",
                param="tool_choice",
            ),
            status_code=400,
        )
    # `store: false` is honoured by construction — outfall persists no
    # completion anywhere. `store: true` asks for something that does not exist
    # here, so it is refused rather than quietly ignored.
    if body.get("store") not in (None, False):
        return JSONResponse(
            oai_error(
                400,
                "Invalid request body: store is always false — outfall never persists a completion",
                "invalid_request_error",
                param="store",
            ),
            status_code=400,
        )
    stream_options = body.get("stream_options")
    if stream_options is not None:
        problem = validate_stream_options(stream_options)
        if problem:
            return JSONResponse(
                oai_error(400, f"Invalid request body: {problem}", "invalid_request_error", param="stream_options"),
                status_code=400,
            )
    tools = tools_raw if isinstance(tools_raw, list) and tools_raw else None

    agentic = _is_agentic_turn(messages_raw, tools_raw)
    if agentic:
        try:
            messages = relay_messages_from_openai(messages_raw)
        except ValueError as err:
            return JSONResponse(
                oai_error(400, f"Invalid request body: {err}", "invalid_request_error"), status_code=400
            )
    else:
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
    # OpenAI's `created` is Unix epoch seconds. The event loop's clock is
    # monotonic and starts near zero at process boot, so clients that store or
    # sort by it would see timestamps from 1970.
    created = int(time.time())
    before = tokens_before(gw.router)

    if not stream:
        result = await gw.router.chat_messages(
            messages,
            gw.opts_for(
                target,
                temperature=temperature,
                max_tokens=max_tokens,
                tools=tools,
                tool_choice=tool_choice,
                private=private,
            ),
        )
        err_msg = result_error(result)
        if err_msg:
            # A 400 from the router is a request problem the harness can act on
            # (too big for the worker's context, say). Retrying it unchanged
            # would fail identically, which is why it is not dressed as a 500.
            status = result.status or 500
            error_type = "invalid_request_error" if status == 400 else "server_error"
            return JSONResponse(oai_error(status, err_msg, error_type), status_code=status)
        message: dict[str, Any] = {"role": "assistant", "content": result.text}
        if result.tool_calls:
            message["tool_calls"] = result.tool_calls
        return JSONResponse(
            {
                "id": chat_id,
                "object": "chat.completion",
                "created": created,
                "model": actual_model(result, gw.router),
                "choices": [
                    {"index": 0, "message": message, "finish_reason": finish_reason(result)}
                ],
                "usage": tokens_delta(gw.router, before),
                # Which route this request took, straight from the router's own
                # events: worker/remote, the privacy outcome, and remote cost.
                "outfall": route_summary(result, gw.router),
            }
        )

    async def sse() -> Any:
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=SSE_QUEUE_MAX)
        emitted = ""
        first = True
        overflowed = False
        task: asyncio.Task[Any] | None = None

        def write(text: str) -> None:
            nonlocal emitted, first, overflowed
            if not text:
                return
            emitted += text
            delta = {"role": "assistant", "content": text} if first else {"content": text}
            first = False
            frame = f"data: {json_dumps({'id': chat_id, 'object': 'chat.completion.chunk', 'created': created, 'model': model, 'choices': [{'index': 0, 'delta': delta, 'finish_reason': None}]})}\n\n"  # noqa: E501
            if not enqueue_bounded(queue, frame):
                # A reader that cannot keep up must not grow this connection
                # without bound. Stop generating; the queued prefix is still
                # delivered, then an explicit error frame.
                overflowed = True
                if task is not None:
                    task.cancel()

        task = asyncio.create_task(
            gw.router.chat_messages(
                messages,
                gw.opts_for(
                    target,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    on_token=write,
                    tools=tools,
                    tool_choice=tool_choice,
                    private=private,
                ),
            )
        )

        # The producer is a detached task, so a reader that goes away used to
        # leave the worker generating for nobody — and the turn, when it finally
        # finished, was recorded as if it had been delivered. Watch the socket and
        # cancel instead. The watcher ends whenever the task does, so a normal
        # finish costs nothing and no cleanup path has to remember it.
        async def _watch_disconnect() -> None:
            while not task.done():
                if await request.is_disconnected():
                    task.cancel()
                    return
                await asyncio.sleep(0.25)

        _watcher = asyncio.create_task(_watch_disconnect())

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
        if overflowed:
            while not queue.empty():
                yield queue.get_nowait()
            slow = oai_error(
                503, "Stream consumer too slow; closing this response", "server_error"
            )
            yield f"data: {json_dumps(slow)}\n\n"
            yield "data: [DONE]\n\n"
            return
        result = task.result()
        err_msg = result_error(result)
        # A router error before any token is not assistant prose. Streaming its
        # text as content made a config error look like the model's answer to
        # every client that ignores the trailing error frame. If tokens already
        # went out we cannot retract them, but we still do not append the error
        # message as if the model had said it.
        rest = "" if err_msg else result.text[len(emitted) :]
        for c in split_chunks(rest):
            write(c)
            # The producer is finished here; drain as we go so a long answer
            # cannot fill the queue with no consumer.
            while not queue.empty():
                yield queue.get_nowait()
        finish = finish_reason(result)
        if result.tool_calls and not err_msg:
            delta: dict[str, Any] = {}
            if first:
                delta["role"] = "assistant"
                first = False
            delta["tool_calls"] = [{"index": i, **c} for i, c in enumerate(result.tool_calls)]
            enqueue_bounded(
                queue,
                f"data: {json_dumps({'id': chat_id, 'object': 'chat.completion.chunk', 'created': created, 'model': model, 'choices': [{'index': 0, 'delta': delta, 'finish_reason': None}]})}\n\n",  # noqa: E501
            )
        while not queue.empty():
            yield queue.get_nowait()
        if err_msg:
            status = result.status or 500
            kind = "invalid_request_error" if status == 400 else "server_error"
            yield f"data: {json_dumps(oai_error(status, err_msg, kind))}\n\n"
        else:
            yield f"data: {json_dumps({'id': chat_id, 'object': 'chat.completion.chunk', 'created': created, 'model': model, 'choices': [{'index': 0, 'delta': {}, 'finish_reason': finish}], 'usage': tokens_delta(gw.router, before), 'outfall': route_summary(result, gw.router)})}\n\n"  # noqa: E501
        yield "data: [DONE]\n\n"

    return StreamingResponse(sse(), media_type="text/event-stream", headers=SSE_HEADERS)


__all__ = [
    "IGNORED_FIELD_NOTES",
    "SUPPORTED_PARAMS",
    "flatten_openai_messages",
    "handle_openai_chat",
    "relay_messages_from_openai",
    "unsupported_params",
    "validate_stream_options",
    "validate_tools",
]
