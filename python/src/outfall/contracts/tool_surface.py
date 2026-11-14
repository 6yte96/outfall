"""A tool surface sized for a small worker, not for a frontier model.

A harness's stock profile is written for a model that can hold tens of
thousands of tokens: twenty-five tools, nested schemas, a description on every
property. A 4 K worker cannot hold that, and the runtime truncates rather than
complains, so the model answers from a half-rendered tool set. The router's
first answer used to be a 400; this module makes the surface fit instead.

Two operations, both deterministic and pure:

* **Compact** — keep every fact a call needs (tool name, description, argument
  names, types, required, enums) and drop presentation a small model does not
  use (`title`, `$schema`, examples, defaults, four-paragraph descriptions).
* **Select** — when even the compacted surface does not fit, keep the tools the
  current turn is most likely to need, by a stable lexical score against the
  request and the last tool result. A forced tool (`tool_choice`) is never
  dropped.

What this module does **not** do is invent, rename or accept a tool. The worker
can still call only a tool that survived into the surface it was shown, and the
parser is the same one as before. Compacted definitions are what the worker
reads; the harness's own schemas are untouched.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from typing import Any

#: A tool description longer than this is cut at a sentence boundary when one
#: exists, otherwise at the limit. The name and arguments are what a call needs.
DESCRIPTION_CHARS = 160
#: Property descriptions are hints, not contracts. Keep them one line.
PROPERTY_DESCRIPTION_CHARS = 96
#: Schema keys that are presentation only. `$defs` / `definitions` are kept:
#: dropping them would break a `$ref` and turn a valid schema into a lie.
_PRESENTATION_KEYS = frozenset(
    {"$schema", "title", "examples", "example", "default", "deprecated", "readOnly", "writeOnly"}
)
_TOKEN_RE = re.compile(r"[a-z0-9_.-]{3,}")
_STOPWORDS = frozenset(
    {
        "the",
        "and",
        "for",
        "with",
        "from",
        "this",
        "that",
        "into",
        "when",
        "then",
        "than",
        "you",
        "your",
        "are",
        "can",
        "will",
        "use",
        "using",
        "tool",
        "call",
        "please",
    }
)


def _short(text: str, limit: int) -> str:
    """One-line text of at most `limit` characters."""
    collapsed = " ".join(text.split())
    if len(collapsed) <= limit:
        return collapsed
    head = collapsed[:limit]
    cut = max(head.rfind(". "), head.rfind("! "), head.rfind("? "))
    if cut >= 40:
        return head[: cut + 1]
    return head.rstrip() + "…"


def _compact_schema(schema: Any, *, depth: int = 0) -> Any:
    """Recursively keep the parts of a JSON schema a call can depend on."""
    if depth > 8:
        return schema
    if isinstance(schema, list):
        return [_compact_schema(item, depth=depth + 1) for item in schema]
    if not isinstance(schema, dict):
        return schema
    out: dict[str, Any] = {}
    for key, value in schema.items():
        if key in _PRESENTATION_KEYS:
            continue
        if key == "description" and isinstance(value, str):
            limit = PROPERTY_DESCRIPTION_CHARS if depth > 0 else DESCRIPTION_CHARS
            out[key] = _short(value, limit)
            continue
        if key in ("properties", "$defs", "definitions") and isinstance(value, dict):
            out[key] = {
                name: _compact_schema(child, depth=depth + 1)
                for name, child in value.items()
                if isinstance(name, str)
            }
            continue
        if key in ("items", "additionalProperties", "contains", "propertyNames", "not"):
            out[key] = _compact_schema(value, depth=depth + 1)
            continue
        if key in ("anyOf", "oneOf", "allOf", "prefixItems") and isinstance(value, list):
            out[key] = [_compact_schema(item, depth=depth + 1) for item in value]
            continue
        out[key] = value
    return out


def compact_tool_definitions(tools: Any) -> list[dict[str, Any]]:
    """OpenAI-shaped tool definitions, with presentation removed.

    Accepts the wire shape (`{"type":"function","function":{…}}`) and bare
    entries, because both appear in this codebase: gateways send the wrapper,
    the dataset builder works in bare definitions. Output is always the wrapper
    shape the local providers and the wire expect.

    Names, argument keys, `required`, types, enums and defaults that a caller
    relies on are preserved. Only prose is shortened and presentation keys are
    dropped, so a call the worker emits is still a call the harness can run.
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
        if isinstance(description, str) and description.strip():
            definition["description"] = _short(description, DESCRIPTION_CHARS)
        parameters = fn.get("parameters")
        definition["parameters"] = (
            _compact_schema(parameters)
            if isinstance(parameters, dict)
            else {"type": "object", "properties": {}}
        )
        out.append({"type": "function", "function": definition})
    return out


def tool_definitions_chars(tools: Any) -> int:
    """Bytes (characters) the tool block costs on the wire."""
    if not tools:
        return 0
    try:
        return len(json.dumps(tools, ensure_ascii=False, separators=(",", ":")))
    except (TypeError, ValueError):
        return 0


def tool_definitions_tokens(tools: Any) -> int:
    """The same size in the router's ~4-chars-per-token currency."""
    return max(1, tool_definitions_chars(tools) // 4) if tools else 0


def tool_names(tools: Any) -> list[str]:
    """Names in surface order, without duplicates."""
    seen: set[str] = set()
    names: list[str] = []
    for item in tools or []:
        if not isinstance(item, dict):
            continue
        fn = item.get("function")
        fn = fn if isinstance(fn, dict) else item
        name = fn.get("name")
        if isinstance(name, str) and name and name not in seen:
            seen.add(name)
            names.append(name)
    return names


def _text_of(value: Any) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        return " ".join(
            str(part.get("text", "")) if isinstance(part, dict) else str(part) for part in value
        )
    return ""


def _tokens(text: str) -> set[str]:
    return {t for t in _TOKEN_RE.findall(text.lower()) if t not in _STOPWORDS}


def _score(
    definition: dict[str, Any],
    query_tokens: set[str],
    query_text: str,
    used: set[str],
) -> int:
    raw_fn = definition.get("function")
    fn: dict[str, Any] = raw_fn if isinstance(raw_fn, dict) else definition
    name = str(fn.get("name") or "")
    description = str(fn.get("description") or "")
    score = 0
    if name and name.lower() in query_text:
        score += 100
    name_tokens = _tokens(name.replace("_", " ").replace("-", " ").replace(".", " "))
    score += 12 * len(name_tokens & query_tokens)
    if name in used:
        score += 25
    score += len(_tokens(description) & query_tokens)
    return score


def select_tool_definitions(
    tools: list[dict[str, Any]],
    *,
    query: str,
    max_chars: int,
    forced: str | None = None,
    used: Iterable[str] | None = None,
    min_keep: int = 1,
) -> tuple[list[dict[str, Any]], list[str]]:
    """The best-fitting subset, plus the names that were left out.

    Ordering is stable: score first, then the harness's own order. A forced
    tool is included first and is never reported as pruned. At least
    ``min_keep`` tools are returned even when they exceed ``max_chars`` — the
    caller's fit check will refuse the turn with honest numbers rather than
    handing the model an empty surface.
    """
    if not tools:
        return [], []
    query_text = query.lower()
    query_tokens = _tokens(query)
    used_names = {name for name in (used or []) if isinstance(name, str) and name}
    ranked = sorted(
        enumerate(tools),
        key=lambda pair: (
            -_score(pair[1], query_tokens, query_text, used_names),
            pair[0],
        ),
    )
    chosen: list[dict[str, Any]] = []
    chosen_names: set[str] = set()
    chars = 0
    ordered: list[tuple[int, dict[str, Any]]] = []
    if forced:
        for index, definition in ranked:
            raw_fn = definition.get("function")
            fn: dict[str, Any] = raw_fn if isinstance(raw_fn, dict) else definition
            if fn.get("name") == forced:
                ordered.append((index, definition))
                break
    ordered.extend((index, definition) for index, definition in ranked if (index, definition) not in ordered)
    for _index, definition in ordered:
        name = tool_names([definition])[0] if tool_names([definition]) else ""
        if name in chosen_names:
            continue
        size = tool_definitions_chars([definition])
        if chosen and chars + size > max_chars and len(chosen) >= max(1, min_keep):
            continue
        chosen.append(definition)
        if name:
            chosen_names.add(name)
        chars += size
    # Restore surface order for the model; ranking was an implementation detail.
    chosen.sort(key=lambda d: tools.index(d) if d in tools else 0)
    pruned = [name for name in tool_names(tools) if name not in chosen_names]
    return chosen, pruned


def forced_tool_name(tool_choice: Any) -> str | None:
    """The tool a `tool_choice` object names, if any."""
    if not isinstance(tool_choice, dict):
        return None
    fn = tool_choice.get("function")
    if isinstance(fn, dict):
        name = fn.get("name")
        return name if isinstance(name, str) and name else None
    # Anthropic's shape is normalized before this point, but accepting it here
    # makes the helper usable by both gateways.
    name = tool_choice.get("name")
    return name if isinstance(name, str) and name else None


def tools_for_choice(tools: Any, tool_choice: Any) -> list[dict[str, Any]]:
    """The surface a turn should actually offer, honoring `tool_choice`.

    `none` means the caller forbids a call, so the worker is offered nothing and
    answers in prose. A named tool narrows the surface to that tool. `auto` and
    `required` keep the whole surface; `required` is enforced by the grammar.
    """
    definitions = compact_tool_definitions(tools)
    if tool_choice == "none":
        return []
    forced = forced_tool_name(tool_choice)
    if forced:
        return [d for d in definitions if tool_names([d]) == [forced]]
    return definitions


__all__ = [
    "DESCRIPTION_CHARS",
    "PROPERTY_DESCRIPTION_CHARS",
    "compact_tool_definitions",
    "forced_tool_name",
    "select_tool_definitions",
    "tool_definitions_chars",
    "tool_definitions_tokens",
    "tool_names",
    "tools_for_choice",
]
