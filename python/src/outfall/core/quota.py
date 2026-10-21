"""Port of `src/core/quota.ts` — per-provider token budgets with reset windows.

Windows align to absolute time slots (five-hour epochs, calendar days, calendar
months) — not per-process timers. State is persisted atomically so quotas
survive restarts.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime, tzinfo
from pathlib import Path

from outfall.contracts import ProviderQuota

from .secure_io import write_private

HOUR = 3600 * 1000
DAY = 24 * HOUR
WINDOW_5H = 5 * HOUR

_RESET_RE = re.compile(r"^(\d{1,2}):(\d{2})$")


@dataclass
class QuotaState:
    provider: str
    window: str
    limit: int
    used: int
    remaining: int
    exhausted: bool
    percent_used: int
    resets_at: str

    def to_dict(self) -> dict:
        """camelCase payload shape used by `quota_skip` router events."""
        return {
            "provider": self.provider,
            "window": self.window,
            "limit": self.limit,
            "used": self.used,
            "remaining": self.remaining,
            "exhausted": self.exhausted,
            "percentUsed": self.percent_used,
            "resetsAt": self.resets_at,
        }


@dataclass
class QuotaReservation:
    """A hold placed before an outbound call, settled after it.

    The check in `state()` and the `record()` after the response are seconds
    apart. Five parallel harness requests against room for one all passed the
    check and all called the provider. `reserve()` is synchronous, so on the
    single event loop check-and-hold cannot interleave.
    """

    provider: str
    tokens: int
    start_at: int
    tracked: bool = True
    settled: bool = False


@dataclass
class StoredWindow:
    start_at: int
    used: int


@dataclass
class QuotaStore:
    providers: dict[str, StoredWindow] = field(default_factory=dict)


def _parse_reset_time(t: str) -> tuple[int, int]:
    m = _RESET_RE.match(t.strip())
    if not m:
        return (0, 0)
    return (int(m.group(1)) % 24, int(m.group(2)) % 60)


def _clock_tz() -> tzinfo:
    return datetime.now().astimezone().tzinfo or UTC


def _local_dt(now_ms: int) -> datetime:
    return datetime.fromtimestamp(now_ms / 1000, tz=_clock_tz())


def _window_start_daily(now: int, reset_time: str) -> int:
    hours, minutes = _parse_reset_time(reset_time)
    d = _local_dt(now).replace(hour=hours, minute=minutes, second=0, microsecond=0)
    candidate = int(d.timestamp()) * 1000
    return candidate if candidate <= now else candidate - DAY


def _window_start_monthly(now: int, reset_time: str) -> int:
    hours, minutes = _parse_reset_time(reset_time)
    d = _local_dt(now).replace(day=1, hour=hours, minute=minutes, second=0, microsecond=0)
    return int(d.timestamp()) * 1000


def window_start(q: ProviderQuota, now: int) -> int:
    if q.window == "5h":
        return (now // WINDOW_5H) * WINDOW_5H
    if q.window == "monthly":
        return _window_start_monthly(now, q.reset_time or "00:00")
    return _window_start_daily(now, q.reset_time or "00:00")


def next_reset(q: ProviderQuota, now: int) -> int:
    if q.window == "5h":
        return ((now // WINDOW_5H) + 1) * WINDOW_5H
    if q.window == "monthly":
        start = _window_start_monthly(now, q.reset_time or "00:00")
        d = _local_dt(start)
        month = d.month + 1 if d.month < 12 else 1
        year = d.year if d.month < 12 else d.year + 1
        nxt = datetime(year, month, d.day, d.hour, d.minute, tzinfo=d.tzinfo)
        return int(nxt.timestamp()) * 1000
    return _window_start_daily(now, q.reset_time or "00:00") + DAY


class QuotaTracker:
    def __init__(self, store_path: str, quotas: dict[str, ProviderQuota]) -> None:
        self._path = store_path
        self._configured: dict[str, ProviderQuota] = {}
        self.set_quotas(quotas)
        self._store: QuotaStore = QuotaStore()
        self._dirty = False
        self._saving: asyncio.Task | None = None
        self._persist_lock = asyncio.Lock()

    @staticmethod
    async def load(store_path: str, quotas: dict[str, ProviderQuota]) -> QuotaTracker:
        tracker = QuotaTracker(store_path, quotas)
        await tracker._load()
        return tracker

    async def _load(self) -> None:
        path = Path(os.path.expanduser(self._path))
        if not path.exists():
            return
        try:
            parsed = json.loads(path.read_text(encoding="utf-8"))
            for provider, w in (parsed.get("providers") or {}).items():
                if isinstance(w, dict):
                    start = w.get("start_at", w.get("startAt"))
                    used = w.get("used")
                    if isinstance(start, (int, float)) and isinstance(used, (int, float)):
                        self._store.providers[provider] = StoredWindow(start_at=int(start), used=int(used))
        except Exception:
            pass  # corrupt store: start fresh

    def _window(self, provider: str) -> StoredWindow | None:
        q = self._configured.get(provider)
        if not q:
            return None
        now = int(time.time() * 1000)
        start = window_start(q, now)
        stored = self._store.providers.get(provider)
        if not stored or stored.start_at < start:
            self._store.providers[provider] = StoredWindow(start_at=start, used=0)
        return self._store.providers[provider]

    def state(self, provider: str) -> QuotaState | None:
        q = self._configured.get(provider)
        if not q:
            return None
        w = self._window(provider)
        if w is None:
            return None
        now = int(time.time() * 1000)
        limit = q.token_limit
        used = min(w.used, limit)
        return QuotaState(
            provider=provider,
            window=q.window,
            limit=limit,
            used=used,
            remaining=max(0, limit - used),
            exhausted=used >= limit,
            percent_used=round((used / limit) * 100) if limit else 0,
            resets_at=datetime.fromtimestamp(next_reset(q, now) / 1000, tz=UTC).isoformat().replace("+00:00", "Z"),
        )

    def set_quotas(self, quotas: dict[str, ProviderQuota]) -> None:
        self._configured.clear()
        for name, q in quotas.items():
            self._configured[name] = q if isinstance(q, ProviderQuota) else ProviderQuota.model_validate(q)

    def record(self, provider: str, tokens: int) -> None:
        if tokens <= 0:
            return
        q = self._configured.get(provider)
        if not q:
            return
        w = self._window(provider)
        if w is None:
            return
        w.used += tokens
        self._dirty = True
        self._persist_now()

    def reserve(self, provider: str, estimated: int) -> QuotaReservation | None:
        """Hold `estimated` tokens for an in-flight call.

        Returns `None` when the hold does not fit, which is the caller's signal
        to skip this target *before* the network call. A provider with no
        configured quota gets an untracked reservation so `settle()` still
        records actual usage (a no-op at the quota layer, but one code path).
        """
        tokens = max(0, int(estimated))
        q = self._configured.get(provider)
        if not q:
            return QuotaReservation(provider=provider, tokens=tokens, start_at=0, tracked=False)
        w = self._window(provider)
        if w is None:
            return QuotaReservation(provider=provider, tokens=tokens, start_at=0, tracked=False)
        if tokens and w.used + tokens > q.token_limit:
            return None
        w.used += tokens
        self._dirty = True
        self._persist_now()
        return QuotaReservation(provider=provider, tokens=tokens, start_at=w.start_at)

    def settle(self, reservation: QuotaReservation, actual: int) -> None:
        """Replace the hold with real usage; refund the difference."""
        if reservation.settled:
            return
        reservation.settled = True
        used = max(0, int(actual))
        if not reservation.tracked:
            self.record(reservation.provider, used)
            return
        w = self._window(reservation.provider)
        # The window may have rolled over while the call was in flight. The
        # hold belongs to the old window; refunding it into the new one would
        # hand the provider free tokens.
        if w is None or w.start_at != reservation.start_at:
            return
        w.used = max(0, w.used - reservation.tokens + used)
        self._dirty = True
        self._persist_now()

    def release(self, reservation: QuotaReservation) -> None:
        """Drop a hold when the call never reached the provider."""
        if reservation.settled:
            return
        reservation.settled = True
        if not reservation.tracked:
            return
        w = self._window(reservation.provider)
        if w is None or w.start_at != reservation.start_at:
            return
        w.used = max(0, w.used - reservation.tokens)
        self._dirty = True
        self._persist_now()

    def _persist_now(self) -> None:
        if self._saving is not None and not self._saving.done():
            return
        with contextlib.suppress(RuntimeError):
            self._saving = asyncio.create_task(self._persist_until_clean())

    def _snapshot_payload(self) -> str:
        return json.dumps(
            {"providers": {k: {"start_at": v.start_at, "used": v.used} for k, v in self._store.providers.items()}}
        )

    def _write_payload(self, payload: str) -> None:
        # Quota state sits beside the config and describes outbound usage.
        write_private(self._path, payload)

    async def _persist_until_clean(self) -> None:
        while True:
            async with self._persist_lock:
                if not self._dirty:
                    return
                payload = self._snapshot_payload()
                self._dirty = False
            try:
                await asyncio.to_thread(self._write_payload, payload)
            except Exception as err:
                print(f"[outfall] quota store write failed: {err}")
                return

    def states(self) -> list[QuotaState]:
        out: list[QuotaState] = []
        for provider in self._configured:
            s = self.state(provider)
            if s:
                out.append(s)
        return out

    async def flush(self) -> None:
        if self._dirty:
            self._persist_now()
        if self._saving is not None:
            with contextlib.suppress(Exception):
                await self._saving


__all__ = ["QuotaReservation", "QuotaState", "QuotaTracker", "next_reset", "window_start"]
