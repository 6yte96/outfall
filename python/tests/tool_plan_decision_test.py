"""The tool-turn control state machine, without a model or a provider."""

from __future__ import annotations

from outfall.core.tool_plan import decide_tool_turn


def test_plain_text_is_relayed_unchanged() -> None:
    decision = decide_tool_turn(
        "The file says hello.",
        has_tool_calls=False,
        can_delegate=True,
        plan_used=False,
        private=False,
        has_remote=True,
    )
    assert decision.action == "relay"
    assert decision.text == "The file says hello."


def test_a_tool_call_wins_over_a_control_line() -> None:
    decision = decide_tool_turn(
        "DELEGATE should not be here",
        has_tool_calls=True,
        can_delegate=True,
        plan_used=False,
        private=False,
        has_remote=True,
    )
    assert decision.action == "relay"
    assert decision.text == ""
    assert decision.brief == ""


def test_a_worker_brief_requests_a_plan_once() -> None:
    decision = decide_tool_turn(
        "DELEGATE decide the next shell command",
        has_tool_calls=False,
        can_delegate=True,
        plan_used=False,
        private=False,
        has_remote=True,
    )
    assert decision.action == "borrow"
    assert decision.brief == "decide the next shell command"


def test_private_and_no_remote_get_the_right_nudge() -> None:
    private = decide_tool_turn(
        "DELEGATE need a plan",
        has_tool_calls=False,
        can_delegate=False,
        plan_used=False,
        private=True,
        has_remote=True,
    )
    assert private.action == "nudge"
    assert private.nudge == "private"

    solo = decide_tool_turn(
        "DELEGATE need a plan",
        has_tool_calls=False,
        can_delegate=False,
        plan_used=False,
        private=False,
        has_remote=False,
    )
    assert solo.action == "nudge"
    assert solo.nudge == "solo"

    unavailable = decide_tool_turn(
        "DELEGATE need a plan",
        has_tool_calls=False,
        can_delegate=False,
        plan_used=False,
        private=False,
        has_remote=True,
    )
    assert unavailable.action == "nudge"
    assert unavailable.nudge == "unavailable"


def test_a_second_delegate_is_stripped_not_granted() -> None:
    decision = decide_tool_turn(
        "DELEGATE another plan",
        has_tool_calls=False,
        can_delegate=True,
        plan_used=True,
        private=False,
        has_remote=True,
    )
    assert decision.action == "strip"
    assert decision.text == ""
