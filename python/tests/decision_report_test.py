"""The decision report turns the shadow log into the numbers P3 needs.

The test that matters is `test_the_estimate_separates_beyond_from_trivial`: if the
complexity buckets do not concentrate escalations where the hard tasks are, the
estimate is not earning its place in the policy.
"""

from __future__ import annotations

import json

from tools.decision_report import format_text, load, summarise


def _rec(
    mode: str,
    outcome: str = "answered",
    score: float = 0.0,
    *,
    recovered: bool = False,
    latency: int | None = 100,
    declared: bool = False,
    tin: int = 10,
    tout: int = 5,
) -> dict:
    return {
        "taskId": "t",
        "turn": {"kind": "prose", "tools": 0},
        "selfAssessment": {
            "inferred": {"score": score, "signals": [], "tokens": 1, "tools": 0, "history": 1},
            "declared": {"mode": mode} if declared else None,
        },
        "decision": {"mode": mode, "reason": "r", "policy": "v1"},
        "outcome": {
            "kind": outcome,
            "recovered": recovered,
            "latencyMs": latency,
            "tokensIn": tin,
            "tokensOut": tout,
        },
        "crossing": {"tier": None, "chars": 0, "keptFraction": 0.0, "ledgerId": None},
        "lesson": {"candidate": False, "state": "none"},
    }


def test_load_skips_missing_and_broken_lines(tmp_path) -> None:
    p = tmp_path / "d.jsonl"
    p.write_text(json.dumps(_rec("answer")) + "\n{not json}\n\n" + json.dumps(_rec("delegate")))
    rows = load(p)
    assert len(rows) == 2
    assert load(tmp_path / "nope.jsonl") == []


def test_modes_outcomes_and_rates() -> None:
    records = [
        _rec("answer"),
        _rec("answer"),
        _rec("delegate", outcome="delegated"),
        _rec("answer", outcome="refused"),
        _rec("answer", outcome="stayed"),
    ]
    rep = summarise(records)
    assert rep["total"] == 5
    assert rep["byMode"]["answer"] == 4
    assert rep["byMode"]["delegate"] == 1
    # refused and stayed never had the option to escalate
    assert rep["considered"] == 3
    assert rep["escalationRate"] == round(1 / 3, 4)


def test_recovery_and_declaration_counts() -> None:
    records = [_rec("answer", recovered=True, declared=True), _rec("answer")]
    rep = summarise(records)
    assert rep["recovered"] == 1
    assert rep["recoveryRate"] == 0.5
    assert rep["declared"] == 1
    assert rep["declaredRate"] == 0.5


def test_buckets_count_each_turn_once() -> None:
    records = [
        _rec("answer", score=0.0),
        _rec("delegate", outcome="delegated", score=0.3),
        _rec("delegate", outcome="delegated", score=0.8),
        _rec("answer", score=1.0),
    ]
    rep = summarise(records)
    assert sum(b["count"] for b in rep["buckets"]) == len(records)
    assert rep["buckets"][0]["count"] == 1  # 0.0
    assert rep["buckets"][1]["count"] == 1  # 0.3
    assert rep["buckets"][2]["count"] == 0  # 0.5-0.75
    assert rep["buckets"][3]["count"] == 2  # 0.8 and 1.0


def test_latency_percentiles_ignore_missing() -> None:
    records = [
        _rec("answer", latency=100),
        _rec("answer", latency=200),
        _rec("answer", latency=None),
    ]
    rep = summarise(records)
    assert rep["latency"]["answer"]["count"] == 2
    assert rep["latency"]["answer"]["p50"] in (100, 200)


def test_tokens_are_summed() -> None:
    rep = summarise([_rec("answer", tin=10, tout=5), _rec("answer", tin=20, tout=7)])
    assert rep["tokensIn"] == 30
    assert rep["tokensOut"] == 12


def test_the_estimate_separates_beyond_from_trivial() -> None:
    """The point of the estimate: escalations should land in the high buckets."""
    trivial = [_rec("answer", score=0.0) for _ in range(4)]
    beyond = [_rec("delegate", outcome="delegated", score=0.75) for _ in range(3)]
    rep = summarise(trivial + beyond)
    low, high = rep["buckets"][0], rep["buckets"][3]
    assert low["count"] == 4 and low["escalated"] == 0
    assert high["count"] == 3 and high["escalated"] == 3


def test_format_text_has_the_headline_lines() -> None:
    text = format_text(summarise([_rec("answer")]))
    assert "turns" in text
    assert "modes" in text
    assert "complexity" in text


def test_a_flat_estimate_is_reported_as_not_discriminating() -> None:
    """All turns in one bucket, or the same rate in every bucket, means flat."""
    records = [_rec("answer", score=0.0) for _ in range(5)]
    rep = summarise(records)
    assert rep["estimateSeparation"] == 0.0
    assert rep["estimateDiscriminates"] is False
    assert "flat" in format_text(rep)


def test_a_discriminating_estimate_is_reported() -> None:
    records = [_rec("answer", score=0.0) for _ in range(4)] + [
        _rec("delegate", outcome="delegated", score=0.75) for _ in range(4)
    ]
    rep = summarise(records)
    assert rep["estimateSeparation"] == 1.0
    assert rep["estimateDiscriminates"] is True


def test_a_cancelled_turn_does_not_count_as_an_escalation_chance() -> None:
    """A turn the caller abandoned never chose a mode; it must not dilute the rate."""
    records = [
        _rec("answer"),
        _rec("delegate", outcome="delegated"),
        _rec("unknown", outcome="cancelled"),
    ]
    rep = summarise(records)
    assert rep["considered"] == 2
    assert rep["escalationRate"] == 0.5
    assert rep["byOutcome"]["cancelled"] == 1
