"""A frontier-consult tool the router injects into a harness tool turn.

The harness owns the agent loop and never learns that the worker consulted a
stronger model. This module is the pure half of that: the tool definition the
worker is offered, the parser for the call it produces, and the condition under
which the tool may be offered at all. The router does the I/O (the guide
crossing, the gate and the receipt) in ``_relay_local``.

Nothing here touches the network, the config or the conversation, so the whole
surface is decided by plain arguments and is trivially testable.
"""

from __future__ import annotations

import json
from typing import Any

#: The injected tool's name. Prefixed so it cannot collide with a harness tool
#: by accident; a harness that already uses this name is the one case where the
#: router's copy wins, because the consult is the router's own affordance.
CONSULT_TOOL_NAME = "outfall_consult"


def consult_tool() -> dict[str, Any]:
    """The OpenAI-shaped function definition offered to the worker.

    Kept to one line of description and two arguments on purpose: a small worker
    reads the surface, and a long description competes with the harness's own
    tools for its attention.
    """
    return {
        "type": "function",
        "function": {
            "name": CONSULT_TOOL_NAME,
            "description": (
                "Ask the frontier for a procedure when this step is beyond the local worker"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {
                        "type": "string",
                        "description": "The step you are stuck on, stated as a question.",
                    },
                    "context": {
                        "type": "string",
                        "description": "Optional context the procedure should account for.",
                    },
                },
                "required": ["question"],
            },
        },
    }


def _arguments(call: dict[str, Any]) -> Any:
    fn = call.get("function")
    if not isinstance(fn, dict):
        return None
    raw = fn.get("arguments")
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except (TypeError, ValueError):
            return None
    return raw if raw is not None else {}


def parse_consult_call(call: dict[str, Any]) -> tuple[str, str] | None:
    """``(question, context)`` from an ``outfall_consult`` call, or None.

    None covers both "not our call" and "our name, unusable arguments": the
    router treats the two differently (relay vs. a validation result), so the
    name is checked by the caller first when that distinction matters.
    """
    fn = call.get("function")
    if not isinstance(fn, dict) or fn.get("name") != CONSULT_TOOL_NAME:
        return None
    args = _arguments(call)
    if not isinstance(args, dict):
        return None
    question = args.get("question")
    if not isinstance(question, str) or not question.strip():
        return None
    context = args.get("context")
    if context is not None and not isinstance(context, str):
        return None
    return question.strip(), (context or "").strip()


def should_offer(
    *,
    relay: bool,
    tools_offered: bool,
    can_delegate: bool,
    has_teacher: bool,
) -> bool:
    """Whether this turn may show the worker the consult tool.

    All four must hold: it is a harness-owned tool turn (``relay`` and
    ``tools_offered``), the router may reach a frontier model at all
    (``can_delegate`` is false in private mode and under ``model: local``), and
    a teacher target actually resolves (``has_teacher``).
    """
    return bool(relay and tools_offered and can_delegate and has_teacher)


__all__ = [
    "CONSULT_TOOL_NAME",
    "consult_tool",
    "parse_consult_call",
    "should_offer",
]
