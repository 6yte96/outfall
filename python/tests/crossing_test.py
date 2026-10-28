"""The crossing ledger: arithmetic, durability and the fail-closed write."""

from __future__ import annotations

import os
import stat

import pytest

from outfall.privacy.crossing import (
    CrossingLedger,
    CrossingLogError,
    CrossingRecord,
    cost_estimate,
    kept_fraction,
    read_crossings,
    summarise_crossings,
)


def test_kept_fraction_is_the_share_that_stayed() -> None:
    assert kept_fraction(1000, 100) == 0.9
    assert kept_fraction(1000, 0) == 1.0
    assert kept_fraction(1000, 1000) == 0.0
    assert kept_fraction(0, 0) == 1.0
    assert kept_fraction(0, 10) == 0.0
    # Never outside [0, 1], even when the payload overhead exceeds the task.
    assert kept_fraction(10, 100) == 0.0


def test_prepared_and_result_share_one_identity() -> None:
    record = CrossingRecord.prepared(
        task_id="t1",
        kind="delegation",
        attempt=1,
        provider="openai",
        model="gpt",
        reason="a thin brief",
        task_chars=1000,
        crossed_chars=100,
        payload=[{"role": "user", "content": "a thin brief"}],
        max_output_tokens=512,
        pricing=(1.0, 2.0),
    )
    assert record.kept == 0.9
    assert record.tokens_crossed == len("a thin brief") // 4
    assert record.cost_crossed is not None and record.cost_full is not None
    assert record.cost_crossed < record.cost_full

    result = record.result(ok=True, latency_ms=12, tokens_in=10, tokens_out=20, cost=0.001)
    assert result.event == "result"
    assert (result.task_id, result.provider, result.model) == ("t1", "openai", "gpt")
    assert result.kept == record.kept
    assert result.latency_ms == 12


def test_cost_estimate_is_none_without_pricing() -> None:
    assert cost_estimate(None, 1000, 1000) is None
    assert cost_estimate((1.0, 2.0), 1_000_000, 0) == 1.0


@pytest.mark.asyncio
async def test_the_ledger_is_owner_only_and_readable(tmp_path) -> None:
    path = tmp_path / "crossings.jsonl"
    ledger = CrossingLedger(str(path))
    record = CrossingRecord.prepared(
        task_id="t1",
        kind="delegation",
        attempt=1,
        provider="openai",
        model="gpt",
        reason="brief",
        task_chars=100,
        crossed_chars=10,
        payload=[{"role": "user", "content": "brief"}],
        max_output_tokens=128,
        pricing=None,
    )
    await ledger.write(record)
    await ledger.write(record.result(ok=True, latency_ms=5))

    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    records = read_crossings(str(path), 10)
    assert [r["event"] for r in records] == ["prepared", "result"]
    assert records[0]["payload"][0]["content"] == "brief"
    assert summarise_crossings(records)["crossings"] == 1


@pytest.mark.asyncio
async def test_a_write_failure_raises_instead_of_dropping_the_record(tmp_path) -> None:
    blocked = tmp_path / "is-a-directory"
    blocked.mkdir()
    ledger = CrossingLedger(str(blocked))
    record = CrossingRecord.prepared(
        task_id="t1",
        kind="delegation",
        attempt=1,
        provider="openai",
        model="gpt",
        reason="brief",
        task_chars=100,
        crossed_chars=10,
        payload=[],
        max_output_tokens=128,
        pricing=None,
    )
    with pytest.raises(CrossingLogError):
        await ledger.write(record)
