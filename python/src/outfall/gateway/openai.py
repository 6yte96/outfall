"""Port of `src/server/openai.ts` — POST /v1/chat/completions.

This is also the integration surface for an external agent harness. It honours
`model`, `messages`, `stream`, `max_tokens`, `temperature`, `tools` and
`tool_choice`; anything else is **rejected with a 400 rather than silently
ignored**, so a harness learns the capability boundary instead of quietly
getting different behaviour than it asked for (the failure mode that cost us
the `num_ctx` bug).

A request that carries tool definitions — or tool history — is an **agentic
relay turn**: the calling harness owns the loop, so the router passes its
conversation and tool schemas through and relays the model's tool calls back.
The harness's system prompt is replaced with Outfall's worker prompt (the worker
keeps its identity); `tool` / `assistant.tool_calls` history is preserved. The
router executes nothing.
"""

from __future__ import annotations

import asyncio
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
    private_ask_refusal,
    pump_until_done,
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
        "top_p",
        "stop",
        "seed",
        "max_completion_tokens",
        "tools",
        "tool_choice",
        "parallel_tool_calls",
        "store",
        "stream_options",
        "response_format",
        "outfall",
        # Accepted for client compatibility; neither changes routing, and
        # neither is persisted. Listed in `NOOP_PARAMS` so the capability
        # document can say that out loud.
        "user",
        "service_tier",
    }
)

#: Fields accepted because rejecting them would break a harness for no safety
#: gain, but with no effect here. The capability document reports them
#: separately from the honoured fields so "accepted" cannot read as "applied".
NOOP_PARAMS: dict[str, str] = {
    "user": "no per-client accounting; the router keeps no identity",
    "service_tier": "one local worker and one provider chain; no tier selection",
}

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
    "n": "only one completion is ever produced",
    "presence_penalty": "not applied",
    "frequency_penalty": "not applied",
    "logprobs": "not available from the local worker",
    "top_logprobs": "not available from the local worker",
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


def validate_content_parts(messages: Any) -> str | None:
    """Refuse content the local worker cannot read instead of dropping it.

    Chat Completions permits image/audio/file parts. The worker is text-only, so
    silently keeping only the text would let it answer a question about an image
    it never saw. Anthropic and Responses already refuse these; this makes the
    Chat surface honest too.
    """
    if not isinstance(messages, list):
        return "messages must be an array"
    for index, message in enumerate(messages):
        if not isinstance(message, dict):
            continue
        content = message.get("content")
        if not isinstance(content, list):
            continue
        for part_index, part in enumerate(content):
            if not isinstance(part, dict):
                continue
            kind = part.get("type")
            if kind not in (None, "text", "input_text", "output_text"):
                return (
                    f"messages[{index}].content[{part_index}] type {kind!r} is not "
                    "supported: the local worker reads text content only"
                )
    return None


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


def _offered_names(tools: Any) -> set[str]:
    names: set[str] = set()
    if isinstance(tools, list):
        for item in tools:
            if not isinstance(item, dict):
                continue
            fn = item.get("function")
            fn = fn if isinstance(fn, dict) else item
            name = fn.get("name")
            if isinstance(name, str) and name:
                names.add(name)
    return names


def validate_tool_choice(value: Any, tools: Any) -> str | None:
    """A choice the router can actually enforce, or the reason it cannot.

    `required` with no tools is a contradiction, not a request; a named tool
    the caller did not offer is a typo that would otherwise become a silent
    "answer in prose" turn. Both are refused with the field named.
    """
    if value is None:
        return None
    if isinstance(value, str):
        if value not in ("auto", "none", "required"):
            return f'tool_choice must be "auto", "none" or "required", got {value!r}'
        if value == "required" and not _offered_names(tools):
            return 'tool_choice is "required" but no tools were offered'
        return None
    if not isinstance(value, dict):
        return "tool_choice must be a string or object"
    if value.get("type") != "function":
        return 'tool_choice.type must be "function"'
    fn = value.get("function")
    if not isinstance(fn, dict) or not isinstance(fn.get("name"), str) or not fn["name"]:
        return "tool_choice.function.name must be a non-empty string"
    if fn["name"] not in _offered_names(tools):
        return f"tool_choice names {fn['name']!r}, which is not in tools"
    return None


def validate_stop(value: Any) -> str | None:
    """OpenAI's `stop`: one string or up to four of them."""
    if value is None:
        return None
    values = [value] if isinstance(value, str) else value
    if not isinstance(values, list):
        return "stop must be a string or an array of strings"
    if len(values) > 4:
        return "stop accepts at most 4 sequences"
    if any(not isinstance(item, str) or not item for item in values):
        return "stop must contain non-empty strings"
    return None


def validate_top_p(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return "top_p must be a number between 0 and 1"
    if not 0 <= float(value) <= 1:
        return "top_p must be a number between 0 and 1"
    return None


def validate_seed(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int):
        return "seed must be an integer"
    return None


def validate_response_format(value: Any) -> str | None:
    """`{"type": "text"}` is a no-op, not a promise the worker cannot keep.

    A harness that sends the OpenAI default explicitly should not be refused.
    `json_object` / `json_schema` ask for constrained structured output the
    worker does not guarantee, so they stay a 400 with the field named.
    """
    if value is None:
        return None
    if isinstance(value, dict) and value.get("type") == "text":
        return None
    return (
        'response_format only supports {"type": "text"}; the worker answers in prose '
        "and does not guarantee a structured schema"
    )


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
    problem = validate_content_parts(messages_raw)
    if problem:
        return JSONResponse(
            oai_error(400, f"Invalid request body: {problem}", "invalid_request_error", param="messages"),
            status_code=400,
        )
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
    problem = validate_tool_choice(tool_choice, tools_raw)
    if problem:
        return JSONResponse(
            oai_error(
                400,
                f"Invalid request body: {problem}",
                "invalid_request_error",
                param="tool_choice",
            ),
            status_code=400,
        )
    parallel_tool_calls = body.get("parallel_tool_calls")
    if parallel_tool_calls is not None and not isinstance(parallel_tool_calls, bool):
        return JSONResponse(
            oai_error(
                400,
                "Invalid request body: parallel_tool_calls must be a boolean",
                "invalid_request_error",
                param="parallel_tool_calls",
            ),
            status_code=400,
        )
    stop_value = body.get("stop")
    problem = validate_stop(stop_value)
    if problem:
        return JSONResponse(
            oai_error(400, f"Invalid request body: {problem}", "invalid_request_error", param="stop"),
            status_code=400,
        )
    stop = ([stop_value] if isinstance(stop_value, str) else stop_value) if stop_value else None
    top_p = body.get("top_p")
    problem = validate_top_p(top_p)
    if problem:
        return JSONResponse(
            oai_error(400, f"Invalid request body: {problem}", "invalid_request_error", param="top_p"),
            status_code=400,
        )
    seed = body.get("seed")
    problem = validate_seed(seed)
    if problem:
        return JSONResponse(
            oai_error(400, f"Invalid request body: {problem}", "invalid_request_error", param="seed"),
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
    problem = validate_response_format(body.get("response_format"))
    if problem:
        return JSONResponse(
            oai_error(
                400,
                f"Invalid request body: {problem}",
                "invalid_request_error",
                param="response_format",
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
    effective_private = private or gw.router.default_private
    refusal = private_ask_refusal(effective_private, target)
    if refusal:
        # Before the non-stream branch *and* the SSE generator: a stream must
        # not start a 200 and then report this as an error frame.
        return JSONResponse(oai_error(400, refusal, "invalid_request_error"), status_code=400)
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
                top_p=top_p,
                stop=stop,
                seed=seed,
                tools=tools,
                tool_choice=tool_choice,
                parallel_tool_calls=parallel_tool_calls,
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
                    top_p=top_p,
                    stop=stop,
                    seed=seed,
                    on_token=write,
                    tools=tools,
                    tool_choice=tool_choice,
                    parallel_tool_calls=parallel_tool_calls,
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

        async for chunk in pump_until_done(queue, task):
            yield chunk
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
    "validate_content_parts",
    "validate_stream_options",
    "validate_tools",
]
