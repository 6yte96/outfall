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
from outfall.core.request_log import summarise_usage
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
