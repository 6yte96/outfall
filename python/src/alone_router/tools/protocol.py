"""`TOOL <name> <json-args>` control-line parsing.

Small models are sloppy about control syntax, so the parser is deliberately
tolerant in ways that are safe:

- the JSON argument block may be attached (`TOOL file.read{"path":"a"}`) or
  separated by whitespace (`TOOL file.read {"path":"a"}`);
- a doubled prefix (`TOOL TOOL.file.read{...}`) is normalised to `file.read`.

Anything that still looks like a control line but cannot be parsed is *never*
returned to the user as assistant prose — `strip_tool_control_lines` removes it.
That keeps internal protocol syntax out of user-visible output.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

TOOL_RE = re.compile(
    r"^[ \t]*TOOL[ \t]+([a-zA-Z][a-zA-Z0-9_.-]*)[ \t]*(\{.*\})?[ \t]*$",
    re.MULTILINE,
)

# Any line that *looks* like control syntax, valid or not. Used to keep
# `TOOL ...` protocol lines out of user-visible answers.
TOOL_CONTROL_LINE_RE = re.compile(r"^[ \t]*TOOL(?:[ \t]+\S+|\s*$)", re.MULTILINE)


@dataclass
class ParsedToolCall:
    name: str
    args: dict = field(default_factory=dict)


def normalise_tool_name(name: str) -> str:
    """`TOOL.file.read` -> `file.read` (small models sometimes double the prefix)."""
    name = name.strip()
    while name.upper().startswith("TOOL."):
        name = name[5:]
    return name


def extract_tool_calls(text: str) -> list[ParsedToolCall]:
    calls: list[ParsedToolCall] = []
    for m in TOOL_RE.finditer(text):
        name = normalise_tool_name(m.group(1))
        args: dict = {}
        if m.group(2):
            try:
                parsed = json.loads(m.group(2))
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                args = parsed
            else:
                continue
        calls.append(ParsedToolCall(name=name, args=args))
    return calls


def strip_tool_tokens(text: str) -> str:
    lines = [line for line in text.split("\n") if not TOOL_RE.match(line)]
    return "\n".join(lines).strip()


def strip_tool_control_lines(text: str) -> str:
    """Drop *any* line that looks like a TOOL control line, valid or malformed.

    `strip_tool_tokens` only removes well-formed calls; this is the wider net
    used before text is shown to a user, so a malformed control line can never
    leak into the answer.
    """
    if not text:
        return text
    kept = [line for line in text.split("\n") if not TOOL_CONTROL_LINE_RE.match(line)]
    return "\n".join(kept).strip()


def format_tool_result(name: str, result: str) -> str:
    return f"tool:{name}\n{result}"


__all__ = [
    "ParsedToolCall",
    "TOOL_CONTROL_LINE_RE",
    "TOOL_RE",
    "extract_tool_calls",
    "format_tool_result",
    "normalise_tool_name",
    "strip_tool_control_lines",
    "strip_tool_tokens",
]
