"""Port of `test/quota.test.ts` — quota windows + persistence."""

from __future__ import annotations

import json
import time
from datetime import UTC

from outfall.contracts import ProviderQuota
from outfall.core.quota import QuotaTracker


def _q(**kw) -> ProviderQuota:
    base = {"window": "5h", "tokenLimit": 1000}
    base.update(kw)
    return ProviderQuota(**base)


async def test_resets_daily_windows_at_configured_local_time(tmp_path) -> None:
    path = tmp_path / "quota.json"
    t = await QuotaTracker.load(str(path), {"glm": _q(window="daily", tokenLimit=1000, resetTime="00:00")})
    t.record("glm", 600)
    s = t.state("glm")
    assert s is not None
    assert s.used == 600
    assert s.remaining == 400
    assert s.exhausted is False
    assert s.percent_used == 60

    t.record("glm", 500)
    s = t.state("glm")
    assert s.exhausted is True
    assert s.remaining == 0
    assert len(t.states()) == 1

    stale = {"providers": {"glm": {"startAt": int(time.time() * 1000) - 2 * 24 * 3600 * 1000, "used": 9000}}}
    path.write_text(json.dumps(stale))
    t2 = await QuotaTracker.load(str(path), {"glm": _q(window="daily", tokenLimit=1000, resetTime="00:00")})
    assert t2.state("glm").used == 0
    assert t2.state("glm").exhausted is False
    assert t2.state("glm").resets_at != ""


async def test_groups_5h_windows_into_fixed_epochs(tmp_path) -> None:
    t = await QuotaTracker.load(str(tmp_path / "quota.json"), {"mm": _q(window="5h", tokenLimit=500)})
    t.record("mm", 500)
    assert t.state("mm").exhausted is True
    now_ms = int(time.time() * 1000)
    epoch = (now_ms // (5 * 3600 * 1000)) * (5 * 3600 * 1000)
    from datetime import datetime

    expected = datetime.fromtimestamp((epoch + 5 * 3600 * 1000) / 1000, tz=UTC).isoformat().replace("+00:00", "Z")
    assert t.state("mm").resets_at == expected


async def test_persists_usage_across_instances(tmp_path) -> None:
    path = tmp_path / "quota.json"
    t = await QuotaTracker.load(str(path), {"op": _q(window="5h", tokenLimit=1000)})
    t.record("op", 300)
    await t.flush()

    raw = json.loads(path.read_text())
    assert raw["providers"]["op"]["used"] == 300

    t2 = await QuotaTracker.load(str(path), {"op": _q(window="5h", tokenLimit=1000)})
    assert t2.state("op").used == 300


async def test_ignores_unconfigured_providers_and_survives_corrupt_store(tmp_path) -> None:
    path = tmp_path / "quota.json"
    path.write_text("not json{")
    t = await QuotaTracker.load(str(path), {})
    t.record("ghost", 500)
    assert t.state("ghost") is None
    assert t.states() == []
    assert t.state("ghost") is None or t.state("ghost").exhausted is False


async def test_monthly_window(tmp_path) -> None:
    t = await QuotaTracker.load(str(tmp_path / "quota.json"), {"m": _q(window="monthly", tokenLimit=100)})
    t.record("m", 40)
    assert t.state("m").used == 40
    assert t.state("m").remaining == 60


async def test_reserve_holds_tokens_and_settle_refunds_the_difference(tmp_path) -> None:
    """Check-and-reserve is one synchronous step, so parallel calls cannot
    both pass a check that has room for one."""
    t = await QuotaTracker.load(str(tmp_path / "quota.json"), {"glm": _q(tokenLimit=1000)})
    first = t.reserve("glm", 800)
    assert first is not None
    assert t.state("glm").used == 800
    assert t.reserve("glm", 300) is None

    t.settle(first, 100)
    assert t.state("glm").used == 100

    second = t.reserve("glm", 900)
    assert second is not None
    t.release(second)
    assert t.state("glm").used == 100


async def test_settle_and_release_are_idempotent(tmp_path) -> None:
    t = await QuotaTracker.load(str(tmp_path / "quota.json"), {"glm": _q(tokenLimit=1000)})
    r = t.reserve("glm", 500)
    assert r is not None
    t.settle(r, 200)
    t.settle(r, 999)  # second settle is a no-op
    t.release(r)  # releasing a settled hold must not refund
    assert t.state("glm").used == 200


async def test_reserve_without_a_configured_quota_is_untracked(tmp_path) -> None:
    t = await QuotaTracker.load(str(tmp_path / "quota.json"), {})
    r = t.reserve("anything", 500)
    assert r is not None and r.tracked is False
    t.settle(r, 10)
    assert t.state("anything") is None
