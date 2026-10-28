"""The crossing ledger — what left, why, and when it was decided.

The privacy audit log answers *that* the gate caught something. It deliberately
keeps fingerprints instead of values, which is right for credentials and wrong
for the question this product actually has to answer:

    did anything leave this machine, exactly what, and why?

A fingerprint cannot answer that. So every remote attempt writes a **prepared**
record here before the provider is called, containing the exact sanitized
messages that are about to cross, the worker's reason, the task and crossed
character counts, and the cost arithmetic. A **result** record follows the call
with latency, tokens and the outcome.

Two records, one attempt, and the ordering is the guarantee: if the prepared
record cannot be written (permissions, disk, a path that is a directory), the
provider is never called. `CrossingLedger.write` raises rather than swallowing,
because an unrecorded crossing is the one failure this module exists to prevent.

The ledger is owner-only (`0600`) and append-only. It contains sanitized text,
not secrets the gate removed — but sanitized text can still be sensitive, so
`/api/crossings` sits behind the same auth as the rest of the control plane and
the CLI reads the same file locally. There is no off switch: `privacy.enabled`
turns off redaction, not the record of what crossed.
"""

from __future__ import annotations

import asyncio
import json
import os
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from outfall.core.secure_io import SECRET_FILE_MODE

EntryKind = Literal["delegation", "ask"]
Event = Literal["prepared", "result"]


class CrossingLogError(RuntimeError):
    """The ledger could not be written. The caller must not cross."""


def _utc_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def tokens_for(chars: int) -> int:
    """Chars→tokens at the usual ~4 chars/token heuristic, with 0 for empty."""
    return max(0, chars // 4)


def cost_estimate(
    pricing: tuple[float, float] | None,
    input_tokens: int,
    output_tokens: int,
) -> float | None:
    """Dollar estimate for one call, or None when pricing is not configured."""
    if pricing is None:
        return None
    price_in, price_out = pricing
    return round(
        input_tokens / 1_000_000 * price_in + output_tokens / 1_000_000 * price_out,
        8,
    )


def kept_fraction(task_chars: int, crossed_chars: int) -> float:
    """Share of the task that stayed on the machine, clamped to [0, 1].

    A crossing with no task text (a harness turn with only system messages) has
    nothing to keep, so it reports 1.0 when nothing crossed and 0.0 when
    something did.
    """
    if task_chars <= 0:
        return 1.0 if crossed_chars <= 0 else 0.0
    return max(0.0, min(1.0, 1.0 - crossed_chars / task_chars))


@dataclass
class CrossingRecord:
    """One ledger line. `event` says whether it precedes or follows the call."""

    event: Event
    task_id: str
    kind: EntryKind
    attempt: int
    provider: str
    model: str
    reason: str
    task_chars: int
    crossed_chars: int
    payload_chars: int
    kept: float
    tokens_crossed: int
    tokens_full: int
    max_output_tokens: int
    private: bool = False
    payload: list[dict[str, Any]] = field(default_factory=list)
    cost_crossed: float | None = None
    cost_full: float | None = None
    timestamp: str = field(default_factory=_utc_now)
    # Result-only fields.
    ok: bool | None = None
    latency_ms: int | None = None
    elapsed_ms: int | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    cost: float | None = None
    error: str | None = None
    fallback_from: str | None = None

    @classmethod
    def prepared(
        cls,
        *,
        task_id: str,
        kind: EntryKind,
        attempt: int,
        provider: str,
        model: str,
        reason: str,
        task_chars: int,
        crossed_chars: int,
        payload: list[dict[str, Any]],
        max_output_tokens: int,
        pricing: tuple[float, float] | None,
        private: bool = False,
        fallback_from: str | None = None,
    ) -> CrossingRecord:
        payload_chars = 0
        for m in payload:
            content = m.get("content")
            if isinstance(content, str):
                payload_chars += len(content)
        # The system prompt and format instruction travel with the handover, so
        # a full-send comparison has to carry the same overhead. Comparing
        # `task_chars` against the payload without it understates what a
        # wholesale upload would have cost and flatters the saving.
        overhead = max(0, payload_chars - crossed_chars)
        tokens_crossed = tokens_for(payload_chars)
        tokens_full = tokens_for(task_chars + overhead)
        return cls(
            event="prepared",
            task_id=task_id,
            kind=kind,
            attempt=attempt,
            provider=provider,
            model=model,
            reason=reason,
            task_chars=task_chars,
            crossed_chars=crossed_chars,
            payload_chars=payload_chars,
            kept=kept_fraction(task_chars, crossed_chars),
            tokens_crossed=tokens_crossed,
            tokens_full=tokens_full,
            max_output_tokens=max_output_tokens,
            private=private,
            payload=payload,
            cost_crossed=cost_estimate(pricing, tokens_crossed, max_output_tokens),
            cost_full=cost_estimate(pricing, tokens_full, max_output_tokens),
            fallback_from=fallback_from,
        )

    def result(
        self,
        *,
        ok: bool,
        latency_ms: int | None = None,
        elapsed_ms: int | None = None,
        tokens_in: int | None = None,
        tokens_out: int | None = None,
        cost: float | None = None,
        error: str | None = None,
    ) -> CrossingRecord:
        """The result line for this prepared attempt, same identity fields."""
        return CrossingRecord(
            event="result",
            task_id=self.task_id,
            kind=self.kind,
            attempt=self.attempt,
            provider=self.provider,
            model=self.model,
            reason=self.reason,
            task_chars=self.task_chars,
            crossed_chars=self.crossed_chars,
            payload_chars=self.payload_chars,
            kept=self.kept,
            tokens_crossed=self.tokens_crossed,
            tokens_full=self.tokens_full,
            max_output_tokens=self.max_output_tokens,
            private=self.private,
            cost_crossed=self.cost_crossed,
            cost_full=self.cost_full,
            ok=ok,
            latency_ms=latency_ms,
            elapsed_ms=elapsed_ms,
            tokens_in=tokens_in,
            tokens_out=tokens_out,
            cost=cost,
            error=error,
            fallback_from=self.fallback_from,
        )

    def to_dict(self, *, include_payload: bool = True) -> dict[str, Any]:
        data: dict[str, Any] = {
            "timestamp": self.timestamp,
            "event": self.event,
            "taskId": self.task_id,
            "kind": self.kind,
            "attempt": self.attempt,
            "provider": self.provider,
            "model": self.model,
            "reason": self.reason,
            "taskChars": self.task_chars,
            "crossedChars": self.crossed_chars,
            "payloadChars": self.payload_chars,
            "keptFraction": round(self.kept, 6),
            "tokensCrossed": self.tokens_crossed,
            "tokensFull": self.tokens_full,
            "maxOutputTokens": self.max_output_tokens,
            "private": self.private,
            "costCrossed": self.cost_crossed,
            "costFull": self.cost_full,
        }
        if self.ok is not None:
            data["ok"] = self.ok
        if self.latency_ms is not None:
            data["latencyMs"] = self.latency_ms
        if self.elapsed_ms is not None:
            data["elapsedMs"] = self.elapsed_ms
        if self.tokens_in is not None:
            data["tokensIn"] = self.tokens_in
        if self.tokens_out is not None:
            data["tokensOut"] = self.tokens_out
        if self.cost is not None:
            data["cost"] = self.cost
        if self.error:
            data["error"] = self.error
        if self.fallback_from:
            data["fallbackFrom"] = self.fallback_from
        if include_payload:
            data["payload"] = self.payload
        return data


class CrossingLedger:
    """Append-only JSONL ledger with fail-closed writes."""

    def __init__(self, path: str | None) -> None:
        self._path = path

    @property
    def path(self) -> str | None:
        return self._path

    @property
    def enabled(self) -> bool:
        return bool(self._path)

    async def write(self, record: CrossingRecord) -> None:
        """Append one record and fsync it. Raises `CrossingLogError` on failure."""
        if not self._path:
            raise CrossingLogError("no crossing log path is configured")
        await asyncio.to_thread(self._write_sync, record)

    def _write_sync(self, record: CrossingRecord) -> None:
        path = Path(os.path.expanduser(str(self._path)))
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            existed = path.exists()
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, SECRET_FILE_MODE)
            with os.fdopen(fd, "a", encoding="utf-8") as f:
                if not existed:
                    os.chmod(path, SECRET_FILE_MODE)
                f.write(json.dumps(record.to_dict(), ensure_ascii=False) + "\n")
                f.flush()
                os.fsync(f.fileno())
        except Exception as err:  # noqa: BLE001 — every failure must become a refusal
            raise CrossingLogError(f"crossing ledger write failed at {path}: {err}") from err


def read_crossings(
    path: str | None,
    limit: int = 100,
    *,
    task_id: str | None = None,
    include_payload: bool = True,
) -> list[dict[str, Any]]:
    """The most recent ledger records, oldest first.

    Malformed lines are skipped rather than failing the read: a torn final line
    from a crash is exactly the record a human will want to look at, and the
    rest of the ledger should still be readable.
    """
    if not path:
        return []
    p = Path(os.path.expanduser(str(path)))
    if not p.exists():
        return []
    keep = max(1, min(int(limit), 500))
    # With a task filter, scan more than `limit` lines so the filter can still
    # find a full page. Without one, the tail is the page.
    window = max(keep, keep * 20) if task_id else keep
    try:
        with p.open("r", encoding="utf-8", errors="replace") as f:
            lines = deque(f, maxlen=window)
    except OSError:
        return []
    out: list[dict[str, Any]] = []
    for line in lines:
        try:
            record = json.loads(line)
        except (json.JSONDecodeError, TypeError):
            continue
        if not isinstance(record, dict):
            continue
        if task_id and record.get("taskId") != task_id:
            continue
        if not include_payload:
            record.pop("payload", None)
        out.append(record)
    return out[-keep:]


def summarise_crossings(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Counts a human can read off the top of the ledger view."""
    prepared = [r for r in records if r.get("event") == "prepared"]
    results = [r for r in records if r.get("event") == "result"]
    crossed = [r for r in results if r.get("ok") is True]
    failed = [r for r in results if r.get("ok") is False]
    return {
        "records": len(records),
        "prepared": len(prepared),
        "results": len(results),
        "crossings": len(crossed),
        "failed": len(failed),
        "payloadChars": sum(int(r.get("payloadChars") or 0) for r in prepared),
        "taskChars": sum(int(r.get("taskChars") or 0) for r in prepared),
    }


__all__ = [
    "CrossingLedger",
    "CrossingLogError",
    "CrossingRecord",
    "EntryKind",
    "cost_estimate",
    "kept_fraction",
    "read_crossings",
    "summarise_crossings",
    "tokens_for",
]
