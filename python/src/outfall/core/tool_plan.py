"""The tool-turn control state machine — pure policy, no model, no I/O.

A harness-owned tool turn has one of five outcomes at the control layer:

* **relay** — text and/or structured calls go back to the harness unchanged;
* **borrow** — the worker wrote a `DELEGATE` brief, so the router should borrow
  a plan and retry the worker;
* **nudge** — no plan can be borrowed (private, no remote, or the borrow failed),
  so the worker gets one corrective turn to act itself;
* **strip** — a second `DELEGATE` after the one allowed plan is removed and the
  turn is returned as text.

This lives below the prompt and below the provider. The prompt only teaches the
protocol token; the parser and this decision are what make the behaviour
deterministic and testable.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from outfall.core.decision import (
    extract_delegate_reason,
    has_delegate_signal,
    strip_control_tokens,
)

ToolTurnAction = Literal["relay", "borrow", "nudge", "strip"]
NudgeReason = Literal["private", "solo", "unavailable"]


@dataclass(frozen=True)
class ToolTurnDecision:
    action: ToolTurnAction
    text: str = ""
    brief: str = ""
    nudge: NudgeReason | None = None


def decide_tool_turn(
    text: str,
    *,
    has_tool_calls: bool,
    can_delegate: bool,
    plan_used: bool,
    private: bool,
    has_remote: bool,
) -> ToolTurnDecision:
    """What to do with one generated tool-turn reply.

    A structured call always wins: a model that emitted both a call and a
    control line gets the call relayed, and the line is stripped from the text.
    A control line without a call is either a request to borrow a plan or a
    reason to nudge the worker to act itself. The second request after a plan
    is stripped, never granted: one hidden delegation per harness turn.
    """
    if has_tool_calls:
        return ToolTurnDecision(
            "relay",
            text=strip_control_tokens(text) if has_delegate_signal(text) else text,
        )
    if not has_delegate_signal(text):
        return ToolTurnDecision("relay", text=text)

    brief = extract_delegate_reason(text).strip()
    if can_delegate and not plan_used and brief:
        return ToolTurnDecision("borrow", brief=brief)

    if not plan_used:
        if private:
            return ToolTurnDecision("nudge", nudge="private")
        if not has_remote:
            return ToolTurnDecision("nudge", nudge="solo")
        return ToolTurnDecision("nudge", nudge="unavailable")

    return ToolTurnDecision("strip", text=strip_control_tokens(text))


__all__ = ["NudgeReason", "ToolTurnAction", "ToolTurnDecision", "decide_tool_turn"]
