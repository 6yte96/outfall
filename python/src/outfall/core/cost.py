"""Port of `src/core/cost-tracker.ts` — per-tier cost accounting."""

from __future__ import annotations

import time
from dataclasses import asdict, dataclass, field
from typing import Literal


@dataclass
class CallRecord:
    timestamp: str
    tier: Literal["worker", "remote"]
    tokens_in: int = 0
    tokens_out: int = 0
    cost: float = 0.0
    latency_ms: int = 0
    provider: str | None = None
    model: str | None = None


@dataclass
class TierSummary:
    calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cost: float = 0.0
    avg_latency_ms: int = 0


@dataclass
class TotalSummary:
    calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cost: float = 0.0


@dataclass
class CostSummary:
    worker: TierSummary = field(default_factory=TierSummary)
    remote: TierSummary = field(default_factory=TierSummary)
    total: TotalSummary = field(default_factory=TotalSummary)
    session_duration_ms: int = 0

    def to_dict(self) -> dict:
        """camelCase payload shape used by `cost_update` router events."""
        return {
            "worker": {
                "calls": self.worker.calls,
                "tokensIn": self.worker.tokens_in,
                "tokensOut": self.worker.tokens_out,
                "cost": self.worker.cost,
                "avgLatencyMs": self.worker.avg_latency_ms,
            },
            "remote": {
                "calls": self.remote.calls,
                "tokensIn": self.remote.tokens_in,
                "tokensOut": self.remote.tokens_out,
                "cost": self.remote.cost,
                "avgLatencyMs": self.remote.avg_latency_ms,
            },
            "total": {
                "calls": self.total.calls,
                "tokensIn": self.total.tokens_in,
                "tokensOut": self.total.tokens_out,
                "cost": self.total.cost,
            },
            "sessionDurationMs": self.session_duration_ms,
        }


class CostTracker:
    def __init__(self) -> None:
        self._calls: list[CallRecord] = []
        self._start = time.time()

    def record(self, call: CallRecord) -> None:
        self._calls.append(call)

    def reset(self) -> None:
        """Drop the in-memory calls and restart the session clock.

        Used only when the operator clears the usage history: the durable log is
        archived, so the session view must start from the same zero or the two
        numbers disagree again.
        """
        self._calls.clear()
        self._start = time.time()

    def count(self) -> int:
        """Number of calls recorded so far — a cursor for per-turn slicing."""
        return len(self._calls)

    def since(self, index: int) -> list[CallRecord]:
        """Calls recorded after `index`, for per-turn attribution."""
        return self._calls[index:]

    def summary(self) -> CostSummary:
        worker = [c for c in self._calls if c.tier == "worker"]
        remote = [c for c in self._calls if c.tier == "remote"]

        def tier(records: list[CallRecord]) -> TierSummary:
            if not records:
                return TierSummary()
            return TierSummary(
                calls=len(records),
                tokens_in=sum(c.tokens_in for c in records),
                tokens_out=sum(c.tokens_out for c in records),
                cost=sum(c.cost for c in records),
                avg_latency_ms=round(sum(c.latency_ms for c in records) / len(records)),
            )

        return CostSummary(
            worker=tier(worker),
            remote=tier(remote),
            total=TotalSummary(
                calls=len(self._calls),
                tokens_in=sum(c.tokens_in for c in self._calls),
                tokens_out=sum(c.tokens_out for c in self._calls),
                cost=sum(c.cost for c in self._calls),
            ),
            session_duration_ms=round((time.time() - self._start) * 1000),
        )

    def to_dict(self) -> dict:
        """camelCase payload shape used by `cost_update` router events."""
        return self.summary().to_dict()

    def breakdown(self) -> str:
        s = self.summary()
        return "\n".join(
            [
                "═══════════════════════════════════════",
                "         COST BREAKDOWN",
                "═══════════════════════════════════════",
                "",
                "  WORKER (local)",
                f"    Calls:     {s.worker.calls}",
                f"    Cost:      ${s.worker.cost:.6f}",
                f"    Avg:       {s.worker.avg_latency_ms}ms",
                "",
                "  REMOTE (frontier)",
                f"    Calls:     {s.remote.calls}",
                f"    Cost:      ${s.remote.cost:.6f}",
                f"    Avg:       {s.remote.avg_latency_ms}ms",
                "",
                "  ─────────────────────────────────────",
                "  TOTAL",
                f"    Calls:     {s.total.calls}",
                f"    Cost:      ${s.total.cost:.6f}",
                f"    Session:   {s.session_duration_ms / 1000:.0f}s",
                "",
            ]
        )

    def records(self) -> list[dict]:
        return [asdict(c) for c in self._calls]


__all__ = ["CallRecord", "CostSummary", "CostTracker", "TierSummary", "TotalSummary"]
