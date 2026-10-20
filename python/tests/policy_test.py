"""Policy arithmetic — budgets converted into hard caps, gates that cannot be
switched off by a legacy flag.

`maxCost` used to be prose in a prompt. These tests pin the replacement: a
dollar bound that becomes a token cap, and a skip when the input alone spends
the budget.
"""

from __future__ import annotations

from outfall.core.policy import (
    DEFAULT_TOKEN_CEILING,
    MIN_USEFUL_TOKENS,
    budget_for,
    estimate_tokens,
    gate_warnings,
)


class _Cfg:
    """Minimal ConfigLike stub — privacy plus the legacy flag is all policy reads."""

    def __init__(self, privacy: object, legacy: bool | None) -> None:
        self.privacy = privacy
        self.legacy_delegation = legacy
        self.providers: list[object] = []


def test_estimate_tokens_is_chars_over_four() -> None:
    assert estimate_tokens(40) == 10
    assert estimate_tokens(0) == 1  # never zero — a request has some cost


def test_without_pricing_the_ceiling_applies_and_nothing_is_claimed() -> None:
    b = budget_for(max_cost=0.5, pricing=None, est_input_tokens=100)
    assert b is not None
    assert b.token_cap == DEFAULT_TOKEN_CEILING
    assert b.price_enforced is False


def test_without_a_cap_there_is_nothing_to_convert() -> None:
    b = budget_for(max_cost=None, pricing=(1.0, 2.0), est_input_tokens=100)
    assert b is not None
    assert b.token_cap == DEFAULT_TOKEN_CEILING
    assert b.price_enforced is False


def test_conversion_deducts_the_input_cost_first() -> None:
    # $0.006 at $3/Mtok output buys 2000 tokens. Eight input tokens at $3/Mtok
    # cost $0.000024, so 1992 affordable output tokens remain — the input
    # deduction is the difference between a budget and a guess.
    b = budget_for(max_cost=0.006, pricing=(3.0, 3.0), est_input_tokens=8)
    assert b is not None
    assert b.token_cap == 1992
    assert b.price_enforced is True


def test_cap_with_never_exceeds_the_budget() -> None:
    b = budget_for(max_cost=1.0, pricing=(0.0, 1.0), est_input_tokens=0)
    assert b is not None
    assert b.cap_with(99999) == DEFAULT_TOKEN_CEILING
    assert b.cap_with(100) == 100


def test_input_alone_breaks_the_budget_means_no_attempt() -> None:
    assert budget_for(max_cost=0.001, pricing=(1000.0, 1000.0), est_input_tokens=100) is None


def test_absurdly_small_affordability_is_skipped_not_clamped_up() -> None:
    # Ten affordable tokens is not a budget; forcing a floor would itself
    # overspend, so the target is skipped instead.
    b = budget_for(max_cost=0.00001, pricing=(0.0, 1.0), est_input_tokens=0)
    assert b is None
    assert MIN_USEFUL_TOKENS > 10


def test_zero_output_price_cannot_be_enforced() -> None:
    b = budget_for(max_cost=1.0, pricing=(1.0, 0.0), est_input_tokens=10)
    assert b is not None
    assert b.token_cap == DEFAULT_TOKEN_CEILING


def test_gate_warnings_call_out_an_ignored_legacy_flag() -> None:
    from outfall.contracts import PrivacyConfig

    cfg = _Cfg(PrivacyConfig(enabled=True, mode="redact", block_on_critical=True), True)
    warns = gate_warnings(cfg)
    assert any("legacyDelegation" in w and "no longer bypasses" in w for w in warns)


def test_gate_warnings_note_the_rewrite_alias() -> None:
    from outfall.contracts import PrivacyConfig

    cfg = _Cfg(PrivacyConfig(enabled=True, mode="rewrite", block_on_critical=True), False)
    warns = gate_warnings(cfg)
    assert any("rewrite" in w and "redact" in w for w in warns)


def test_gate_warnings_quiet_on_a_clean_config() -> None:
    from outfall.contracts import PrivacyConfig

    cfg = _Cfg(PrivacyConfig(enabled=True, mode="redact", block_on_critical=True), False)
    assert gate_warnings(cfg) == []


def test_gate_warnings_quiet_when_privacy_is_off_on_purpose() -> None:
    from outfall.contracts import PrivacyConfig

    cfg = _Cfg(PrivacyConfig(enabled=False, mode="redact", block_on_critical=True), False)
    assert gate_warnings(cfg) == []
