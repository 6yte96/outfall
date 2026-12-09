"""POST /v1/responses — the OpenAI Responses-shaped harness surface.

Codex CLI speaks only the Responses API (`wire_api = "responses"`), and the
OpenAI SDK increasingly defaults to it for custom base URLs. Without this
endpoint a harness that already works with an OpenAI-compatible gateway fails
before it sends a prompt.

The router is stateless, so this endpoint is the stateless Responses shape:
`store: false` is honoured by construction, `previous_response_id` is accepted
but ignored, and the full input must be sent on every turn. Function tools are
converted to the internal OpenAI Chat shape; built-in OpenAI tools (web search,
file search, code interpreter, computer use, hosted MCP) are refused rather than
silently dropped. The worker's calls come back as `function_call` items with a
`call_id` the harness sends to its own executor.
"""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse, StreamingResponse

from .openai import parse_private
from .resolve import resolve_model, to_target
from .util import (
    MAX_BODY_BYTES,
    SSE_HEADERS,
    SSE_QUEUE_MAX,
    actual_model,
    enqueue_bounded,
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

#: Fields this endpoint honours. The Responses API has a large surface; this is
#: the subset a coding harness actually sends. Unknown fields are refused with
#: the field named, not silently dropped.
RESPONSES_SUPPORTED = frozenset(
    {
        "model",
        "input",
        "instructions",
        "tools",
        "tool_choice",
        "parallel_tool_calls",
        "stream",
        "store",
        "background",
        "previous_response_id",
        "max_output_tokens",
        "temperature",
        "top_p",
        "reasoning",
        "text",
        "include",
        "metadata",
        "user",
        "service_tier",
        "prompt_cache_key",
        "safety_identifier",
        "truncation",
        "max_tool_calls",
        "outfall",
    }
)

#: Accepted for client compatibility with no effect. The value is what makes it
#: safe: the router is stateless, does not select a service tier, and does not
#: return reasoning items.
RESPONSES_NOOP: dict[str, str] = {
    "previous_response_id": "the router is stateless; send the full input on every turn",
    "reasoning": "the local worker does not emit reasoning items; the field is accepted",
    "include": "no encrypted reasoning or hosted-tool outputs exist to include",
    "metadata": "no per-client accounting; nothing is persisted",
    "user": "no per-client accounting; nothing is persisted",
    "service_tier": "one local worker and one provider chain; no tier selection",
    "prompt_cache_key": "the local runtime manages its own prompt cache",
    "safety_identifier": "no per-client identity is persisted",
    "truncation": "the router refuses an over-budget turn rather than truncating it",
    "max_tool_calls": "the harness owns the loop; the router relays one turn",
}

#: Legacy Chat Completions spellings some Responses clients still send.
RESPONSES_NOTES = {
    "max_tokens": "use max_output_tokens on /v1/responses",
    "max_completion_tokens": "use max_output_tokens on /v1/responses",
    "response_format": 'use text.format {"type":"text"} on /v1/responses',
    "stream_options": "Responses streaming uses typed SSE events, not stream_options",
    "function_call": "use tools/tool_choice and the typed function_call items",
}


def _text_of_content(content: Any) -> str:
    """Responses content parts → text. Images are refused, not dropped."""
    if isinstance(content, str):
        return content
    if content is None:
        return ""
    if not isinstance(content, list):
        raise ValueError("message content must be a string or an array of content parts")
    parts: list[str] = []
    for index, part in enumerate(content):
        if not isinstance(part, dict):
            raise ValueError(f"content[{index}] must be an object")
        kind = part.get("type")
        if kind in ("input_text", "output_text", "text"):
            text = part.get("text")
            if isinstance(text, str):
                parts.append(text)
            continue
        if kind in ("input_image", "image_url"):
            raise ValueError(
                "image content is not supported: the local worker reads text, tool_use "
                "and tool_result content only"
            )
        if kind in ("input_file", "file"):
            raise ValueError("file content is not supported on this endpoint")
        raise ValueError(f"content part type {kind!r} is not supported")
    return "\n".join(parts)


def _tool_output_text(output: Any) -> str:
    if isinstance(output, str):
        return output
    if output is None:
        return ""
    if isinstance(output, list):
        return _text_of_content(output)
    try:
        return json.dumps(output, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError):
        return str(output)


def responses_input_to_messages(input_value: Any, instructions: Any = None) -> list[dict[str, Any]]:
    """Responses `instructions` + `input` → the router's internal messages.

    Consecutive `function_call` items become one assistant message with
    `tool_calls`; `function_call_output` becomes a `role: "tool"` message. The
    pairing is what the worker protocol renders, and the call_id is the same
    one the harness will send back.
    """
    out: list[dict[str, Any]] = []
    if isinstance(instructions, str) and instructions.strip():
        out.append({"role": "system", "content": instructions})
    elif instructions is not None and not isinstance(instructions, str):
        raise ValueError("instructions must be a string")

    if isinstance(input_value, str):
        return [*out, {"role": "user", "content": input_value}]
    if not isinstance(input_value, list):
        raise ValueError("input must be a string or an array of items")

    pending_calls: list[dict[str, Any]] = []

    def flush_calls() -> None:
        nonlocal pending_calls
        if pending_calls:
            out.append({"role": "assistant", "content": "", "tool_calls": pending_calls})
            pending_calls = []

    for index, item in enumerate(input_value):
        if not isinstance(item, dict):
            raise ValueError(f"input[{index}] must be an object")
        kind = item.get("type")
        if kind in (None, "message"):
            flush_calls()
            role = item.get("role")
            if role not in ("user", "assistant", "system", "developer"):
                raise ValueError(f"input[{index}].role: unsupported role {role!r}")
            role = "system" if role == "developer" else role
            text = _text_of_content(item.get("content"))
            if text or role != "assistant":
                out.append({"role": role, "content": text})
            continue
        if kind in ("function_call", "custom_tool_call"):
            name = item.get("name")
            if not isinstance(name, str) or not name:
                raise ValueError(f"input[{index}].name must be a non-empty string")
            call_id = item.get("call_id")
            if not isinstance(call_id, str) or not call_id:
                call_id = f"call_{index}"
            if kind == "custom_tool_call":
                value = item.get("input")
                arguments = json.dumps(
                    {"input": value if isinstance(value, str) else ""},
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
            else:
                raw_arguments = item.get("arguments")
                if isinstance(raw_arguments, dict):
                    arguments = json.dumps(
                        raw_arguments, ensure_ascii=False, separators=(",", ":")
                    )
                elif isinstance(raw_arguments, str):
                    arguments = raw_arguments
                else:
                    arguments = "{}"
            pending_calls.append(
                {
                    "id": call_id,
                    "type": "function",
                    "function": {"name": name, "arguments": arguments},
                }
            )
            continue
        if kind in ("function_call_output", "custom_tool_call_output"):
            flush_calls()
            call_id = item.get("call_id")
            if not isinstance(call_id, str) or not call_id:
                raise ValueError(f"input[{index}].call_id must be a non-empty string")
            out.append(
                {
                    "role": "tool",
                    "tool_call_id": call_id,
                    "content": _tool_output_text(item.get("output")),
                }
            )
            continue
        if kind == "reasoning":
            # Opaque reasoning from another model; not worker state.
            continue
        if kind in _IGNORED_ITEM_TYPES:
            # Hosted-tool history the local worker cannot see or act on. The
            # tool definitions themselves are reported in outfall.ignoredTools.
            continue
        if kind == "item_reference":
            raise ValueError(
                "item_reference is not supported: this router is stateless, so send "
                "the full input on every turn"
            )
        raise ValueError(
            f"input item type {kind!r} is not supported: this router relays function "
            "tools only"
        )
    flush_calls()
    return out


_IGNORED_ITEM_TYPES = frozenset(
    {
        "web_search_call",
        "file_search_call",
        "computer_call",
        "computer_call_output",
        "code_interpreter_call",
        "image_generation_call",
        "mcp_call",
        "mcp_list_tools",
        "mcp_approval_request",
        "mcp_approval_response",
        "local_shell_call",
        "local_shell_call_output",
    }
)

_BUILTIN_RESPONSES_TOOLS = frozenset(
    {
        "web_search",
        "web_search_preview",
        "file_search",
        "code_interpreter",
        "computer_use",
        "computer_use_preview",
        "mcp",
        "image_generation",
    }
)


def responses_tools_to_openai(
    tools: Any,
) -> tuple[list[dict[str, Any]], set[str], list[str]]:
    """Responses tools → the OpenAI shape the worker reads.

    Function tools are relayed. Codex's `apply_patch` is a **custom** freeform
    tool: it is exposed to the worker as a function with one `input` string
    argument, and comes back as a `custom_tool_call` item. OpenAI-hosted tools
    (web search, file search, code interpreter, computer use, hosted MCP) cannot
    be executed by this router; they are skipped and reported in
    `outfall.ignoredTools` and `x-outfall-ignored-tools`, not silently dropped.
    """
    if tools is None:
        return [], set(), []
    if not isinstance(tools, list):
        raise ValueError("tools must be an array")
    out: list[dict[str, Any]] = []
    custom: set[str] = set()
    ignored: list[str] = []
    for index, tool in enumerate(tools):
        if not isinstance(tool, dict):
            raise ValueError(f"tools[{index}] must be an object")
        kind = tool.get("type")
        if kind in _BUILTIN_RESPONSES_TOOLS:
            ignored.append(str(kind))
            continue
        if kind not in ("function", "custom"):
            raise ValueError(
                f"tools[{index}].type {kind!r} is not supported: this router relays "
                "function and custom tools"
            )
        name = tool.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError(f"tools[{index}].name must be a non-empty string")
        function: dict[str, Any] = {"name": name}
        description = tool.get("description")
        if isinstance(description, str) and description:
            function["description"] = description
        if kind == "custom":
            custom.add(name)
            function["parameters"] = {
                "type": "object",
                "properties": {
                    "input": {
                        "type": "string",
                        "description": "The complete freeform input for this tool.",
                    }
                },
                "required": ["input"],
            }
        else:
            parameters = tool.get("parameters")
            function["parameters"] = (
                parameters
                if isinstance(parameters, dict)
                else {"type": "object", "properties": {}}
            )
        out.append({"type": "function", "function": function})
    return out, custom, ignored


def responses_tool_choice_to_openai(choice: Any) -> Any:
    if choice is None:
        return None
    if isinstance(choice, str):
        return choice
    if not isinstance(choice, dict):
        raise ValueError("tool_choice must be a string or object")
    kind = choice.get("type")
    if kind in ("auto", "none", "required"):
        return kind
    if kind in ("function", "custom"):
        name = choice.get("name")
        if not isinstance(name, str) or not name:
            raise ValueError("tool_choice.name must be a non-empty string")
        return {"type": "function", "function": {"name": name}}
    raise ValueError(f"unsupported tool_choice.type {kind!r}")


def _validate_tools_choice(choice: Any, tools: list[dict[str, Any]]) -> str | None:
    names = {
        str((tool.get("function") or {}).get("name") or "")
        for tool in tools
        if isinstance(tool.get("function"), dict)
    }
    if choice is None:
        return None
    if isinstance(choice, str):
        if choice not in ("auto", "none", "required"):
            return f"unsupported tool_choice {choice!r}"
        if choice == "required" and not names:
            return 'tool_choice is "required" but no tools were offered'
        return None
    if not isinstance(choice, dict):
        return "tool_choice must be a string or object"
    if choice.get("type") != "function":
        return 'tool_choice.type must be "function"'
    fn = choice.get("function")
    if not isinstance(fn, dict) or not isinstance(fn.get("name"), str) or not fn["name"]:
        return "tool_choice.function.name must be a non-empty string"
    if fn["name"] not in names:
        return f"tool_choice names {fn['name']!r}, which is not in tools"
    return None


def _response_usage(router: Any, before: dict[str, int]) -> dict[str, Any]:
    usage = tokens_delta(router, before)
    return {
        "input_tokens": usage["prompt_tokens"],
        "input_tokens_details": {"cached_tokens": 0},
        "output_tokens": usage["completion_tokens"],
        "output_tokens_details": {"reasoning_tokens": 0},
        "total_tokens": usage["total_tokens"],
    }


def _message_item(item_id: str, text: str) -> dict[str, Any]:
    return {
        "id": item_id,
        "type": "message",
        "status": "completed",
        "role": "assistant",
        "content": [{"type": "output_text", "text": text, "annotations": []}],
    }


def _custom_input(arguments: str) -> str:
    try:
        parsed = json.loads(arguments)
    except (json.JSONDecodeError, ValueError):
        return arguments
    if isinstance(parsed, dict):
        value = parsed.get("input")
        if isinstance(value, str):
            return value
    return arguments


def _function_call_items(
    result: Any, response_id: str, custom: set[str]
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for index, call in enumerate(result.tool_calls or []):
        if not isinstance(call, dict):
            continue
        fn = call.get("function")
        fn = fn if isinstance(fn, dict) else {}
        name = fn.get("name")
        if not isinstance(name, str) or not name:
            continue
        arguments = fn.get("arguments")
        if isinstance(arguments, dict):
            arguments = json.dumps(arguments, ensure_ascii=False, separators=(",", ":"))
        elif not isinstance(arguments, str):
            arguments = "{}"
        call_id = str(call.get("id") or f"call_{index}")
        if name in custom:
            items.append(
                {
                    "id": f"ctc_{response_id}_{index}",
                    "type": "custom_tool_call",
                    "status": "completed",
                    "call_id": call_id,
                    "name": name,
                    "input": _custom_input(arguments),
                }
            )
            continue
        items.append(
            {
                "id": f"fc_{response_id}_{index}",
                "type": "function_call",
                "status": "completed",
                "call_id": call_id,
                "name": name,
                "arguments": arguments,
            }
        )
    return items


def _output_items(result: Any, response_id: str, custom: set[str]) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    if result.text:
        items.append(_message_item(f"msg_{response_id}", result.text))
    items.extend(_function_call_items(result, response_id, custom))
    return items


def _response_object(
    *,
    response_id: str,
    model: str,
    result: Any,
    tools: list[dict[str, Any]],
    tool_choice: Any,
    parallel_tool_calls: bool | None,
    usage: dict[str, Any],
    custom: set[str],
    status: str = "completed",
) -> dict[str, Any]:
    return {
        "id": response_id,
        "object": "response",
        "created_at": int(time.time()),
        "status": status,
        "model": model,
        "output": _output_items(result, response_id, custom),
        "parallel_tool_calls": parallel_tool_calls if parallel_tool_calls is not None else True,
        "tool_choice": tool_choice if tool_choice is not None else "auto",
        "tools": tools,
        "usage": usage,
    }


def _response_shell(
    *,
    response_id: str,
    model: str,
    tools: list[dict[str, Any]],
    tool_choice: Any,
    parallel_tool_calls: bool | None,
    status: str = "in_progress",
) -> dict[str, Any]:
    return {
        "id": response_id,
        "object": "response",
        "created_at": int(time.time()),
        "status": status,
        "model": model,
        "output": [],
        "parallel_tool_calls": parallel_tool_calls if parallel_tool_calls is not None else True,
        "tool_choice": tool_choice if tool_choice is not None else "auto",
        "tools": tools,
    }


async def handle_responses(gw: Any, request: Request) -> Any:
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

    unsupported = sorted(k for k in body if k not in RESPONSES_SUPPORTED)
    if unsupported:
        notes = "; ".join(
            f"{key} ({RESPONSES_NOTES.get(key, 'not supported on /v1/responses')})"
            for key in unsupported
        )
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
    if not gw.authorized(request):
        return JSONResponse(oai_error(401, "Invalid API key provided", "authentication_error"), status_code=401)

    if body.get("store") not in (None, False):
        return JSONResponse(
            oai_error(
                400,
                "Invalid request body: store is always false — outfall persists no completion",
                "invalid_request_error",
                param="store",
            ),
            status_code=400,
        )

    if body.get("background") not in (None, False):
        return JSONResponse(
            oai_error(
                400,
                "Invalid request body: background is not supported — this router is "
                "synchronous and stateless",
                "invalid_request_error",
                param="background",
            ),
            status_code=400,
        )

    input_value = body.get("input")
    if input_value is None or (isinstance(input_value, list) and not input_value):
        return JSONResponse(oai_error(400, "input must be a non-empty string or array"), status_code=400)

    try:
        tools_raw = body.get("tools")
        tools, custom_tools, ignored_tools = responses_tools_to_openai(tools_raw)
        tools_echo = [t for t in tools_raw if isinstance(t, dict)] if isinstance(tools_raw, list) else []
    except ValueError as err:
        return JSONResponse(
            oai_error(400, f"Invalid request body: {err}", "invalid_request_error", param="tools"),
            status_code=400,
        )
    try:
        tool_choice = responses_tool_choice_to_openai(body.get("tool_choice"))
    except ValueError as err:
        return JSONResponse(
            oai_error(400, f"Invalid request body: {err}", "invalid_request_error", param="tool_choice"),
            status_code=400,
        )
    problem = _validate_tools_choice(tool_choice, tools)
    if problem:
        return JSONResponse(
            oai_error(400, f"Invalid request body: {problem}", "invalid_request_error", param="tool_choice"),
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

    text_block = body.get("text")
    if text_block is not None:
        if not isinstance(text_block, dict):
            return JSONResponse(oai_error(400, "text must be an object"), status_code=400)
        fmt = text_block.get("format")
        if fmt is not None and not (
            isinstance(fmt, dict) and fmt.get("type") == "text"
        ):
            return JSONResponse(
                oai_error(
                    400,
                    'text.format only supports {"type": "text"}; the worker does not '
                    "guarantee a JSON schema",
                    "invalid_request_error",
                    param="text.format",
                ),
                status_code=400,
            )

    try:
        messages = responses_input_to_messages(input_value, body.get("instructions"))
    except ValueError as err:
        return JSONResponse(oai_error(400, f"Invalid request body: {err}"), status_code=400)
    if not messages:
        return JSONResponse(oai_error(400, "no text content in input"), status_code=400)

    model = body.get("model")
    model = model if isinstance(model, str) and model else "router"
    stream = body.get("stream") is True
    max_tokens = num(body.get("max_output_tokens"))
    max_tokens = int(max_tokens) if max_tokens is not None else None
    temperature = num(body.get("temperature"))
    temperature = float(temperature) if temperature is not None else None
    top_p = num(body.get("top_p"))
    top_p = float(top_p) if top_p is not None else None
    target = to_target(resolve_model(model, gw.router))
    effective_private = private or gw.router.default_private
    refusal = private_ask_refusal(effective_private, target)
    if refusal:
        # Before the non-stream branch *and* the typed SSE generator: a stream
        # must not start a 200 and then report this as an error frame.
        return JSONResponse(oai_error(400, refusal, "invalid_request_error"), status_code=400)
    response_id = f"resp_{uuid.uuid4().hex}"
    before = tokens_before(gw.router)
    opts = gw.opts_for(
        target,
        temperature=temperature,
        max_tokens=max_tokens,
        top_p=top_p,
        tools=tools or None,
        tool_choice=tool_choice,
        parallel_tool_calls=parallel_tool_calls,
        private=private,
    )

    if not stream:
        result = await gw.router.chat_messages(messages, opts)
        err_msg = result_error(result)
        if err_msg:
            status = result.status or 500
            kind = "invalid_request_error" if status == 400 else "server_error"
            return JSONResponse(oai_error(status, err_msg, kind), status_code=status)
        response = _response_object(
            response_id=response_id,
            model=actual_model(result, gw.router),
            result=result,
            tools=tools_echo,
            tool_choice=tool_choice,
            parallel_tool_calls=parallel_tool_calls,
            usage=_response_usage(gw.router, before),
            custom=custom_tools,
        )
        response["outfall"] = route_summary(result, gw.router)
        if ignored_tools:
            response["outfall"]["ignoredTools"] = ignored_tools
        headers = {"x-outfall-ignored-tools": ",".join(ignored_tools)} if ignored_tools else None
        return JSONResponse(response, headers=headers)

    async def sse() -> Any:
        sequence = 0

        def frame(event: str, data: dict[str, Any]) -> str:
            nonlocal sequence
            data = {"type": event, "sequence_number": sequence, **data}
            sequence += 1
            return f"event: {event}\ndata: {json_dumps(data)}\n\n"

        yield frame(
            "response.created",
            {
                "response": _response_shell(
                    response_id=response_id,
                    model=model,
                    tools=tools_echo,
                    tool_choice=tool_choice,
                    parallel_tool_calls=parallel_tool_calls,
                )
            },
        )
        queue: asyncio.Queue[str] = asyncio.Queue(maxsize=SSE_QUEUE_MAX)
        emitted = ""
        text_open = False
        overflowed = False
        task: asyncio.Task[Any] | None = None
        message_item_id = f"msg_{response_id}"

        def write(text: str) -> None:
            nonlocal emitted, text_open, overflowed
            if not text:
                return
            emitted += text
            if not text_open:
                text_open = True
                if not enqueue_bounded(
                    queue,
                    frame(
                        "response.output_item.added",
                        {
                            "output_index": 0,
                            "item": {
                                "id": message_item_id,
                                "type": "message",
                                "status": "in_progress",
                                "role": "assistant",
                                "content": [],
                            },
                        },
                    ),
                ):
                    overflowed = True
                    if task is not None:
                        task.cancel()
                    return
                if not enqueue_bounded(
                    queue,
                    frame(
                        "response.content_part.added",
                        {
                            "item_id": message_item_id,
                            "output_index": 0,
                            "content_index": 0,
                            "part": {"type": "output_text", "text": "", "annotations": []},
                        },
                    ),
                ):
                    overflowed = True
                    if task is not None:
                        task.cancel()
                    return
            if not enqueue_bounded(
                queue,
                frame(
                    "response.output_text.delta",
                    {
                        "item_id": message_item_id,
                        "output_index": 0,
                        "content_index": 0,
                        "delta": text,
                    },
                ),
            ):
                overflowed = True
                if task is not None:
                    task.cancel()

        task = asyncio.create_task(gw.router.chat_messages(messages, gw.opts_for(
            target,
            temperature=temperature,
            max_tokens=max_tokens,
            top_p=top_p,
            on_token=write,
            tools=tools or None,
            tool_choice=tool_choice,
            parallel_tool_calls=parallel_tool_calls,
            private=private,
        )))
        async for chunk in pump_until_done(queue, task):
            yield chunk
        if overflowed:
            while not queue.empty():
                yield queue.get_nowait()
            yield frame(
                "response.failed",
                {
                    "response": {
                        "id": response_id,
                        "object": "response",
                        "status": "failed",
                        "error": {
                            "code": "server_error",
                            "message": "Stream consumer too slow; closing this response",
                        },
                    }
                },
            )
            return
        result = task.result()
        err = result_error(result)
        rest = "" if err else result.text[len(emitted) :]
        for piece in split_chunks(rest):
            write(piece)
            while not queue.empty():
                yield queue.get_nowait()
        while not queue.empty():
            yield queue.get_nowait()

        usage = _response_usage(gw.router, before)
        if err:
            yield frame(
                "response.failed",
                {
                    "response": {
                        "id": response_id,
                        "object": "response",
                        "status": "failed",
                        "model": model,
                        "error": {
                            "code": "invalid_request_error"
                            if (result.status or 500) == 400
                            else "server_error",
                            "message": err,
                        },
                    }
                },
            )
            return

        if text_open:
            full_text = emitted
            yield frame(
                "response.output_text.done",
                {
                    "item_id": message_item_id,
                    "output_index": 0,
                    "content_index": 0,
                    "text": full_text,
                },
            )
            yield frame(
                "response.content_part.done",
                {
                    "item_id": message_item_id,
                    "output_index": 0,
                    "content_index": 0,
                    "part": {"type": "output_text", "text": full_text, "annotations": []},
                },
            )
            yield frame(
                "response.output_item.done",
                {
                    "output_index": 0,
                    "item": _message_item(message_item_id, full_text),
                },
            )

        output_index = 1 if text_open else 0
        for call in result.tool_calls or []:
            fn = call.get("function") if isinstance(call, dict) else None
            fn = fn if isinstance(fn, dict) else {}
            name = fn.get("name")
            if not isinstance(name, str) or not name:
                continue
            arguments = fn.get("arguments")
            if isinstance(arguments, dict):
                arguments = json.dumps(arguments, ensure_ascii=False, separators=(",", ":"))
            elif not isinstance(arguments, str):
                arguments = "{}"
            call_id = str(call.get("id") or f"call_{output_index}")
            if name in custom_tools:
                item_id = f"ctc_{response_id}_{output_index}"
                custom_input = _custom_input(arguments)
                yield frame(
                    "response.output_item.added",
                    {
                        "output_index": output_index,
                        "item": {
                            "id": item_id,
                            "type": "custom_tool_call",
                            "status": "in_progress",
                            "call_id": call_id,
                            "name": name,
                            "input": "",
                        },
                    },
                )
                yield frame(
                    "response.custom_tool_call_input.delta",
                    {
                        "item_id": item_id,
                        "output_index": output_index,
                        "delta": custom_input,
                    },
                )
                yield frame(
                    "response.custom_tool_call_input.done",
                    {
                        "item_id": item_id,
                        "output_index": output_index,
                        "input": custom_input,
                    },
                )
                yield frame(
                    "response.output_item.done",
                    {
                        "output_index": output_index,
                        "item": {
                            "id": item_id,
                            "type": "custom_tool_call",
                            "status": "completed",
                            "call_id": call_id,
                            "name": name,
                            "input": custom_input,
                        },
                    },
                )
            else:
                item_id = f"fc_{response_id}_{output_index}"
                yield frame(
                    "response.output_item.added",
                    {
                        "output_index": output_index,
                        "item": {
                            "id": item_id,
                            "type": "function_call",
                            "status": "in_progress",
                            "call_id": call_id,
                            "name": name,
                            "arguments": "",
                        },
                    },
                )
                yield frame(
                    "response.function_call_arguments.delta",
                    {
                        "item_id": item_id,
                        "output_index": output_index,
                        "delta": arguments,
                    },
                )
                yield frame(
                    "response.function_call_arguments.done",
                    {
                        "item_id": item_id,
                        "output_index": output_index,
                        "arguments": arguments,
                    },
                )
                yield frame(
                    "response.output_item.done",
                    {
                        "output_index": output_index,
                        "item": {
                            "id": item_id,
                            "type": "function_call",
                            "status": "completed",
                            "call_id": call_id,
                            "name": name,
                            "arguments": arguments,
                        },
                    },
                )
            output_index += 1

        response = _response_object(
            response_id=response_id,
            model=actual_model(result, gw.router),
            result=result,
            tools=tools_echo,
            tool_choice=tool_choice,
            parallel_tool_calls=parallel_tool_calls,
            usage=usage,
            custom=custom_tools,
        )
        response["outfall"] = route_summary(result, gw.router)
        if ignored_tools:
            response["outfall"]["ignoredTools"] = ignored_tools
        yield frame("response.completed", {"response": response})

    headers = {**SSE_HEADERS}
    if ignored_tools:
        headers["x-outfall-ignored-tools"] = ",".join(ignored_tools)
    return StreamingResponse(sse(), media_type="text/event-stream", headers=headers)


__all__ = [
    "RESPONSES_NOOP",
    "RESPONSES_SUPPORTED",
    "handle_responses",
    "responses_input_to_messages",
    "responses_tool_choice_to_openai",
    "responses_tools_to_openai",
]
