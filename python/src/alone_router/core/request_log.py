"""Port of `src/core/request-log.ts` — append-only batched JSONL usage log."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
from dataclasses import dataclass
from typing import Literal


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
            print(f"[alone-router] request log write failed: {err}")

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


__all__ = ["RequestLog", "RequestLogEntry"]
