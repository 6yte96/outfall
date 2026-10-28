"""The permission boundary: what may leave, and what happens when it may not.

These are the invariants the product is built on. Each test fails if a future
change turns "cannot decide" into "send the conversation anyway".
"""

from __future__ import annotations

import json

from outfall.core.router import ChatOptions, Outfall, RouterDeps
from outfall.providers.remote.base import IRemoteProvider

from .helpers import FakeLocal, FakeRemote


def _cfg(tmp_path, extra: dict | None = None) -> str:
    path = str(tmp_path / "config.json")
    with open(path, "w") as f:
        json.dump({"privacy": {"enabled": True, "mode": "redact"}, **(extra or {})}, f)
    return path


async def test_a_private_task_never_reaches_the_gate_or_a_provider(tmp_path) -> None:
    local = FakeLocal(["DELEGATE design a billing platform", "DELEGATE design a billing platform"])
    remote = FakeRemote("claude")
    router = await Outfall.init(_cfg(tmp_path), RouterDeps(local=local, remotes=[remote]))
    try:
        res = await router.chat(
            "design a billing platform for our customer", ChatOptions(private=True)
        )
    finally:
        await router.stop()

    assert remote.calls == []
    assert res.private is True
    assert res.crossed is False
    assert not any(e.type == "privacy_sanitized" for e in res.events)
    assert any(e.type == "crossing_skipped" and e.data.get("reason") == "private" for e in res.events)
    assert "nothing left this machine" in res.text.lower()


async def test_default_private_marks_every_request_private(tmp_path) -> None:
    local = FakeLocal(["DELEGATE design a billing platform", "DELEGATE design a billing platform"])
    remote = FakeRemote("claude")
    config = _cfg(tmp_path, {"privacy": {"enabled": True, "defaultPrivate": True}})
    router = await Outfall.init(config, RouterDeps(local=local, remotes=[remote]))
    try:
        res = await router.chat("design a billing platform for our customer")
    finally:
        await router.stop()

    assert remote.calls == []
    assert res.private is True
    assert res.crossed is False


async def test_an_unwritable_ledger_blocks_the_crossing(tmp_path) -> None:
    """The record is the permission decision: no record, no send."""
    blocked_path = tmp_path / "crossings-is-a-directory"
    blocked_path.mkdir()
    local = FakeLocal(["DELEGATE describe a rate-limiting strategy"])
    remote = FakeRemote("claude")
    config = _cfg(
        tmp_path,
        {"privacy": {"enabled": True, "crossingLogPath": str(blocked_path)}},
    )
    router = await Outfall.init(config, RouterDeps(local=local, remotes=[remote]))
    try:
        res = await router.chat("our service needs a rate limiter")
    finally:
        await router.stop()

    assert remote.calls == []
    assert res.crossed is False
    assert "crossing ledger could not be written" in res.text
    assert not any(e.type == "delegation_sent" for e in res.events)


async def test_a_whole_task_brief_is_refused_and_the_task_stays(tmp_path) -> None:
    task = (
        "Please design a complete multi-tenant billing platform with audit trails, "
        "role-based access and a migration path from our current invoices"
    )
    local = FakeLocal([f"DELEGATE {task}", "I cannot do that alone"])
    remote = FakeRemote("claude")
    router = await Outfall.init(_cfg(tmp_path), RouterDeps(local=local, remotes=[remote]))
    try:
        res = await router.chat(task)
    finally:
        await router.stop()

    assert remote.calls == []
    assert any(
        e.type == "crossing_skipped" and e.data.get("reason") == "whole_task"
        for e in res.events
    )
    assert not any(e.type == "delegation_sent" for e in res.events)


async def test_a_gate_block_means_no_send(tmp_path) -> None:
    """The gate is on the path: a blocked payload is not recorded as a crossing."""
    config = _cfg(
        tmp_path,
        {
            "privacy": {
                "enabled": True,
                "blockOnCritical": True,
                "patterns": [
                    {
                        "label": "secret",
                        "regex": "ALICE|\\[REDACTED:secret\\]",
                        "severity": "critical",
                    }
                ],
            }
        },
    )
    local = FakeLocal(["DELEGATE ask ALICE for the deployment steps"])
    remote = FakeRemote("claude")
    router = await Outfall.init(config, RouterDeps(local=local, remotes=[remote]))
    try:
        res = await router.chat("help me deploy the service")
    finally:
        await router.stop()

    assert remote.calls == []
    assert res.crossed is False
    assert "privacy gate blocked" in res.text
    assert any(e.type == "privacy_sanitized" and e.data.get("outcome") == "blocked" for e in res.events)
    assert not any(e.type == "delegation_sent" for e in res.events)


class _OrderLedger:
    enabled = True

    def __init__(self, order: list[tuple[str, str]], path: str) -> None:
        self.order = order
        self.path = path
        self.records: list = []

    async def write(self, record) -> None:
        self.order.append(("record", record.event))
        self.records.append(record)


class _OrderRemote(FakeRemote):
    def __init__(self, order: list[tuple[str, str]]) -> None:
        super().__init__("claude")
        self.order = order

    async def call(self, model, messages, options=None):
        self.order.append(("send", model))
        return await super().call(model, messages, options)


async def test_the_record_is_written_before_the_provider_is_called(tmp_path) -> None:
    order: list[tuple[str, str]] = []
    local = FakeLocal(["DELEGATE describe a rate-limiting strategy"])
    remote = _OrderRemote(order)
    router = await Outfall.init(_cfg(tmp_path), RouterDeps(local=local, remotes=[remote]))
    router.crossings = _OrderLedger(order, str(tmp_path / "crossings.jsonl"))
    try:
        res = await router.chat("our service needs a rate limiter")
    finally:
        await router.stop()

    assert res.crossed is True
    assert [kind for kind, _ in order] == ["record", "send", "record"]
    assert order[0][1] == "prepared"
    assert order[2][1] == "result"


class _FailingRemote(IRemoteProvider):
    type = "openai-compat"

    def __init__(self, name: str) -> None:
        self.name = name
        self.calls: list[list[dict]] = []

    async def call(self, model, messages, options=None):
        self.calls.append(messages)
        raise RuntimeError("rate limited")


async def test_a_retry_reuses_only_the_thin_handover(tmp_path) -> None:
    """A failure is not permission to send more on the second attempt."""
    task = (
        "Our customer ACME's invoice pipeline is failing on tenant 42; "
        "here is the whole private context, including /home/alice/acme and "
        "alice@corp.com, and I need the design fixed end to end"
    )
    local = FakeLocal(["DELEGATE explain how to shard a postgres table by tenant"])
    primary = _FailingRemote("primary")
    backup = FakeRemote("backup", result="shard by tenant id")
    config = _cfg(
        tmp_path,
        {
            "delegation": {
                "targets": [
                    {
                        "taskPattern": "invoice",
                        "provider": "primary",
                        "model": "p",
                        "fallback": [{"provider": "backup", "model": "b"}],
                    }
                ],
                "defaults": {"maxCost": 0.1, "maxIterations": 3, "timeoutSec": 120},
            }
        },
    )
    router = await Outfall.init(config, RouterDeps(local=local, remotes=[primary, backup]))
    try:
        res = await router.chat(task)
    finally:
        await router.stop()

    assert len(primary.calls) == 1 and len(backup.calls) == 1
    for payload in (primary.calls[0], backup.calls[0]["messages"]):
        sent = json.dumps(payload)
        assert "ACME" not in sent
        assert "alice@corp.com" not in sent
        assert "shard a postgres table" in sent
    assert res.crossed is True
    assert res.crossing is not None
    assert res.crossing["keptFraction"] > 0.5
