"""Per-account health and backoff for remote providers.

A configured provider may have several accounts (several API keys). Round-robin
alone keeps drawing a dead key until it happens to be the one picked — so one
revoked key quietly burns a share of every request's latency and, worse, makes
requests fail that would otherwise have succeeded on the next account.

Each account therefore carries:

- `status` — `unknown` (untried), `ok`, `degraded` (failing intermittently),
  `dead` (credential rejected), `rate_limited` (provider asked us to wait)
- `last_error` — the most recent message, for the dashboard
- `backoff_level` — incremented on failure, reset on success
- `cooldown_until` — epoch seconds; the account is skipped until then

Backoff is `base * 2^level`, capped. Failure classes get different treatment,
because they are not equally likely to clear:

| class | examples | backoff |
|---|---|---|
| `auth` | 401, 403 | long — a revoked key does not fix itself; needs a human |
| `rate_limit` | 429 | honours `Retry-After` when present, else the ramp |
| `server` | 5xx | the standard ramp |
| `transport` | timeouts, DNS, connection reset | the standard ramp |
| `other` | anything else | the standard ramp |

`unknown` accounts are never skipped — a first failure must not take a pool out
of rotation before it has been tried.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Literal

type AccountStatus = Literal["unknown", "ok", "degraded", "dead", "rate_limited"]
type FailureClass = Literal["auth", "rate_limit", "server", "transport", "other"]

# Exponential ramp, seconds. Level 5 at base 30s is ~16 min; the cap keeps a
# long-dead key from being parked forever in case someone fixes it out of band.
BACKOFF_BASE_SECONDS = 30.0
BACKOFF_MAX_SECONDS = 3600.0
BACKOFF_MAX_LEVEL = 7

# An auth failure is treated as near-terminal: hours, not minutes.
AUTH_BACKOFF_SECONDS = 900.0


def classify_error(err: BaseException) -> FailureClass:
    """Bucket a provider exception so it can be backed off appropriately."""
    status = getattr(getattr(err, "response", None), "status_code", None)
    if status is None:
        status = getattr(err, "status_code", None)
    if isinstance(status, int):
        if status in (401, 403):
            return "auth"
        if status == 429:
            return "rate_limit"
        if status >= 500:
            return "server"
        # 4xx that is not auth/rate-limit is a bad request, not a sick account.
        # Backing off would punish the account for the caller's mistake.
        return "other"
    name = type(err).__name__
    if name in ("TimeoutException", "ConnectTimeout", "ReadTimeout", "WriteTimeout", "PoolTimeout"):
        return "transport"
    if name in ("ConnectError", "ProxyError", "UnsupportedProtocol", "TransportError"):
        return "transport"
    return "other"


def _retry_after_seconds(err: BaseException) -> float | None:
    """Extract `Retry-After` from a 429, if the provider sent one."""
    response = getattr(err, "response", None)
    headers = getattr(response, "headers", None)
    if not headers:
        return None
    raw = headers.get("retry-after") or headers.get("Retry-After")
    if raw is None:
        return None
    try:
        return max(0.0, float(raw))
    except (TypeError, ValueError):
        return None


@dataclass
class AccountHealth:
    """Mutable health record for one credential."""

    label: str
    status: AccountStatus = "unknown"
    last_error: str | None = None
    last_failure_class: FailureClass | None = None
    backoff_level: int = 0
    cooldown_until: float = 0.0
    calls: int = 0
    failures: int = 0
    # Set by an explicit live test (`POST /api/providers/test`) rather than
    # inferred from a real call.
    tested_at: float | None = None

    def available(self, now: float | None = None) -> bool:
        """True unless the account is cooling down."""
        return (now if now is not None else time.time()) >= self.cooldown_until

    def cooldown_remaining(self, now: float | None = None) -> float:
        t = now if now is not None else time.time()
        return max(0.0, self.cooldown_until - t)

    def record_success(self) -> None:
        self.status = "ok"
        self.last_error = None
        self.last_failure_class = None
        self.backoff_level = 0
        self.cooldown_until = 0.0
        self.calls += 1

    def record_failure(self, err: BaseException, now: float | None = None) -> None:
        t = now if now is not None else time.time()
        klass = classify_error(err)
        self.calls += 1
        self.failures += 1
        self.last_error = _message(err)
        self.last_failure_class = klass
        self.backoff_level = min(self.backoff_level + 1, BACKOFF_MAX_LEVEL)

        if klass == "auth":
            self.status = "dead"
            delay = AUTH_BACKOFF_SECONDS
        elif klass == "rate_limit":
            self.status = "rate_limited"
            retry = _retry_after_seconds(err)
            delay = retry if retry is not None else _ramp(self.backoff_level)
        elif self.calls > 0 and self.failures / self.calls >= 0.5 and self.calls >= 2:
            self.status = "degraded"
            delay = _ramp(self.backoff_level)
        else:
            self.status = "degraded"
            delay = _ramp(self.backoff_level)
        self.cooldown_until = t + delay

    def to_dict(self, now: float | None = None) -> dict[str, Any]:
        t = now if now is not None else time.time()
        return {
            "label": self.label,
            "status": self.status,
            "lastError": self.last_error,
            "lastFailureClass": self.last_failure_class,
            "backoffLevel": self.backoff_level,
            "rateLimitedUntil": round(self.cooldown_until, 3) if self.cooldown_until > t else None,
            "cooldownRemainingSec": round(self.cooldown_remaining(t), 1),
            "calls": self.calls,
            "failures": self.failures,
            "testedAt": self.tested_at,
        }


def _ramp(level: int) -> float:
    """`base * 2^level`, capped."""
    delay: float = BACKOFF_BASE_SECONDS * (2 ** max(0, level - 1))
    return float(min(delay, BACKOFF_MAX_SECONDS))


def _message(err: BaseException) -> str:
    detail = getattr(err, "response", None)
    status = getattr(detail, "status_code", None)
    text = str(err)
    # httpx embeds the whole request line, including the URL. Keys are in
    # headers, not the URL, so this is safe — but keep the message short.
    head = text.split("\n", 1)[0]
    if status is not None and f" {status}" not in head:
        return f"HTTP {status}: {head}"[:300]
    return head[:300]


@dataclass
class PoolHealth:
    """Health for every account of one provider."""

    provider: str
    accounts: list[AccountHealth] = field(default_factory=list)

    def order(self, now: float | None = None) -> list[int]:
        """Indices to try: available accounts first, then cooling-down ones.

        The tail of the list is the cooldown ordering by soonest expiry, so when
        every account is cooling down we still pick the one least likely to fail
        rather than giving up immediately.
        """
        t = now if now is not None else time.time()
        ready = [i for i, a in enumerate(self.accounts) if a.available(t)]
        cooling = sorted(
            (i for i, a in enumerate(self.accounts) if not a.available(t)),
            key=lambda i: self.accounts[i].cooldown_remaining(t),
        )
        return ready + cooling

    def summary(self, now: float | None = None) -> list[dict[str, Any]]:
        return [a.to_dict(now) for a in self.accounts]


__all__ = [
    "AUTH_BACKOFF_SECONDS",
    "BACKOFF_BASE_SECONDS",
    "BACKOFF_MAX_LEVEL",
    "BACKOFF_MAX_SECONDS",
    "AccountHealth",
    "AccountStatus",
    "FailureClass",
    "PoolHealth",
    "classify_error",
]
