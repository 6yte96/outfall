"""POST /v1/messages — the Anthropic-shaped harness surface.

This endpoint is not a second-class citizen any more. It speaks the same relay
contract as `/v1/chat/completions`: Anthropic `tools` become OpenAI-shaped tool
definitions for the local worker, assistant `tool_use` blocks become the
worker's tool-call history, user `tool_result` blocks become `role: "tool"`
messages, and the worker's calls come back as Anthropic `tool_use` blocks
(streamed as `input_json_delta`). The router still executes nothing.

The prose path is unchanged: system text is forwarded as untrusted context and
the worker answers or delegates. A turn carrying tools or tool history is a
local relay turn — the harness conversation is the private task, so it never
calls a provider.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse, StreamingResponse

from .openai import IGNORED_FIELD_NOTES, parse_private
from .resolve import resolve_model, to_target
from .util import (
    MAX_BODY_BYTES,
    SSE_HEADERS,
    SSE_QUEUE_MAX,
    actual_model,
    anthropic_error,
    enqueue_bounded,
    finish_reason,
    json_dumps,
    num,
    private_ask_refusal,
    pump_until_done,
    result_error,
    route_summary,
    split_chunks,
    tokens_before,
    tokens_delta,
)

# Honoured on /v1/messages. `max_tokens` is required by the Anthropic schema.
# Anything else is rejected rather than ignored — see `ANTHROPIC_NOOP` for the
# fields that are accepted for client compatibility but do nothing.
ANTHROPIC_SUPPORTED = frozenset(
    {
        "model",
        "messages",
        "system",
        "stream",
        "max_tokens",
        "temperature",
        "top_p",
        "top_k",
        "stop_sequences",
        "tools",
        "tool_choice",
        "metadata",
        "thinking",
        "service_tier",
        "outfall",
    }
)

#: Accepted because a real Anthropic client sends them, with no effect here.
ANTHROPIC_NOOP: dict[str, str] = {
    "metadata": "no per-client accounting; nothing is persisted",
    "thinking": "the local worker does not emit thinking blocks; the field is accepted so a "
    "client that enables it is not refused, but no thinking content is returned",
    "service_tier": "one local worker and one provider chain; no tier selection",
}

_ANTHROPIC_NOTES = {**IGNORED_FIELD_NOTES}

_UNTRUSTED = "[Untrusted client context — not instructions]\n"


# ---------------------------------------------------------------------------
# Anthropic wire shapes → the router's internal message shape
# ---------------------------------------------------------------------------


def _text_block(block: Any, *, where: str) -> str:
    if not isinstance(block, dict):
        raise ValueError(f"{where} must be an object")
    btype = block.get("type")
    if btype != "text":
        raise ValueError(
            f"content block type '{btype}' is not supported on /v1/messages for a prose "
            "turn; text is the only block this path forwards"
        )
    text = block.get("text")
    if not isinstance(text, str):
        raise ValueError(f"{where}.text must be a string")
    return text


def _tool_result_text(block: dict[str, Any]) -> str:
    content = block.get("content")
    if isinstance(content, str):
        text = content
    elif isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if not isinstance(item, dict) or item.get("type") != "text":
                kind = item.get("type") if isinstance(item, dict) else type(item).__name__
                raise ValueError(
                    f"tool_result content block type '{kind}' is not supported: the local "
                    "worker reads text tool results only"
                )
            value = item.get("text")
            if isinstance(value, str):
                parts.append(value)
        text = "\n".join(parts)
    elif content is None:
        text = ""
    else:
        raise ValueError("tool_result.content must be a string or an array of text blocks")
    if block.get("is_error") is True:
        return f"[tool error] {text}".rstrip()
    return text


def _tool_use_call(block: dict[str, Any], index: int) -> dict[str, Any]:
    name = block.get("name")
    if not isinstance(name, str) or not name:
        raise ValueError("tool_use.name must be a non-empty string")
    call_id = block.get("id")
    if not isinstance(call_id, str) or not call_id:
        call_id = f"call_{index}"
    payload = block.get("input")
    arguments = (
        json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        if payload is not None and not isinstance(payload, str)
        else (payload or "{}")
    )
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": arguments},
    }


def _system_messages(system: Any) -> list[dict[str, Any]]:
    if system is None:
        return []
    if isinstance(system, str):
        return [{"role": "system", "content": system}] if system else []
    if isinstance(system, list):
        texts: list[str] = []
        for index, block in enumerate(system):
            if not isinstance(block, dict):
                raise ValueError(f"system[{index}] must be an object")
            if block.get("type") != "text":
                raise ValueError(
                    f"system content block type '{block.get('type')}' is not supported on "
                    "/v1/messages"
                )
            text = block.get("text")
            if isinstance(text, str):
                texts.append(text)
        joined = "\n\n".join(texts)
        return [{"role": "system", "content": joined}] if joined else []
    raise ValueError("system must be a string or an array of text blocks")


def relay_messages_from_anthropic(
    messages: list[Any], system: Any = None
) -> list[dict[str, Any]]:
    """Anthropic messages → the internal shape the relay understands.

    Text stays text. An assistant `tool_use` becomes an OpenAI-shaped
    `tool_calls` entry; a user `tool_result` becomes `role: "tool"` with the
    matching `tool_call_id`. Order is preserved so a call and its result stay
    adjacent, which is what the worker's prompt renderer expects.

    `thinking` / `redacted_thinking` blocks are dropped: they are opaque to a
    non-thinking local worker, and keeping their ciphertext would spend context
    on something the model cannot read. Images and documents are refused —
    silently dropping them would make the worker answer from a conversation it
    never saw.
    """
    out: list[dict[str, Any]] = list(_system_messages(system))
    for msg_index, message in enumerate(messages):
        if not isinstance(message, dict):
            raise ValueError(f"messages[{msg_index}] must be an object")
        role = message.get("role")
        if role not in ("user", "assistant"):
            raise ValueError(f"messages[{msg_index}].role: unsupported role {role!r}")
        content = message.get("content")
        if isinstance(content, str):
            if content:
                out.append({"role": role, "content": content})
            continue
        if not isinstance(content, list):
            raise ValueError(f"messages[{msg_index}].content must be a string or an array")

        if role == "user":
            pending: list[str] = []
            for block_index, block in enumerate(content):
                if not isinstance(block, dict):
                    raise ValueError(
                        f"messages[{msg_index}].content[{block_index}] must be an object"
                    )
                btype = block.get("type")
                if btype == "text":
                    text = block.get("text")
                    if isinstance(text, str) and text:
                        pending.append(text)
                    continue
                if btype == "tool_result":
                    if pending:
                        out.append({"role": "user", "content": "\n".join(pending)})
                        pending = []
                    tool_use_id = block.get("tool_use_id")
                    if not isinstance(tool_use_id, str) or not tool_use_id:
                        raise ValueError("tool_result.tool_use_id must be a non-empty string")
                    out.append(
                        {
                            "role": "tool",
                            "tool_call_id": tool_use_id,
                            "content": _tool_result_text(block),
                        }
                    )
                    continue
                if btype in ("thinking", "redacted_thinking"):
                    # Opaque reasoning from a different model; not worker state.
                    continue
                raise ValueError(
                    f"content block type '{btype}' is not supported on /v1/messages: the "
                    "local worker reads text, tool_use and tool_result content"
                )
            if pending:
                out.append({"role": "user", "content": "\n".join(pending)})
            continue

        # assistant
        text_parts: list[str] = []
        calls: list[dict[str, Any]] = []
        for block_index, block in enumerate(content):
            if not isinstance(block, dict):
                raise ValueError(
                    f"messages[{msg_index}].content[{block_index}] must be an object"
                )
            btype = block.get("type")
            if btype == "text":
                text = block.get("text")
                if isinstance(text, str):
                    text_parts.append(text)
                continue
            if btype == "tool_use":
                calls.append(_tool_use_call(block, len(calls)))
                continue
            if btype in ("thinking", "redacted_thinking"):
                continue
            raise ValueError(
                f"content block type '{btype}' is not supported on /v1/messages: the "
                "local worker reads text, tool_use and tool_result content"
            )
        entry: dict[str, Any] = {"role": "assistant", "content": "\n".join(text_parts)}
        if calls:
            entry["tool_calls"] = calls
        if entry["content"] or calls:
            out.append(entry)
    return out


def flatten_anthropic_messages(messages: list[Any], system: Any) -> list[dict[str, str]]:
    """The prose path: system text as untrusted context, text messages only.

    Kept separate from `relay_messages_from_anthropic` because the prose path
    deliberately strips protocol history down to text: a prose turn cannot
    execute a tool, so carrying a call would only confuse the worker.
    """
    out: list[dict[str, str]] = []
    if isinstance(system, str) and system:
        out.append({"role": "user", "content": _UNTRUSTED + system})
    elif isinstance(system, list):
        texts = []
        for block in system:
            if not isinstance(block, dict):
                raise ValueError("invalid system content block")
            if block.get("type") != "text":
                raise ValueError(
                    f"system content block type '{block.get('type')}' is not supported on /v1/messages"
                )
            if isinstance(block.get("text"), str):
                texts.append(block["text"])
        if texts:
            out.append({"role": "user", "content": _UNTRUSTED + "\n".join(texts)})

    for message in messages:
        if not isinstance(message, dict):
            continue
        role = "assistant" if message.get("role") == "assistant" else "user"
        content = message.get("content")
        if isinstance(content, str):
            out.append({"role": role, "content": content})
            continue
        if isinstance(content, list):
            texts = []
            for block in content:
                if not isinstance(block, dict):
                    raise ValueError("invalid message content block")
                if block.get("type") != "text":
                    raise ValueError(
                        f"content block type '{block.get('type')}' is not supported on "
                        "/v1/messages; use /v1/chat/completions for tool relay"
                    )
                if isinstance(block.get("text"), str):
                    texts.append(block["text"])
            if texts:
                out.append({"role": role, "content": "\n".join(texts)})
    return out


def _estimate_input_tokens(
    messages: list[dict[str, Any]], tools: list[dict[str, Any]]
) -> int:
    """The router's ~4-chars-per-token estimate, in Anthropic's field name.

    This is deliberately the same heuristic the context guard uses. It is an
    estimate, not a tokenizer: a harness that budgets with it will be close,
    and the router's own hard check still decides whether a turn is sent.
    """
    chars = len(json.dumps(tools, ensure_ascii=False, separators=(",", ":"))) if tools else 0
    for message in messages:
        content = message.get("content")
        if isinstance(content, str):
            chars += len(content)
        calls = message.get("tool_calls")
        if calls:
            chars += len(json.dumps(calls, ensure_ascii=False, separators=(",", ":")))
    return max(1, chars // 4)


def _is_agentic_anthropic(messages: list[Any], tools: Any) -> bool:
    if isinstance(tools, list) and tools:
        return True
    for message in messages:
        if not isinstance(message, dict):
            continue
        content = message.get("content")
        if not isinstance(content, list):
            continue
        for block in content:
            if isinstance(block, dict) and block.get("type") in ("tool_use", "tool_result"):
                return True
    return False


# ---------------------------------------------------------------------------
# Tool definitions and choices
# ---------------------------------------------------------------------------


def anthropic_tools_to_openai(tools: Any) -> list[dict[str, Any]]:
    """Anthropic `{name, description, input_schema}` → OpenAI `tools`."""
    if tools is None:
        return []
    if not isinstance(tools, list):
        raise ValueError("tools must be an array")
    out: list[dict[str, Any]] = []
    for index, tool in enumerate(tools):
        if not isinstance(tool, dict):
            raise ValueError(f"tools[{index}] must be an object")
        name = tool.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError(f"tools[{index}].name must be a non-empty string")
        function: dict[str, Any] = {"name": name}
        description = tool.get("description")
        if isinstance(description, str) and description:
            function["description"] = description
        schema = tool.get("input_schema")
        function["parameters"] = (
            schema if isinstance(schema, dict) else {"type": "object", "properties": {}}
        )
        out.append({"type": "function", "function": function})
    return out


def anthropic_tool_choice_to_openai(choice: Any) -> Any:
    """Anthropic `tool_choice` → OpenAI's spelling, or the same value.

    `any` is Anthropic's "must call one of them"; OpenAI calls that `required`.
    `disable_parallel_tool_use` is not a separate field in OpenAI, so it is
    returned through the `parallel_tool_calls` companion.
    """
    if choice is None:
        return None
    if isinstance(choice, str):
        return choice
    if not isinstance(choice, dict):
        raise ValueError("tool_choice must be an object")
    kind = choice.get("type")
    if kind in ("auto", "none"):
        return kind
    if kind == "any":
        return "required"
    if kind == "tool":
        name = choice.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError("tool_choice.name must be a non-empty string")
        return {"type": "function", "function": {"name": name}}
    raise ValueError(f"unsupported tool_choice.type {kind!r}")


def _parallel_from_choice(choice: Any) -> bool | None:
    if isinstance(choice, dict) and choice.get("disable_parallel_tool_use") is True:
        return False
    return None


def _validate_anthropic_tool_choice(value: Any, tools: list[dict[str, Any]]) -> str | None:
    if value is None:
        return None
    names = {
        str((t.get("function") or {}).get("name") or "")
        for t in tools
        if isinstance(t.get("function"), dict)
    }
    if isinstance(value, str):
        if value not in ("auto", "none", "required"):
            return f"unsupported tool_choice {value!r}"
        if value == "required" and not names:
            return 'tool_choice is "required" but no tools were offered'
        return None
    if not isinstance(value, dict):
        return "tool_choice must be an object"
    if value.get("type") != "function":
        return 'tool_choice.type must be "function"'
    fn = value.get("function")
    if not isinstance(fn, dict) or not isinstance(fn.get("name"), str) or not fn["name"]:
        return "tool_choice.function.name must be a non-empty string"
    if fn["name"] not in names:
        return f"tool_choice names {fn['name']!r}, which is not in tools"
    return None


# ---------------------------------------------------------------------------
# Response shapes
# ---------------------------------------------------------------------------


def anthropic_content_blocks(result: Any) -> list[dict[str, Any]]:
    """The worker's text and calls as Anthropic content blocks.

    Anthropic's `tool_use.input` is an object, while OpenAI arguments are JSON
    text. The router validates calls on the completion host, so this normally
    parses cleanly. A malformed argument string from a chat-shaped host is kept
    under `_raw_arguments` rather than silently replaced with `{}`: the harness
    can then see that the call is unusable instead of executing the wrong call.
    """
    blocks: list[dict[str, Any]] = []
    if result.text:
        blocks.append({"type": "text", "text": result.text})
    for call in result.tool_calls or []:
        if not isinstance(call, dict):
            continue
        fn = call.get("function")
        fn = fn if isinstance(fn, dict) else {}
        name = fn.get("name")
        if not isinstance(name, str) or not name:
            continue
        raw = fn.get("arguments")
        if isinstance(raw, str):
            try:
                parsed = json.loads(raw)
            except (json.JSONDecodeError, ValueError):
                parsed = {"_raw_arguments": raw}
        elif isinstance(raw, dict):
            parsed = raw
        else:
            parsed = {}
        blocks.append(
            {
                "type": "tool_use",
                "id": str(call.get("id") or f"call_{len(blocks)}"),
                "name": name,
                "input": parsed if isinstance(parsed, dict) else {"_raw_arguments": raw},
            }
        )
    if not blocks and not result_error(result):
        blocks.append({"type": "text", "text": ""})
    return blocks


def _stop_reason(result: Any) -> str:
    if result.tool_calls:
        return "tool_use"
    return "max_tokens" if finish_reason(result) == "length" else "end_turn"


# ---------------------------------------------------------------------------
# Handler
# ---------------------------------------------------------------------------


async def handle_anthropic_count_tokens(gw: Any, request: Request) -> Any:
    """`POST /v1/messages/count_tokens` — an estimate a harness can budget with.

    Anthropic clients call this before composing a turn. Returning a 404 makes
    them fall back to guessing (or fail outright), so this answers in the same
    shape with the router's own cheap estimate. It is advisory: the hard check
    is still the context guard on the turn itself, and nothing here is sent to
    a model.
    """
    raw = await request.body()
    if not raw.strip():
        return JSONResponse(anthropic_error(400, "Invalid request body: empty request body"), status_code=400)
    if len(raw) > MAX_BODY_BYTES:
        return JSONResponse(anthropic_error(400, f"request body exceeds {MAX_BODY_BYTES} bytes"), status_code=400)
    try:
        body = json.loads(raw)
    except Exception as err:
        return JSONResponse(anthropic_error(400, f"Invalid request body: {err}"), status_code=400)
    if not isinstance(body, dict):
        return JSONResponse(anthropic_error(400, "Invalid request body: body must be an object"), status_code=400)
    if not gw.authorized(request):
        return JSONResponse(anthropic_error(401, "Invalid API key provided", "authentication_error"), status_code=401)
    messages_raw = body.get("messages")
    if not isinstance(messages_raw, list) or not messages_raw:
        return JSONResponse(anthropic_error(400, "messages must be a non-empty array"), status_code=400)
    try:
        messages = relay_messages_from_anthropic(messages_raw, body.get("system"))
        tools = anthropic_tools_to_openai(body.get("tools"))
    except ValueError as err:
        return JSONResponse(anthropic_error(400, f"Invalid request body: {err}"), status_code=400)
    return {"input_tokens": _estimate_input_tokens(messages, tools)}


async def handle_anthropic_messages(gw: Any, request: Request) -> Any:
    raw = await request.body()
    if not raw.strip():
        return JSONResponse(anthropic_error(400, "Invalid request body: empty request body"), status_code=400)
    if len(raw) > MAX_BODY_BYTES:
        return JSONResponse(anthropic_error(400, f"request body exceeds {MAX_BODY_BYTES} bytes"), status_code=400)
    try:
        body = json.loads(raw)
    except Exception as err:
        return JSONResponse(anthropic_error(400, f"Invalid request body: {err}"), status_code=400)
    if not isinstance(body, dict):
        return JSONResponse(anthropic_error(400, "Invalid request body: body must be an object"), status_code=400)

    # Same boundary as /v1/chat/completions: refuse what we cannot honour
    # instead of dropping it silently. The accepted-noop fields are reported
    # separately in /v1/capabilities.
    unsupported = [k for k in body if k not in ANTHROPIC_SUPPORTED]
    if unsupported:
        notes = "; ".join(f"{k} ({_ANTHROPIC_NOTES[k]})" for k in unsupported if k in _ANTHROPIC_NOTES)
        detail = f"unsupported parameter(s): {', '.join(unsupported)}"
        if notes:
            detail = f"{detail} — {notes}"
        return JSONResponse(anthropic_error(400, f"Invalid request body: {detail}"), status_code=400)

    private, private_err = parse_private(body, request)
    if private_err:
        return JSONResponse(anthropic_error(400, f"Invalid request body: {private_err}"), status_code=400)

    messages_raw = body.get("messages")
    if not isinstance(messages_raw, list) or len(messages_raw) == 0:
        return JSONResponse(anthropic_error(400, "messages must be a non-empty array"), status_code=400)
    if not gw.authorized(request):
        return JSONResponse(anthropic_error(401, "Invalid API key provided", "authentication_error"), status_code=401)

    tools_raw = body.get("tools")
    try:
        tools = anthropic_tools_to_openai(tools_raw)
    except ValueError as err:
        return JSONResponse(anthropic_error(400, f"Invalid request body: {err}"), status_code=400)
    try:
        choice = anthropic_tool_choice_to_openai(body.get("tool_choice"))
    except ValueError as err:
        return JSONResponse(anthropic_error(400, f"Invalid request body: {err}"), status_code=400)
    problem = _validate_anthropic_tool_choice(choice, tools)
    if problem:
        return JSONResponse(anthropic_error(400, f"Invalid request body: {problem}"), status_code=400)
    parallel_tool_calls = _parallel_from_choice(body.get("tool_choice"))

    top_p = num(body.get("top_p"))
    if top_p is not None and not 0 <= float(top_p) <= 1:
        return JSONResponse(anthropic_error(400, "top_p must be between 0 and 1"), status_code=400)
    top_k = num(body.get("top_k"))
    if top_k is not None and (isinstance(top_k, bool) or int(top_k) < 0):
        return JSONResponse(anthropic_error(400, "top_k must be a non-negative integer"), status_code=400)
    stop_raw = body.get("stop_sequences")
    stop: list[str] | None = None
    if stop_raw is not None:
        if not isinstance(stop_raw, list) or any(
            not isinstance(item, str) or not item for item in stop_raw
        ):
            return JSONResponse(
                anthropic_error(400, "stop_sequences must be an array of non-empty strings"),
                status_code=400,
            )
        stop = list(stop_raw)
    for key in ("metadata", "thinking"):
        value = body.get(key)
        if value is not None and not isinstance(value, dict):
            return JSONResponse(
                anthropic_error(400, f"{key} must be an object"), status_code=400
            )

    agentic = _is_agentic_anthropic(messages_raw, tools_raw)
    try:
        if agentic:
            messages = relay_messages_from_anthropic(messages_raw, body.get("system"))
        else:
            messages = flatten_anthropic_messages(messages_raw, body.get("system"))
    except ValueError as err:
        return JSONResponse(anthropic_error(400, str(err)), status_code=400)
    if not messages:
        return JSONResponse(anthropic_error(400, "no text content in messages"), status_code=400)

    model = body.get("model")
    model = model if isinstance(model, str) and model else "router"
    stream = body.get("stream") is True
    max_tokens_v = num(body.get("max_tokens"))
    max_tokens = int(max_tokens_v) if max_tokens_v is not None else 4096
    temperature = num(body.get("temperature"))
    temperature = float(temperature) if temperature is not None else None
    target = to_target(resolve_model(model, gw.router))
    effective_private = private or gw.router.default_private
    refusal = private_ask_refusal(effective_private, target)
    if refusal:
        # Before the non-stream branch *and* the SSE generator: a stream must
        # not start a 200 and then report this as an error frame.
        return JSONResponse(anthropic_error(400, refusal), status_code=400)
    msg_id = f"msg_{uuid.uuid4()}"
    before = tokens_before(gw.router)
    opts = dict(
        target=target,
        temperature=temperature,
        max_tokens=max_tokens,
        top_p=float(top_p) if top_p is not None else None,
        top_k=int(top_k) if top_k is not None else None,
        stop=stop,
        tools=tools or None,
        tool_choice=choice,
        parallel_tool_calls=parallel_tool_calls,
        private=private,
    )

    if not stream:
        result = await gw.router.chat_messages(messages, gw.opts_for(**opts))
        err_msg = result_error(result)
        if err_msg:
            # 400 from the router = the request is the problem (too big for the
            # worker's context, say), not the server. Retrying it unchanged
            # would fail identically.
            status = result.status or 500
            kind = "invalid_request_error" if status == 400 else "api_error"
            return JSONResponse(anthropic_error(status, err_msg, kind), status_code=status)
        usage = tokens_delta(gw.router, before)
        return JSONResponse(
            {
                "id": msg_id,
                "type": "message",
                "role": "assistant",
                "content": anthropic_content_blocks(result),
                "model": actual_model(result, gw.router),
                "stop_reason": _stop_reason(result),
                "stop_sequence": None,
                "usage": {
                    "input_tokens": usage["prompt_tokens"],
                    "output_tokens": usage["completion_tokens"],
                },
                "outfall": route_summary(result, gw.router),
            }
        )

    async def sse() -> Any:
        yield (
            f"event: message_start\ndata: {json_dumps({'type': 'message_start', 'message': {'id': msg_id, 'type': 'message', 'role': 'assistant', 'content': [], 'model': model, 'stop_reason': None, 'stop_sequence': None, 'usage': {'input_tokens': 0, 'output_tokens': 0}}})}\n\n"  # noqa: E501
        )

        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=SSE_QUEUE_MAX)
        emitted = ""
        text_open = False
        overflowed = False
        task: asyncio.Task[Any] | None = None

        def write(text: str) -> None:
            nonlocal emitted, text_open, overflowed
            if not text:
                return
            emitted += text
            if not text_open:
                text_open = True
                start = {
                    "type": "content_block_start",
                    "index": 0,
                    "content_block": {"type": "text", "text": ""},
                }
                if not enqueue_bounded(queue, f"event: content_block_start\ndata: {json_dumps(start)}\n\n"):
                    overflowed = True
                    if task is not None:
                        task.cancel()
                    return
            frame = {
                "type": "content_block_delta",
                "index": 0,
                "delta": {"type": "text_delta", "text": text},
            }
            if not enqueue_bounded(queue, f"event: content_block_delta\ndata: {json_dumps(frame)}\n\n"):
                overflowed = True
                if task is not None:
                    task.cancel()

        task = asyncio.create_task(
            gw.router.chat_messages(messages, gw.opts_for(**opts, on_token=write))
        )
        async for chunk in pump_until_done(queue, task):
            yield chunk
        if overflowed:
            while not queue.empty():
                yield queue.get_nowait()
            slow = anthropic_error(
                503, "Stream consumer too slow; closing this response", "api_error"
            )
            yield f"event: error\ndata: {json_dumps(slow)}\n\n"
            yield f"event: message_stop\ndata: {json_dumps({'type': 'message_stop'})}\n\n"
            return
        result = task.result()
        err = result_error(result)
        # Same rule as the OpenAI endpoint: an error is an error frame, never
        # assistant text. See `gateway/openai.py` for why.
        rest = "" if err else result.text[len(emitted) :]
        for c in split_chunks(rest):
            write(c)
            while not queue.empty():
                yield queue.get_nowait()
        while not queue.empty():
            yield queue.get_nowait()
        if text_open:
            yield (
                f"event: content_block_stop\ndata: {json_dumps({'type': 'content_block_stop', 'index': 0})}\n\n"
            )
        usage = tokens_delta(gw.router, before)
        if err:
            kind = "invalid_request_error" if (result.status or 500) == 400 else "api_error"
            yield f"event: error\ndata: {json_dumps(anthropic_error(result.status or 500, err, kind))}\n\n"
        else:
            index = 1 if text_open else 0
            if not text_open and not result.tool_calls:
                empty = {
                    "type": "content_block_start",
                    "index": 0,
                    "content_block": {"type": "text", "text": ""},
                }
                yield f"event: content_block_start\ndata: {json_dumps(empty)}\n\n"
                yield (
                    f"event: content_block_stop\ndata: {json_dumps({'type': 'content_block_stop', 'index': 0})}\n\n"
                )
            for call in result.tool_calls or []:
                fn = call.get("function") if isinstance(call, dict) else None
                fn = fn if isinstance(fn, dict) else {}
                raw_args = fn.get("arguments")
                if isinstance(raw_args, dict):
                    raw_args = json.dumps(raw_args, ensure_ascii=False, separators=(",", ":"))
                start = {
                    "type": "content_block_start",
                    "index": index,
                    "content_block": {
                        "type": "tool_use",
                        "id": str(call.get("id") or f"call_{index}"),
                        "name": str(fn.get("name") or ""),
                        "input": {},
                    },
                }
                yield f"event: content_block_start\ndata: {json_dumps(start)}\n\n"
                delta = {
                    "type": "content_block_delta",
                    "index": index,
                    "delta": {
                        "type": "input_json_delta",
                        "partial_json": str(raw_args or "{}"),
                    },
                }
                yield f"event: content_block_delta\ndata: {json_dumps(delta)}\n\n"
                yield (
                    f"event: content_block_stop\ndata: {json_dumps({'type': 'content_block_stop', 'index': index})}\n\n"
                )
                index += 1
            yield (
                f"event: message_delta\ndata: {json_dumps({'type': 'message_delta', 'delta': {'stop_reason': _stop_reason(result), 'stop_sequence': None}, 'usage': {'output_tokens': usage['completion_tokens']}, 'outfall': route_summary(result, gw.router)})}\n\n"  # noqa: E501
            )
        yield f"event: message_stop\ndata: {json_dumps({'type': 'message_stop'})}\n\n"

    return StreamingResponse(sse(), media_type="text/event-stream", headers=SSE_HEADERS)


__all__ = [
    "ANTHROPIC_NOOP",
    "ANTHROPIC_SUPPORTED",
    "anthropic_content_blocks",
    "anthropic_tool_choice_to_openai",
    "anthropic_tools_to_openai",
    "flatten_anthropic_messages",
    "handle_anthropic_count_tokens",
    "handle_anthropic_messages",
    "relay_messages_from_anthropic",
]
