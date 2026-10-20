"""The worker's own wire format — rendered and parsed here, not by the runtime.

A worker turn has exactly two moves: answer, or emit a tool call the harness will
run. A small model only makes those moves reliably if the bytes it sees at
inference are the bytes it was trained on, so the format belongs to outfall:

    <|system|>{system}<|tool|>[{"name":…,"description":…,"parameters":…}]<|/tool|><|end|>
    <|user|>{user}<|end|>
    <|tool|>{result}<|end|>
    <|assistant|>{text}<|tool_call|>[{"name":…,"arguments":…}]<|/tool_call|><|end|>
    <|assistant|>

Why the runtime is not allowed to do this — measured on phi4-mini with both
Ollama and llama.cpp:

* Both render tool definitions in OpenAI's wrapper shape
  (``{"type":"function","function":{…}}``) inside ``<|tool|>``. The model then
  mimics the wrapper — ``[{"type":"get_current_weather","function":{…}}]`` — or
  ignores the tools and answers prose. Rendered *bare*, it emits the call
  correctly (3/3 at temperature 0.7).
* Both hide *generated* special tokens from returned text, so a runtime-side
  parser has nothing to read while a runtime-side renderer has already corrupted
  the input.
* Neither runtime's chat endpoint returns tool calls for this model, so there is
  nothing to lean on.

So the host is treated as a completion engine: ``providers/local/completion_host``
sends these bytes and reads this parser's answer. The dataset builder
(``tools/rewrite_dataset/``, which grows the tools-shaped kinds next) imports the
same functions, so "what we trained is what we run" is a property of the code
rather than a hope — ``tests/worker_protocol_test.py`` pins the exact bytes.

Everything here is pure: no I/O, and safe to run on untrusted model output.
"""

from __future__ import annotations

import contextlib
import json
import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any, Literal

from outfall.contracts.tool_calls import ToolCall, arguments_text

#: Rendered when a caller offers tools but sends no system message. Microsoft's
#: Phi-4 template hangs the tools block off the system message; something has to
#: carry it, and this is the line the model's own runtime uses.
TOOLS_SYSTEM_LINE = "You are a helpful assistant with some tools."

_OPEN_TAG = "<|tool_call|>"
_CLOSE_TAG = "<|/tool_call|>"
_TAG_RE = re.compile(re.escape(_OPEN_TAG) + r"(.*?)" + re.escape(_CLOSE_TAG), re.DOTALL)
_FENCE_RE = re.compile(r"^```[A-Za-z0-9_-]*\s*(.*?)\s*```$", re.DOTALL)


@dataclass(frozen=True)
class WorkerReply:
    """What the worker said: either text, or calls for the harness to run."""

    kind: Literal["text", "tool_calls"]
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def _text_of(content: Any) -> str:
    """Message content as text. Strings pass through; part-lists are joined."""
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict):
                text = part.get("text")
                if isinstance(text, str):
                    parts.append(text)
        return "".join(parts)
    return str(content)


def bare_definitions(tools: Any) -> list[dict[str, Any]]:
    """Tool definitions as the model reads them: name, description, parameters.

    Accepts OpenAI's wire shape (``{"type":"function","function":{…}}``) because
    that is what callers send, and bare entries because that is what this module
    also produces for dataset rows.
    """
    out: list[dict[str, Any]] = []
    if not isinstance(tools, list):
        return out
    for item in tools:
        if not isinstance(item, dict):
            continue
        fn_raw = item.get("function")
        fn: dict[str, Any] = fn_raw if isinstance(fn_raw, dict) else item
        name = fn.get("name")
        if not isinstance(name, str) or not name:
            continue
        definition: dict[str, Any] = {"name": name}
        description = fn.get("description")
        if isinstance(description, str) and description:
            definition["description"] = description
        parameters = fn.get("parameters")
        definition["parameters"] = (
            parameters if isinstance(parameters, dict) else {"type": "object", "properties": {}}
        )
        out.append(definition)
    return out


def offered_tool_names(tools: Any) -> set[str]:
    """Names a caller actually offered. A call to anything else is not a call."""
    return {definition["name"] for definition in bare_definitions(tools)}


def _history_calls(raw: Any) -> list[dict[str, Any]]:
    """Assistant tool calls from history → the bare shape the prompt renders."""
    out: list[dict[str, Any]] = []
    if not isinstance(raw, list):
        return out
    for item in raw:
        if not isinstance(item, dict):
            continue
        fn_raw = item.get("function")
        fn: dict[str, Any] = fn_raw if isinstance(fn_raw, dict) else item
        name = fn.get("name")
        if not isinstance(name, str) or not name:
            continue
        args = fn.get("arguments")
        if isinstance(args, str):
            # A harness sends arguments as JSON text; render them as objects the
            # way the model emits them. A malformed string is left as-is — the
            # prompt should show what actually happened, not a repaired version.
            with contextlib.suppress(json.JSONDecodeError):
                args = json.loads(args)
        out.append({"name": name, "arguments": args if args is not None else {}})
    return out


def history_tool_names(messages: Iterable[dict]) -> set[str]:
    """Tool names already called in this conversation.

    A harness may send tool history without re-sending definitions; a call to a
    tool the conversation has already used is still a call.
    """
    names: set[str] = set()
    for message in messages:
        if isinstance(message, dict):
            names.update(call["name"] for call in _history_calls(message.get("tool_calls")))
    return names


def render_worker_prompt(messages: list[dict], tools: Any = None) -> str:
    """The exact bytes for one worker turn, ending in the assistant header."""
    definitions = bare_definitions(tools)
    parts: list[str] = []
    tools_placed = False

    def block() -> str:
        return f"<|tool|>{json.dumps(definitions, ensure_ascii=False)}<|/tool|>"

    has_system = any(
        isinstance(message, dict) and message.get("role") == "system" for message in messages
    )
    if definitions and not has_system:
        parts.append(f"<|system|>{TOOLS_SYSTEM_LINE}{block()}<|end|>")
        tools_placed = True

    for message in messages:
        if not isinstance(message, dict):
            continue
        role = message.get("role")
        content = _text_of(message.get("content"))
        if role == "system":
            if definitions and not tools_placed:
                parts.append(f"<|system|>{content or TOOLS_SYSTEM_LINE}{block()}<|end|>")
                tools_placed = True
            else:
                parts.append(f"<|system|>{content}<|end|>")
        elif role == "tool":
            parts.append(f"<|tool|>{content}<|end|>")
        elif role == "assistant":
            calls = _history_calls(message.get("tool_calls"))
            rendered = f"<|assistant|>{content}"
            if calls:
                rendered += f"{_OPEN_TAG}{json.dumps(calls, ensure_ascii=False)}{_CLOSE_TAG}"
            parts.append(rendered + "<|end|>")
        else:
            parts.append(f"<|{role or 'user'}|>{content}<|end|>")

    parts.append("<|assistant|>")
    return "".join(parts)


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


def _coerce_call(item: Any, allowed: set[str], index: int) -> ToolCall | None:
    """One parsed entry → a canonical call, or None if it is not a call.

    `arguments` must be present: a model echoing tool *definitions* back (name,
    description, parameters) is answering a question, not calling anything.
    """
    if not isinstance(item, dict):
        return None
    fn_raw = item.get("function")
    fn: dict[str, Any] = fn_raw if isinstance(fn_raw, dict) else item
    name = fn.get("name")
    if not isinstance(name, str) or name not in allowed or "arguments" not in fn:
        return None
    return {
        "id": f"call_{index}",
        "type": "function",
        "function": {"name": name, "arguments": arguments_text(fn.get("arguments"))},
    }


def _calls_from_json(body: str, allowed: set[str]) -> list[ToolCall]:
    """A JSON payload → calls. All-or-nothing: one bad entry voids the payload."""
    try:
        data = json.loads(body)
    except (json.JSONDecodeError, ValueError):
        return []
    items = data if isinstance(data, list) else [data]
    if not items:
        return []
    out: list[ToolCall] = []
    for item in items:
        call = _coerce_call(item, allowed, len(out))
        if call is None:
            return []
        out.append(call)
    return out


def parse_worker_reply(
    text: str,
    tools: Any = None,
    *,
    extra_names: Iterable[str] | None = None,
) -> WorkerReply:
    """Read a worker turn: text, or the calls it asked for.

    A call is recognised only when it is the *whole* reply — a tagged
    ``<|tool_call|>…<|/tool_call|>`` span, or a JSON array/object on its own
    (optionally in a fenced block) — and only for a tool the caller offered
    (``tools``, plus anything already called in this conversation via
    ``extra_names``). Prose that merely mentions JSON stays prose: an answer is
    not a call, and the router relays model text without acting on it.
    """
    raw = text or ""
    allowed = offered_tool_names(tools)
    if extra_names:
        allowed |= {name for name in extra_names if isinstance(name, str) and name}
    trimmed = raw.strip()
    if not allowed or not trimmed:
        return WorkerReply(kind="text", text=raw)

    spans = _TAG_RE.findall(trimmed)
    if spans and not _TAG_RE.sub("", trimmed).strip():
        calls: list[ToolCall] = []
        for payload in spans:
            found = _calls_from_json(payload.strip(), allowed)
            if not found:
                calls = []
                break
            calls.extend(found)
        if calls:
            return WorkerReply(kind="tool_calls", text="", tool_calls=calls)

    fenced = _FENCE_RE.match(trimmed)
    body = fenced.group(1).strip() if fenced else trimmed
    if body[:1] in ("[", "{"):
        calls = _calls_from_json(body, allowed)
        if calls:
            return WorkerReply(kind="tool_calls", text="", tool_calls=calls)

    return WorkerReply(kind="text", text=raw)


__all__ = [
    "TOOLS_SYSTEM_LINE",
    "WorkerReply",
    "bare_definitions",
    "history_tool_names",
    "offered_tool_names",
    "parse_worker_reply",
    "render_worker_prompt",
]
