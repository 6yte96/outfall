"""Port of `test/decision.test.ts`."""

import pytest

from alone_router.core.decision import (
    extract_delegate_reason,
    has_delegate_signal,
    is_refusal_or_instruction,
    should_delegate,
    strip_control_tokens,
)


def test_detects_delegate_signal() -> None:
    assert has_delegate_signal("DELEGATE complex architecture task") is True
    assert has_delegate_signal("Some text\nDELEGATE needs a full refactor\nmore text") is True


def test_extracts_the_reason() -> None:
    assert (
        extract_delegate_reason("DELEGATE design a microservice architecture") == "design a microservice architecture"
    )


def test_does_not_false_positive_on_normal_answers() -> None:
    assert has_delegate_signal("2 + 2 is 4") is False
    assert has_delegate_signal("The delegation protocol is a contract") is False


def test_flags_refusals_and_instruction_style_answers() -> None:
    assert is_refusal_or_instruction("I can't access your machine.") is True
    assert is_refusal_or_instruction("I'm just an AI, I can't do that.") is True
    assert is_refusal_or_instruction("As an assistant I have no tools") is True
    # Instructional answers are legitimate worker output, not a delegate signal.
    assert is_refusal_or_instruction("Here's how you can do it yourself:") is False
    assert is_refusal_or_instruction("Step 1: install npm") is False
    assert is_refusal_or_instruction("```bash\nnpm install\n```") is False


def test_does_not_flag_plain_answers_as_refusals() -> None:
    assert is_refusal_or_instruction("The capital of France is Paris.") is False
    assert is_refusal_or_instruction("I can see why you'd ask.") is False


def test_should_delegate_combines_both_signals() -> None:
    assert should_delegate("DELEGATE big task") is True
    assert should_delegate("I'm just an AI, I can't do that.") is True
    assert should_delegate("Answer: 42") is False


def test_strips_delegate_control_tokens() -> None:
    assert strip_control_tokens("DELEGATE big task\n\nHere is the rest") == "Here is the rest"


@pytest.mark.parametrize(
    ("text", "reason"),
    [
        ("DELEGATE needs full refactor", "needs full refactor"),
        ("prefix\nDELEGATE research the topic", "research the topic"),
    ],
)
def test_extract_reason_variants(text: str, reason: str) -> None:
    assert extract_delegate_reason(text) == reason


def test_extract_reason_default() -> None:
    assert extract_delegate_reason("no signal here") == "complex task"
