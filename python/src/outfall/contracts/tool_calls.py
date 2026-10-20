"""The one place that knows what a tool call looks like.

The router **relays** tool calls; it never executes one. That makes this module a
wire-shape boundary, not a tool surface: it normalizes what a model produced into
a single canonical form so every hop (provider → router → gateway → harness)
agrees, and converts back to the shape a specific runtime wants (Ollama takes
object arguments; the OpenAI wire form takes a JSON string).

Canonical form is OpenAI's `message.tool_calls` entry —:

    {"id": "call_…", "type": "function",
     "function": {"name": str, "arguments": str}}   # arguments is JSON text

Everything here is pure: no I/O, so it is trivially testable and safe to call on
untrusted model output.
"""

from __future__ import annotations

import contextlib
import json
from typing import Any

ToolCall = dict[str, Any]


def arguments_text(value: Any) -> str:
    """Arguments as JSON text, whatever shape the model sent.

    OpenAI-compatible APIs send a JSON *string*. Ollama sends a parsed object.
    A model may also produce malformed text; that is preserved verbatim rather
    than replaced, because the harness (not the router) is the thing that gets
    to reject bad arguments.
    """
    if isinstance(value, str):
        return value
    if value is None:
        return "{}"
    try:
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError):
        return "{}"


def normalize_tool_calls(raw: Any) -> list[ToolCall]:
    """Any provider's tool-call list → canonical entries.

    Tolerates the differences on the wire: Ollama nests `index` under
    `function` and sends object arguments; some providers omit `id`. Entries
    without a usable function name are dropped — a nameless call is not
    executable by anyone and forwarding it would just confuse the harness.
    """
    if not isinstance(raw, list):
        return []
    out: list[ToolCall] = []
    for i, item in enumerate(raw):
        if not isinstance(item, dict):
            continue
        fn = item.get("function")
        if not isinstance(fn, dict):
            continue
        name = fn.get("name")
        if not isinstance(name, str) or not name:
            continue
        call_id = item.get("id")
        if not isinstance(call_id, str) or not call_id:
            call_id = f"call_{i}"
        out.append(
            {
                "id": call_id,
                "type": "function",
                "function": {"name": name, "arguments": arguments_text(fn.get("arguments"))},
            }
        )
    return out


def to_ollama_tool_calls(calls: list[ToolCall]) -> list[dict[str, Any]]:
    """Canonical entries → Ollama's `message.tool_calls` input shape.

    Ollama's template renders `function.name` and `function.arguments` as JSON,
    so arguments travel as the parsed object; a malformed JSON string is sent
    through as a string rather than failing the whole request.
    """
    out: list[dict[str, Any]] = []
    for call in calls:
        fn = call.get("function") if isinstance(call, dict) else None
        if not isinstance(fn, dict):
            continue
        name = fn.get("name")
        if not isinstance(name, str) or not name:
            continue
        args = fn.get("arguments")
        if isinstance(args, str):
            with contextlib.suppress(json.JSONDecodeError):
                args = json.loads(args)
        out.append({"function": {"name": name, "arguments": args}})
    return out


def serialize_tool_calls(calls: Any) -> str:
    """Stable text for scanning/logging — the same bytes reach the detector."""
    if not calls:
        return ""
    try:
        return json.dumps(calls, ensure_ascii=False, separators=(",", ":"))
    except (TypeError, ValueError):
        return ""


__all__ = [
    "ToolCall",
    "arguments_text",
    "normalize_tool_calls",
    "serialize_tool_calls",
    "to_ollama_tool_calls",
]
