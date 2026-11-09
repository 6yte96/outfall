"""Port of `src/core/request-log.ts` — append-only batched JSONL usage log."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
from dataclasses import dataclass
from typing import Any, Literal


@dataclass
class RequestLogEntry:
    ts: str
    kind: Literal["worker", "remote"]
    tokens_in: int = 0
    tokens_out: int = 0
    cost: float = 0.0
    latency_ms: int = 0
    ok: bool = True
    provider: str | None = None
    model: str | None = None
    error: str | None = None


class RequestLog:
    """Append-only JSONL usage log. Writes are batched and never block routing."""

    def __init__(self, path: str | None) -> None:
        self._path = path
        self._buf: list[str] = []
        self._scheduled: asyncio.Task | None = None

    def record(self, entry: RequestLogEntry) -> None:
        if not self._path:
            return
        self._buf.append(
            json.dumps(
                {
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
            )
        )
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
            }
        )
    return entries


def summarise_usage(entries: list[dict], days: int = 14) -> dict:
    """The analytics both views show: totals, per-provider, and the daily trend.

    Pure, so it is testable the same way the rest of `core/` is: entries in,
    numbers out. `days` bounds the trend only — the totals and the provider
    table describe everything ever logged, which is what "usage to date"
    means for a single-process gateway.
    """
    remote = [e for e in entries if e["kind"] == "remote"]
    worker = [e for e in entries if e["kind"] == "worker"]

    def total(arr: list[dict], key: str) -> float:
        return float(sum(e[key] for e in arr))

    totals = {
        "requests": len(entries),
        "workerCalls": len(worker),
        "remoteCalls": len(remote),
        "workerTokensIn": int(total(worker, "tokensIn")),
        "workerTokensOut": int(total(worker, "tokensOut")),
        "remoteTokensIn": int(total(remote, "tokensIn")),
        "remoteTokensOut": int(total(remote, "tokensOut")),
        "workerCost": round(total(worker, "cost"), 6),
        "remoteCost": round(total(remote, "cost"), 6),
        "errors": sum(1 for e in entries if not e["ok"]),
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

    bucket: dict[str, list[dict]] = {}
    for e in entries:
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

    return {"totals": totals, "providers": providers, "trend": trend}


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
