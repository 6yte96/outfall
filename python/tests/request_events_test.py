"""The `request` lifecycle events — the dashboard diagram's only driver.

`chat_messages` emits a matching pair around every turn. The dashboard uses the
pair instead of a timer, so the card moves when a real request is being served
and names the route that request actually took (worker, tool relay, private, or
a delegation across the gate). These tests pin the pair and the path, including
the two shapes a regression would quietly lose: the delegated path and the turn
that never answered.
"""

from __future__ import annotations

import json

from outfall.contracts.types import RouterEvent
from outfall.core.request_log import summarise_usage, within_window
from outfall.core.router import ChatMessagesOptions, Outfall, RouterDeps

from .helpers import FakeLocal, FakeRemote


def _requests(events: list[RouterEvent]) -> list[dict]:
    return [e.data for e in events if e.type == "request"]


def _subscribe(router: Outfall) -> list[RouterEvent]:
    seen: list[RouterEvent] = []
    router.on_event(seen.append)
    return seen


async def _router(tmp_path, local=None, remotes=None) -> Outfall:  # noqa: ANN001
    return await Outfall.init(
        str(tmp_path / "config.json"),
        RouterDeps(local=local, remotes=list(remotes or [])),
    )


async def test_a_worker_turn_announces_and_closes_itself(tmp_path) -> None:  # noqa: ANN001
    router = await _router(tmp_path, FakeLocal(["Answer: hi there"]))
    seen = _subscribe(router)

    result = await router.chat_messages([{"role": "user", "content": "hello"}])

    reqs = _requests(seen)
    assert [r["phase"] for r in reqs] == ["start", "end"]
    start, end = reqs
    assert start["taskId"] == end["taskId"] == result.task_id
    assert start["turn"] == "prose"
    assert end["path"] == "worker"
    assert end["elapsedMs"] >= 0
    assert end["tokensOut"] > 0
    assert end["status"] is None


async def test_a_delegated_turn_names_the_route_it_took(tmp_path) -> None:  # noqa: ANN001
    router = await _router(
        tmp_path,
        FakeLocal(["DELEGATE write a haiku about testing"]),
        [FakeRemote("claude")],
    )
    seen = _subscribe(router)

    await router.chat_messages([{"role": "user", "content": "poem please"}])

    end = _requests(seen)[-1]
    assert end["path"] == "delegated"
    # Who answered, not just that a remote did. The provider comes from the
    # crossing record — the same record the audit log holds.
    assert end["provider"] == "claude"


async def test_a_tool_turn_is_local_and_says_so(tmp_path) -> None:  # noqa: ANN001
    router = await _router(tmp_path, FakeLocal(["Answer: done"]))
    seen = _subscribe(router)

    await router.chat_messages(
        [{"role": "user", "content": "read the file"}],
        ChatMessagesOptions(
            tools=[{"type": "function", "function": {"name": "read_file", "parameters": {}}}]
        ),
    )

    end = _requests(seen)[-1]
    assert end["turn"] == "tool"
    assert end["path"] == "tool"


async def test_a_turn_is_logged_as_one_request_not_just_calls(tmp_path) -> None:  # noqa: ANN001
    """Usage must be able to say "12 requests", not only "41 model calls".

    The turn row is written once per finished turn, whatever path it took, and
    carries the route. It is what makes the Usage tab's headline a real count
    instead of a call count wearing the word "requests".
    """
    log_path = tmp_path / "requests.jsonl"
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"requestLog": {"enabled": True, "path": str(log_path)}}))
    router = await Outfall.init(str(cfg), RouterDeps(local=FakeLocal(["Answer: hi"])))
    try:
        await router.chat_messages([{"role": "user", "content": "hello"}])
        await router.request_log.flush()
        rows = [json.loads(line) for line in log_path.read_text().splitlines()]
        kinds = [row["kind"] for row in rows]
        assert kinds.count("request") == 1
        turn = next(row for row in rows if row["kind"] == "request")
        assert turn["outcome"] == "worker"
        assert turn["ok"] is True
        summary = summarise_usage(rows)
        assert summary["totals"]["requests"] == 1
        assert summary["totals"]["workerCalls"] == 1
    finally:
        await router.stop()


async def test_a_turn_that_cannot_run_reports_error_not_worker(tmp_path) -> None:  # noqa: ANN001
    router = await _router(tmp_path)
    seen = _subscribe(router)

    await router.chat_messages([{"role": "user", "content": "hello"}])

    assert _requests(seen)[-1]["path"] == "error"


# ---------------------------------------------------------------------------
# the 24h window
# ---------------------------------------------------------------------------


def _row(ts: str, kind: str = "request", ok: bool = True, outcome: str | None = None) -> dict:
    return {
        "ts": ts,
        "kind": kind,
        "provider": "p" if kind == "remote" else None,
        "model": "m",
        "tokensIn": 1,
        "tokensOut": 1,
        "cost": 0.0,
        "ok": ok,
        "outcome": outcome,
    }


def test_a_window_keeps_only_recent_rows() -> None:
    from datetime import UTC, datetime, timedelta

    now = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    recent = (now - timedelta(hours=2)).isoformat()
    old = (now - timedelta(hours=30)).isoformat()
    rows = [_row(recent), _row(old)]

    assert within_window(rows, 24, now=now) == [rows[0]]
    assert within_window(rows, None, now=now) == rows
    assert within_window(rows, 0, now=now) == rows


def test_a_window_excludes_rows_with_an_unreadable_timestamp() -> None:
    from datetime import UTC, datetime

    now = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    rows = [_row(""), _row("not-a-date"), _row("2026-12-10T11:00:00Z")]

    kept = within_window(rows, 24, now=now)
    assert kept == [rows[2]]
    # Without a window the old rows still count.
    assert within_window(rows, None, now=now) == rows


def test_the_summary_reports_only_the_window() -> None:
    from datetime import UTC, datetime, timedelta

    # The real clock: summarise_usage windows against now(), so a fixed date
    # makes this test pass only on the day it was written.
    now = datetime.now(UTC)
    recent = (now - timedelta(hours=1)).isoformat()
    old = (now - timedelta(days=3)).isoformat()
    rows = [
        _row(recent, kind="request", ok=False),
        _row(old, kind="request", ok=False),
        _row(old, kind="remote", ok=False),
    ]

    windowed = summarise_usage(rows, hours=24)  # uses the real clock; old rows are still old
    assert windowed["totals"]["requests"] == 1
    assert windowed["totals"]["errors"] == 1
    assert windowed["providers"] == {}
    assert windowed["hours"] == 24

    lifetime = summarise_usage(rows)
    assert lifetime["totals"]["requests"] == 2
    assert lifetime["totals"]["errors"] == 2
    assert lifetime["totals"]["remoteCalls"] == 1
    assert lifetime["hours"] is None
