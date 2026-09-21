"""M7 tests: CostTracker + RequestLog."""

from __future__ import annotations

import asyncio
import json

from alone_router.core.cost import CallRecord, CostTracker
from alone_router.core.request_log import RequestLog, RequestLogEntry


def test_cost_summary_breakdown() -> None:
    t = CostTracker()
    t.record(CallRecord(timestamp="t", tier="worker", tokens_in=10, tokens_out=20, cost=0, latency_ms=100))
    t.record(CallRecord(timestamp="t", tier="remote", tokens_in=100, tokens_out=200, cost=0.5, latency_ms=500))
    t.record(CallRecord(timestamp="t", tier="remote", tokens_in=50, tokens_out=50, cost=0.25, latency_ms=300))
    s = t.summary()
    assert s.worker.calls == 1
    assert s.worker.cost == 0
    assert s.remote.calls == 2
    assert s.remote.tokens_in == 150
    assert s.remote.tokens_out == 250
    assert s.remote.cost == 0.75
    assert s.remote.avg_latency_ms == 400
    assert s.total.calls == 3
    assert s.session_duration_ms >= 0
    assert "COST BREAKDOWN" in t.breakdown()
    assert "$0.750000" in t.breakdown()


def test_cost_empty_summary() -> None:
    s = CostTracker().summary()
    assert s.worker.calls == 0
    assert s.remote.avg_latency_ms == 0
    assert s.total.cost == 0


async def test_request_log_batched_append(tmp_path) -> None:
    path = tmp_path / "requests.jsonl"
    log = RequestLog(str(path))
    for i in range(3):
        log.record(RequestLogEntry(ts=f"t{i}", kind="worker", tokens_in=1, tokens_out=2, cost=0, latency_ms=1, ok=True))
    await log.flush()
    await log.close()
    lines = path.read_text().strip().split("\n")
    assert len(lines) == 3
    entry = json.loads(lines[0])
    assert entry["kind"] == "worker"
    assert entry["tokensIn"] == 1


async def test_request_log_disabled_without_path() -> None:
    log = RequestLog(None)
    log.record(RequestLogEntry(ts="t", kind="remote", tokens_in=1, tokens_out=1, cost=0.1, latency_ms=1, ok=True))
    await log.flush()
    await log.close()


async def test_request_log_rotate(tmp_path) -> None:
    path = tmp_path / "requests.jsonl"
    path.write_text("\n".join(json.dumps({"n": i}) for i in range(30)) + "\n")
    log = RequestLog(str(path))
    await log.rotate(max_entries_hint=20)
    await log.close()
    assert (tmp_path / "requests.jsonl.old").exists()
    assert not path.exists()


async def test_request_log_does_not_rotate_below_hint(tmp_path) -> None:
    path = tmp_path / "requests.jsonl"
    path.write_text("\n".join(json.dumps({"n": i}) for i in range(5)) + "\n")
    log = RequestLog(str(path))
    await log.rotate(max_entries_hint=20)
    await log.close()
    assert path.exists()
    assert not (tmp_path / "requests.jsonl.old").exists()


def test_request_log_record_outside_loop_no_crash(tmp_path) -> None:
    """record() used without a running loop must not raise (schema parity)."""
    log = RequestLog(str(tmp_path / "requests.jsonl"))
    loop = asyncio.new_event_loop()
    try:
        loop.run_until_complete(log.flush())
    finally:
        loop.close()
