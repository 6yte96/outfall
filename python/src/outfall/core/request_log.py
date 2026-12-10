"""Port of `src/core/request-log.ts` — append-only batched JSONL usage log."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal


@dataclass
class RequestLogEntry:
    ts: str
    #: `worker` and `remote` are model calls; `request` is one finished turn,
    #: written once by the router whatever path it took. Without it the log can
    #: only answer "how many calls", which is not the number a person means when
    #: they ask how much they used the thing.
    kind: Literal["worker", "remote", "request"]
    tokens_in: int = 0
    tokens_out: int = 0
    cost: float = 0.0
    latency_ms: int = 0
    ok: bool = True
    provider: str | None = None
    model: str | None = None
    error: str | None = None
    #: The route a finished turn took: worker, tool, private, helped, delegated,
    #: error or cancelled. Only set on `request` rows.
    outcome: str | None = None


class RequestLog:
    """Append-only JSONL usage log. Writes are batched and never block routing."""

    def __init__(self, path: str | None) -> None:
        self._path = path
        self._buf: list[str] = []
        self._scheduled: asyncio.Task | None = None

    def record(self, entry: RequestLogEntry) -> None:
        if not self._path:
            return
        row: dict[str, Any] = {
            "ts": entry.ts,
            "kind": entry.kind,
            "provider": entry.provider,
            "model": entry.model,
            "tokensIn": entry.tokens_in,
            "tokensOut": entry.tokens_out,
            "cost": entry.cost,
            "latencyMs": entry.latency_ms,
            "ok": entry.ok,
            "error": entry.error,
        }
        if entry.outcome:
            row["outcome"] = entry.outcome
        self._buf.append(json.dumps(row))
        if self._scheduled is None or self._scheduled.done():
            with contextlib.suppress(RuntimeError):
                self._scheduled = asyncio.create_task(self._drain())

    async def _drain(self) -> None:
        await asyncio.sleep(0)
        if not self._path or not self._buf:
            return
        entries = self._buf[:]
        self._buf.clear()
        try:
            os.makedirs(os.path.dirname(os.path.expanduser(self._path)), exist_ok=True)
            with open(os.path.expanduser(self._path), "a", encoding="utf-8") as f:
                f.write("\n".join(entries) + "\n")
        except Exception as err:
            print(f"[outfall] request log write failed: {err}")

    async def flush(self) -> None:
        if self._scheduled is not None:
            await self._scheduled
        if self._path and self._buf:
            await self._drain()

    async def rotate(self, max_entries_hint: int = 20_000) -> None:
        if not self._path:
            return
        path = os.path.expanduser(self._path)
        if not os.path.exists(path):
            return
        try:
            with open(path, encoding="utf-8") as f:
                lines = [ln for ln in f.read().split("\n") if ln]
            if len(lines) <= max_entries_hint:
                return
            os.replace(path, f"{path}.old")
        except OSError:
            pass

    async def archive(self) -> str | None:
        """Flush, then move the log aside so a fresh one starts at zero.

        Clearing the numbers is a deliberate operator action, so the old file is
        kept, not deleted: the summary on screen resets, and the history that
        used to back it is still on disk for anyone who wants it.
        """
        await self.flush()
        if not self._path:
            return None
        path = os.path.expanduser(self._path)
        if not os.path.exists(path):
            return None
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        target = f"{path}.cleared-{stamp}"
        os.replace(path, target)
        return target

    async def close(self) -> None:
        await self.flush()


# ---------------------------------------------------------------------------
# Reading the log back — one parser for every consumer
#
# `outfall usage` (CLI) and the dashboard's Usage tab need the same numbers
# from the same file. The parser therefore lives beside the writer: this file
# is the only thing that knows how entries are shaped on disk, and a second
# parser somewhere else is a silent opponent of any writer change.


def read_entries(path: str) -> list[dict]:
    """Every usable entry from the request log, tolerant of junk lines.

    Malformed lines are skipped rather than fatal: the log is append-only, and
    a torn final line (a killed process mid-write) leaves the history intact.
    The returned shape is the log's wire spelling — `tokensIn`, not
    `tokens_in` — so CLI and HTTP consumers share it unchanged.
    """
    try:
        with open(os.path.expanduser(path), encoding="utf-8") as handle:
            raw_lines = handle.read().splitlines()
    except OSError:
        return []
    entries: list[dict] = []
    for line in raw_lines:
        if not line.strip():
            continue
        try:
            e = json.loads(line)
        except json.JSONDecodeError:
            continue
        entries.append(
            {
                "ts": e.get("ts", ""),
                "kind": e.get("kind", ""),
                "provider": e.get("provider"),
                "model": e.get("model"),
                "tokensIn": e.get("tokensIn", e.get("tokens_in", 0)),
                "tokensOut": e.get("tokensOut", e.get("tokens_out", 0)),
                "cost": e.get("cost", 0),
                "ok": e.get("ok", True),
                "outcome": e.get("outcome"),
            }
        )
    return entries


def _timestamp(value: Any) -> datetime | None:
    """An entry's UTC timestamp, or None when it is missing/unreadable."""
    text = str(value or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def within_window(entries: list[dict], hours: float | None, *, now: datetime | None = None) -> list[dict]:
    """Entries from the last `hours`, or every entry when `hours` is None/0.

    A row whose timestamp cannot be read is excluded from a window: an
    unprovable age is not evidence that it is recent. With no window it is
    kept, so old logs still sum to their old totals.
    """
    if not hours:
        return entries
    cutoff = (now or datetime.now(UTC)) - timedelta(hours=hours)
    kept: list[dict] = []
    for entry in entries:
        ts = _timestamp(entry.get("ts"))
        if ts is not None and ts >= cutoff:
            kept.append(entry)
    return kept


def summarise_usage(entries: list[dict], days: int = 14, hours: float | None = None) -> dict:
    """The analytics both views show: totals, per-provider, and the daily trend.

    Pure, so it is testable the same way the rest of `core/` is: entries in,
    numbers out. `hours` bounds everything (totals, providers, errors, trend)
    to a recent window; None keeps the lifetime view. `days` bounds the trend
    only.
    """
    entries = within_window(entries, hours)
    calls = [e for e in entries if e["kind"] in ("worker", "remote")]
    turns = [e for e in entries if e["kind"] == "request"]
    remote = [e for e in calls if e["kind"] == "remote"]
    worker = [e for e in calls if e["kind"] == "worker"]

    def total(arr: list[dict], key: str) -> float:
        return float(sum(e[key] for e in arr))

    totals = {
        # A turn is what a person means by "a request"; a delegated turn makes
        # several model calls. Logs written before turn rows existed have none,
        # so they keep their old meaning instead of reporting zero.
        "requests": len(turns) if turns else len(entries),
        "workerCalls": len(worker),
        "remoteCalls": len(remote),
        "workerTokensIn": int(total(worker, "tokensIn")),
        "workerTokensOut": int(total(worker, "tokensOut")),
        "remoteTokensIn": int(total(remote, "tokensIn")),
        "remoteTokensOut": int(total(remote, "tokensOut")),
        "workerCost": round(total(worker, "cost"), 6),
        "remoteCost": round(total(remote, "cost"), 6),
        # A client that disconnects is a cancelled turn, not a failure of the
        # gateway; counting it as an error would make aborts look like bugs.
        "errors": sum(
            1 for e in (turns or entries) if not e["ok"] and e.get("outcome") != "cancelled"
        ),
    }

    by_provider: dict[str, list[dict]] = {}
    for e in remote:
        by_provider.setdefault(e["provider"] or "unknown", []).append(e)
    providers = {
        name: {
            "calls": len(matched),
            "failed": sum(1 for e in matched if not e["ok"]),
            "tokensIn": int(total(matched, "tokensIn")),
            "tokensOut": int(total(matched, "tokensOut")),
            "cost": round(total(matched, "cost"), 6),
        }
        for name, matched in sorted(by_provider.items())
    }

    # The trend is tokens and model calls, so it is built from call rows only:
    # a turn row repeats the totals its calls already carry.
    bucket: dict[str, list[dict]] = {}
    for e in (calls or entries):
        key = (e["ts"] or "")[:10]
        bucket.setdefault(key, []).append(e)
    per_day = [
        (day, int(round(total(es, "tokensIn") + total(es, "tokensOut"))), len(es))
        for day, es in sorted(bucket.items())[-days:]
    ]
    peak = max(tokens for _, tokens, _ in per_day) if per_day else 0
    trend = [
        {
            "day": day,
            "tokens": tokens,
            "calls": calls,
            "share": round(tokens / peak, 4) if peak else 0.0,
        }
        for day, tokens, calls in per_day
    ]

    return {"totals": totals, "providers": providers, "trend": trend, "hours": hours or None}


def log_path_for(source_path: str | None, request_log: Any) -> str:
    """The file the log is written to — mirrors RequestLog's constructor input.

    `requestLog.enabled/path` from config wins; otherwise the log rides beside
    the config file under `<name>.requests.jsonl`, the historic default that
    keeps `outfall status`, `usage` and the dashboard in agreement without a
    config key."""
    if request_log is not None and request_log.enabled and request_log.path:
        return str(request_log.path)
    return f"{source_path}.requests.jsonl"


__all__ = ["RequestLog", "RequestLogEntry", "read_entries", "summarise_usage", "log_path_for"]
