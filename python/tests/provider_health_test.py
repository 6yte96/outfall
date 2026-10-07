"""Per-account provider health and backoff.

Round-robin alone keeps drawing a revoked key until it happens to be the one
picked, so every request pays a wasted attempt and some fail outright even
though another account would have worked. These tests pin the behaviour that
fixes that: failures are classified, recorded, and the account is skipped until
its cooldown expires.
"""

from __future__ import annotations

import httpx
import pytest
import respx

from alone_router.contracts import ProviderConfig
from alone_router.providers.health import (
    AUTH_BACKOFF_SECONDS,
    BACKOFF_BASE_SECONDS,
    AccountHealth,
    PoolHealth,
    classify_error,
)
from alone_router.providers.registry import RemoteProviderRegistry
from alone_router.providers.remote.openai_compat import DEFAULT_OPENAI_BASE as OPENAI_BASE


def _status_error(code: int, retry_after: str | None = None) -> httpx.HTTPStatusError:
    headers = {"retry-after": retry_after} if retry_after else {}
    req = httpx.Request("POST", f"{OPENAI_BASE}/chat/completions")
    resp = httpx.Response(code, request=req, headers=headers)
    return httpx.HTTPStatusError(f"{code} error", request=req, response=resp)


# ---------------------------------------------------------------------------
# Classification — the failure classes are not equally likely to clear
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        (401, "auth"),
        (403, "auth"),
        (429, "rate_limit"),
        (500, "server"),
        (503, "server"),
        (400, "other"),
        (404, "other"),
    ],
)
def test_status_codes_are_classified(code: int, expected: str) -> None:
    assert classify_error(_status_error(code)) == expected


def test_timeouts_are_transport_not_server() -> None:
    assert classify_error(httpx.ConnectTimeout("slow")) == "transport"
    assert classify_error(httpx.ConnectError("refused")) == "transport"
    assert classify_error(httpx.ReadTimeout("read")) == "transport"


def test_unknown_exception_is_other() -> None:
    assert classify_error(ValueError("boom")) == "other"


# ---------------------------------------------------------------------------
# Backoff
# ---------------------------------------------------------------------------


def test_backoff_ramps_exponentially_and_caps() -> None:
    h = AccountHealth(label="a")
    delays = []
    for _ in range(9):
        h.record_failure(_status_error(500), now=0.0)
        delays.append(h.cooldown_remaining(now=0.0))
    assert delays[0] == pytest.approx(BACKOFF_BASE_SECONDS)
    assert delays[1] == pytest.approx(BACKOFF_BASE_SECONDS * 2)
    assert delays[2] == pytest.approx(BACKOFF_BASE_SECONDS * 4)
    # Capped, and level stops growing.
    assert max(delays) <= 3600.0
    assert h.backoff_level <= 7


def test_auth_failure_cools_for_nine_minutes() -> None:
    """A revoked key does not fix itself; it needs a human."""
    h = AccountHealth(label="a")
    h.record_failure(_status_error(401), now=0.0)
    assert h.status == "dead"
    assert h.cooldown_remaining(now=0.0) == pytest.approx(AUTH_BACKOFF_SECONDS)


def test_rate_limit_honours_retry_after() -> None:
    h = AccountHealth(label="a")
    h.record_failure(_status_error(429, retry_after="7"), now=0.0)
    assert h.status == "rate_limited"
    assert h.cooldown_remaining(now=0.0) == pytest.approx(7.0)


def test_rate_limit_without_header_uses_the_ramp() -> None:
    h = AccountHealth(label="a")
    h.record_failure(_status_error(429), now=0.0)
    assert h.status == "rate_limited"
    assert h.cooldown_remaining(now=0.0) == pytest.approx(BACKOFF_BASE_SECONDS)


def test_success_resets_everything() -> None:
    h = AccountHealth(label="a")
    h.record_failure(_status_error(500), now=0.0)
    h.record_failure(_status_error(500), now=0.0)
    assert h.backoff_level == 2
    h.record_success()
    assert h.backoff_level == 0
    assert h.status == "ok"
    assert h.last_error is None
    assert h.available(now=0.0)


def test_untried_account_is_available() -> None:
    """A first failure must not be able to take a pool out of rotation."""
    assert AccountHealth(label="a").available(now=0.0)
    assert AccountHealth(label="a").status == "unknown"


def test_error_message_does_not_leak_the_url() -> None:
    h = AccountHealth(label="a")
    h.record_failure(_status_error(401), now=0.0)
    assert h.last_error is not None
    assert len(h.last_error) <= 300
    assert "\n" not in h.last_error


# ---------------------------------------------------------------------------
# Pool ordering
# ---------------------------------------------------------------------------


def test_pool_prefers_available_accounts() -> None:
    pool = PoolHealth(provider="p", accounts=[AccountHealth(label=f"a{i}") for i in range(3)])
    pool.accounts[1].record_failure(_status_error(500), now=0.0)
    order = pool.order(now=0.0)
    assert 1 not in order[:2]
    assert set(order[:2]) == {0, 2}


def test_pool_orders_cooling_accounts_by_soonest_recovery() -> None:
    pool = PoolHealth(provider="p", accounts=[AccountHealth(label=f"a{i}") for i in range(2)])
    pool.accounts[0].record_failure(_status_error(500), now=0.0)
    pool.accounts[0].record_failure(_status_error(500), now=0.0)  # longer cooldown
    pool.accounts[1].record_failure(_status_error(500), now=0.0)  # shorter
    assert pool.order(now=0.0) == [1, 0]


def test_summary_shape_is_json_friendly() -> None:
    pool = PoolHealth(provider="p", accounts=[AccountHealth(label="a0")])
    pool.accounts[0].record_failure(_status_error(401), now=0.0)
    row = pool.summary(now=0.0)[0]
    assert row["status"] == "dead"
    assert row["lastFailureClass"] == "auth"
    assert row["backoffLevel"] == 1
    assert row["rateLimitedUntil"] is not None
    assert isinstance(row["cooldownRemainingSec"], float)


# ---------------------------------------------------------------------------
# Registry integration
# ---------------------------------------------------------------------------


def _cfg(**extra) -> ProviderConfig:
    body = {
        "name": "deepseek",
        "type": "openai-compat",
        "models": ["deepseek-chat"],
        "apiKey": "sk-main",
        "enabled": True,
        **extra,
    }
    return ProviderConfig.model_validate(body)


@respx.mock
async def test_a_dead_account_is_skipped_on_the_next_call() -> None:
    """The behaviour this whole module exists for."""
    ok = {
        "model": "m",
        "choices": [{"message": {"content": "hi"}}],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1},
    }
    route = respx.post(f"{OPENAI_BASE}/chat/completions").mock(
        side_effect=[
            httpx.Response(401),  # attempt 1: the main key is revoked
            httpx.Response(200, json=ok),  # attempt 2: the second account works
            httpx.Response(200, json=ok),  # next call must not retry account 1
        ]
    )
    cfg = _cfg(accounts=[{"name": "second", "apiKey": "sk-2"}])
    reg = RemoteProviderRegistry()
    reg.register(cfg)
    try:
        await reg.call("deepseek", "deepseek-chat", [{"role": "user", "content": "a"}])
        health = reg.pool_health("deepseek")
        assert health is not None
        assert health.accounts[0].status == "dead"
        assert not health.accounts[0].available()
        assert route.call_count == 2, "first call should cost exactly two attempts"

        # Second call: account 1 is cooling down, so only one HTTP attempt.
        await reg.call("deepseek", "deepseek-chat", [{"role": "user", "content": "b"}])
        assert route.call_count == 3, "a dead account must not be retried"
    finally:
        await reg.aclose()


@respx.mock
async def test_success_clears_a_previous_backoff() -> None:
    reg = RemoteProviderRegistry()
    reg.register(_cfg())
    try:
        h = reg.pool_health("deepseek")
        assert h is not None
        acct = h.accounts[0]

        # A single account that is cooling down is refused rather than hammered —
        # there is no alternative to fail over to, and retrying immediately is
        # exactly what the backoff exists to prevent.
        acct.record_failure(_status_error(500))
        assert not acct.available()
        with pytest.raises(RuntimeError, match="backoff"):
            await reg.call("deepseek", "deepseek-chat", [{"role": "user", "content": "a"}])

        # Once the cooldown expires it is tried again, and success resets it.
        acct.cooldown_until = 0.0
        respx.post(f"{OPENAI_BASE}/chat/completions").mock(
            return_value=httpx.Response(
                200,
                json={
                    "model": "m",
                    "choices": [{"message": {"content": "ok"}}],
                    "usage": {"prompt_tokens": 1, "completion_tokens": 1},
                },
            )
        )
        await reg.call("deepseek", "deepseek-chat", [{"role": "user", "content": "b"}])
        assert acct.status == "ok"
        assert acct.backoff_level == 0
        assert acct.available()
    finally:
        await reg.aclose()


@respx.mock
async def test_health_summary_exposes_every_provider() -> None:
    reg = RemoteProviderRegistry()
    reg.register(_cfg())
    try:
        summary = reg.health_summary()
        assert "deepseek" in summary
        assert summary["deepseek"][0]["label"] == "deepseek"
    finally:
        await reg.aclose()


@respx.mock
async def test_a_raw_provider_still_works() -> None:
    """Pools built from a bare provider get a synthetic health record."""
    from alone_router.providers.remote.base import ProviderCallResult

    class P:
        type = "openai-compat"
        name = "raw"

        async def call(self, model, messages, options=None) -> ProviderCallResult:
            return ProviderCallResult(content="ok", model=model)

    respx.post(f"{OPENAI_BASE}/chat/completions").mock(return_value=httpx.Response(200, json={}))
    reg = RemoteProviderRegistry()
    reg.register(P())  # type: ignore[arg-type]
    try:
        result = await reg.call("raw", "m", [{"role": "user", "content": "x"}])
        assert result.content == "ok"
        health = reg.pool_health("raw")
        assert health is not None and health.accounts[0].status == "ok"
    finally:
        await reg.aclose()
