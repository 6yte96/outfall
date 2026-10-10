"""Port of `src/core/decision.ts` — pure routing-decision functions.

The only routing logic in the system: DELEGATE parsing + instruction/refusal
detection + ASK envelope parsing. Kept free of I/O so it stays trivially
testable and picklable.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

# Case-insensitive: a model that means to escalate writes `Delegate:`, `delegate:`,
# or `DELEGATE`. Matching only uppercase meant a genuine escalation was returned to
# the user as prose instead of being routed — observed on qwen2.5:3b via /api/chat.
DELEGATE_RE = re.compile(r"^[ \t]*delegate[ \t]*:?[ \t]+(.+)$", re.MULTILINE | re.IGNORECASE)

# Small models sometimes emit a bare `DELEGATE` (or `DELEGATE:`) with no reason.
# That is still a delegation signal, and it must never surface as prose.
DELEGATE_BARE_RE = re.compile(r"^[ \t]*delegate[ \t]*:?[ \t]*$", re.MULTILINE | re.IGNORECASE)

ASK_RE = re.compile(r"^[ \t]*ask\b", re.MULTILINE | re.IGNORECASE)

ASK_ALLOWED_FIELDS = {"goal", "tools", "attempt", "errorClass"}

# Capability refusals only — instructional answers ("step 1", code fences) are
# legitimate worker output and must not force a paid remote call.
REFUSAL_MARKERS: list[re.Pattern[str]] = [
    re.compile(r"\bi (can'?t|cannot|am not able to|don'?t have)\b", re.IGNORECASE),
    re.compile(r"\bi'?m (sorry|just an?|a text[ -]based)", re.IGNORECASE),
    re.compile(r"\bno (tools|access|permissions)\b", re.IGNORECASE),
    re.compile(r"\bas an? (ai|assistant|language model)\b", re.IGNORECASE),
]


def has_delegate_signal(text: str) -> bool:
    stripped = text.strip()
    return bool(DELEGATE_RE.search(stripped)) or bool(DELEGATE_BARE_RE.search(stripped))


def extract_delegate_reason(text: str) -> str:
    stripped = text.strip()
    m = DELEGATE_RE.search(stripped)
    if m:
        reason = m.group(1).strip()
        # Models sometimes wrap the reason as JSON: DELEGATE {"reason": "..."}.
        # Unwrap it so logs, events and the dashboard get a readable sentence.
        if reason.startswith("{"):
            try:
                parsed = json.loads(reason)
            except json.JSONDecodeError:
                parsed = None
            if isinstance(parsed, dict):
                inner = parsed.get("reason") or parsed.get("why") or parsed.get("task")
                if isinstance(inner, str) and inner.strip():
                    return inner.strip()
        return reason
    if DELEGATE_BARE_RE.search(stripped):
        # A worker that escalated without writing a task has authored nothing.
        # Returning an empty brief makes the router fall back to forwarding the
        # conversation, which at least carries the request. Returning this
        # human-readable placeholder instead meant it became the outbound payload
        # verbatim: the frontier model received "worker requested delegation
        # without a reason" as the entire task. An untrained worker emits a bare
        # DELEGATE often, so this was easy to hit.
        return ""
    return "complex task"


def is_refusal_or_instruction(text: str) -> bool:
    lower = text.lower()
    return any(re_.search(lower) for re_ in REFUSAL_MARKERS)


def should_delegate(text: str) -> bool:
    return has_delegate_signal(text) or is_refusal_or_instruction(text)


def strip_control_tokens(text: str) -> str:
    without = DELEGATE_RE.sub("", text)
    return DELEGATE_BARE_RE.sub("", without).strip()


def has_ask_signal(text: str) -> bool:
    return bool(ASK_RE.search(text.strip()))


@dataclass
class AskParse:
    ok: bool
    payload: dict | None = None
    reason: str | None = None
    extras: list[str] = field(default_factory=list)


def parse_ask(text: str) -> AskParse | None:
    """Parse an ASK line from worker output.

    Returns None when no ASK signal is present; AskParse(ok=False) for a
    malformed envelope (never sent); AskParse(ok=True) with a validated,
    canonical payload.
    """
    stripped = text.strip()
    m = ASK_RE.search(stripped)
    if not m:
        return None
    body = stripped[m.end() :].lstrip()
    if not body:
        return AskParse(ok=False, reason="missing payload")
    try:
        raw, _end = json.JSONDecoder().raw_decode(body)
    except json.JSONDecodeError:
        return AskParse(ok=False, reason="unparseable JSON")
    if not isinstance(raw, dict):
        return AskParse(ok=False, reason="payload must be a JSON object")

    extras = [k for k in raw if k not in ASK_ALLOWED_FIELDS]
    if extras:
        return AskParse(ok=False, reason=f"disallowed fields: {', '.join(sorted(extras))}", extras=extras)
    goal = raw.get("goal")
    tools = raw.get("tools")
    if not isinstance(goal, str) or not goal.strip():
        return AskParse(ok=False, reason="'goal' is required and must be a non-empty string")
    if len(goal) > 300:
        return AskParse(ok=False, reason="'goal' exceeds 300 characters")
    if not isinstance(tools, list) or not all(isinstance(t, str) and t for t in tools):
        return AskParse(ok=False, reason="'tools' is required and must be a list of tool names")
    attempt = raw.get("attempt")
    err_class = raw.get("errorClass")
    if attempt is not None and not isinstance(attempt, str):
        return AskParse(ok=False, reason="'attempt' must be a string or null")
    if err_class is not None and not isinstance(err_class, str):
        return AskParse(ok=False, reason="'errorClass' must be a string or null")

    return AskParse(
        ok=True,
        payload={
            "goal": goal.strip(),
            "tools": [t.strip() for t in tools][:20],
            "attempt": attempt,
            "errorClass": err_class,
        },
        extras=extras,
    )


def canonical_envelope(payload: dict) -> str:
    """Re-serialize an ASK payload — the worker's raw text is never sent."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"))


__all__ = [
    "ASK_ALLOWED_FIELDS",
    "ASK_RE",
    "AskParse",
    "DELEGATE_BARE_RE",
    "DELEGATE_RE",
    "REFUSAL_MARKERS",
    "canonical_envelope",
    "extract_delegate_reason",
    "has_ask_signal",
    "has_delegate_signal",
    "is_refusal_or_instruction",
    "parse_ask",
    "should_delegate",
    "strip_control_tokens",
]
