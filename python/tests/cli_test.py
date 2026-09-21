"""Smoke tests for the CLI port (`src/cli/*`)."""

from __future__ import annotations

import json

from alone_router.cli.chat import describe
from alone_router.cli.kill import find_serve_pids
from alone_router.cli.status import status_text
from alone_router.cli.validate import validate_issues
from alone_router.contracts import RouterEvent
from alone_router.core.router import AloneRouter, RouterDeps

from .helpers import FakeLocal, FakeRemote


def _cfg(tmp_path, **extra) -> str:
    cfg = {"privacy": {"enabled": True, "mode": "rewrite", "blockOnCritical": True}, **extra}
    p = str(tmp_path / "config.json")
    with open(p, "w") as f:
        json.dump(cfg, f)
    return p


async def test_chat_describe_helpers() -> None:
    def ev(t: str, data: dict) -> RouterEvent:
        return RouterEvent(type=t, timestamp="t", data=data)

    assert describe(ev("tool_call", {"name": "file.read"})) == "[tool] file.read"
    assert describe(ev("tool_result", {"name": "file.read"})) == "[tool] file.read done"
    assert describe(ev("delegation_sent", {"provider": "deepseek"})) == "[delegate] deepseek"
    assert describe(ev("privacy_sanitized", {"outcome": "redacted", "hits": [{"label": "email"}]})) == (
        "[privacy] redacted (email)"
    )
    assert describe(ev("delegation_result", {"summary": "done the thing"})) == "[remote] done the thing"
    assert describe(ev("error", {"error": "boom"})) == "[error] boom"
    assert describe(ev("text", {})) is None


async def test_status_text_covers_sections(tmp_path) -> None:
    router = await AloneRouter.init(
        _cfg(tmp_path, providers=[]), RouterDeps(local=FakeLocal(["ok"]), remotes=[FakeRemote("deepseek")])
    )
    text = status_text(router)
    await router.stop()
    for section in (
        "WORKER",
        "REMOTES",
        "TOOLS",
        "DELEGATION",
        "QUOTAS",
        "TOKEN SAVER",
        "PRIVACY",
        "COST",
        "VALIDATION",
    ):
        assert section in text
    assert "fake-1.5b" in text


async def test_validate_issues_detects_problems(tmp_path) -> None:
    cfg = _cfg(
        tmp_path,
        delegation={
            "targets": [
                {
                    "taskPattern": "[",
                    "provider": "ghost",
                    "model": "m",
                    "fallback": [{"provider": "also-ghost", "model": "b"}],
                }
            ],
            "fallback": [{"provider": "missing", "model": "x"}],
            "defaults": {"maxCost": 0.1, "maxIterations": 3, "timeoutSec": 120},
        },
        providers=[
            {
                "name": "deepseek",
                "type": "openai-compat",
                "models": ["deepseek-chat"],
                "apiKey": "sk-x",
                "enabled": True,
            }
        ],
        privacy={"enabled": False, "mode": "rewrite", "patterns": [{"label": "bad", "regex": "(", "severity": "high"}]},
        tools={"enabled": True, "allowList": [], "cwd": str(tmp_path)},
        legacyDelegation=True,
    )
    router = await AloneRouter.init(cfg)
    issues = validate_issues(router)
    await router.stop()
    joined = "\n".join(issues)
    assert "invalid taskPattern regex" in joined
    assert 'provider "ghost" is not configured' in joined
    assert 'fallback provider "also-ghost" is not configured' in joined
    assert 'fallback provider "missing" is not configured' in joined
    assert 'privacy pattern "bad": invalid regex' in joined
    assert "privacy gate disabled" in joined
    assert "legacyDelegation enabled" in joined


async def test_config_is_clean(tmp_path) -> None:
    router = await AloneRouter.init(_cfg(tmp_path), RouterDeps(local=FakeLocal(["ok"])))
    issues = validate_issues(router)
    await router.stop()
    assert "no tools allow-listed" in "\n".join(issues)


async def test_validate_passes_on_good_config(tmp_path) -> None:
    cfg = _cfg(
        tmp_path,
        providers=[
            {
                "name": "deepseek",
                "type": "openai-compat",
                "models": ["deepseek-chat"],
                "apiKey": "sk-x",
                "enabled": True,
            }
        ],
        tools={"enabled": True, "allowList": ["file.read"], "cwd": str(tmp_path)},
    )
    router = await AloneRouter.init(cfg)
    issues = validate_issues(router)
    await router.stop()
    assert issues == []


def test_find_serve_pids_runs_here() -> None:
    assert isinstance(find_serve_pids(), list)
