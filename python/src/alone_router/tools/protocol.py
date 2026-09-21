"""Port of `src/tools/protocol.ts` — `TOOL <name> <json-args>` control-line parsing."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

TOOL_RE = re.compile(r"^TOOL\s+([a-zA-Z][a-zA-Z0-9_.-]*)(?:\s+(\{.*\}))?\s*$", re.MULTILINE)


@dataclass
class ParsedToolCall:
    name: str
    args: dict = field(default_factory=dict)


def extract_tool_calls(text: str) -> list[ParsedToolCall]:
    calls: list[ParsedToolCall] = []
    for m in TOOL_RE.finditer(text):
        name = m.group(1)
        args: dict = {}
        if m.group(2):
            try:
                args = json.loads(m.group(2))
            except json.JSONDecodeError:
                continue
        calls.append(ParsedToolCall(name=name, args=args))
    return calls


def strip_tool_tokens(text: str) -> str:
    lines = [line for line in text.split("\n") if not TOOL_RE.match(line)]
    return "\n".join(lines).strip()


def format_tool_result(name: str, result: str) -> str:
    return f"tool:{name}\n{result}"


__all__ = ["ParsedToolCall", "TOOL_RE", "extract_tool_calls", "format_tool_result", "strip_tool_tokens"]
