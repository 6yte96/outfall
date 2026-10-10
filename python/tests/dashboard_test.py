"""Port of `test/dashboard.test.ts` — control-plane API."""

from __future__ import annotations

import json

import httpx

from outfall.core.router import Outfall, RouterDeps
from outfall.gateway.gateway import LlmGateway

from .helpers import FakeLocal, FakeRemote


def _cfg_path(tmp_path, extra: dict | None = None) -> str:
    config = {
        "privacy": {"enabled": True, "mode": "rewrite", "blockOnCritical": True},
        **(extra or {}),
    }
    p = str(tmp_path / "config.json")
    with open(p, "w") as f:
        json.dump(config, f)
    return p


async def _start(tmp_path, *, cfg=None, local=None, remotes=None, auth_token=None):
    path = cfg or _cfg_path(tmp_path)
    router = await Outfall.init(path, RouterDeps(local=local, remotes=remotes or []))
    gw = LlmGateway(router, port=0, auth_token=auth_token)
    port = await gw.start()
    return gw, router, f"http://127.0.0.1:{port}"


async def test_serves_the_dashboard_page(tmp_path) -> None:
    gw, router, base = await _start(tmp_path, local=FakeLocal(["x"]))
    try:
        async with httpx.AsyncClient() as client:
            res = await client.get(f"{base}/dashboard")
        assert res.status_code == 200
        assert "text/html" in res.headers.get("content-type", "")
        html = res.text
        assert "outfall" in html
        assert "command center" in html
        assert "app.js" in html
        assert "runner-cards" in html
    finally:
        await gw.close()


async def test_reports_status_worker_remotes_cost(tmp_path) -> None:
    gw, router, base = await _start(tmp_path, local=FakeLocal(["x"]), remotes=[FakeRemote("deepseek")])
    try:
        async with httpx.AsyncClient() as client:
            res = await client.get(f"{base}/api/status")
        assert res.status_code == 200
        data = res.json()
        assert data["worker"]["modelId"] == "fake-1.5b"
        assert len(data["providers"]) == 1
        assert "cost" in data
        assert data["privacy"]["enabled"] is True
        # The tool surface is gone; nothing may advertise one.
        assert "tools" not in data
        assert "compression" not in data
    finally:
        await gw.close()


async def test_serves_config_with_secrets_redacted(tmp_path) -> None:
    gw, router, base = await _start(
        tmp_path,
        cfg=_cfg_path(
            tmp_path,
            extra={
                "providers": [
                    {
                        "name": "deepseek",
                        "type": "openai-compat",
                        "models": ["deepseek-chat"],
                        "apiKey": "sk-super-secret",
                        "enabled": True,
                    }
                ]
            },
        ),
    )
    try:
        async with httpx.AsyncClient() as client:
            res = await client.get(f"{base}/api/config")
        assert res.status_code == 200
        body = res.text
        assert "sk-super-secret" not in body
        data = res.json()
        assert data["providers"][0]["apiKeySet"] is True
        assert data["providers"][0]["apiKey"] is None
    finally:
        await gw.close()


async def test_applies_config_patches_to_the_local_worker(tmp_path) -> None:
    gw, router, base = await _start(tmp_path, local=FakeLocal(["x"]))
    try:
        body = {"local": {"provider": "ollama", "modelPath": "qwen2.5:3b", "nCtx": 4096}}
        async with httpx.AsyncClient() as client:
            res = await client.post(
                f"{base}/api/config",
                headers={"content-type": "application/json", "x-confirm-danger": "true"},
                content=json.dumps(body),
            )
        assert res.status_code == 200
        assert router.config.local.model_path == "qwen2.5:3b"
        assert router.config.local.n_ctx == 4096
    finally:
        await gw.close()


async def test_rejects_a_tools_config_patch(tmp_path) -> None:
    """The tool surface is gone, so a `tools` patch must not be accepted."""
    gw, router, base = await _start(tmp_path, local=FakeLocal(["x"]))
    try:
        async with httpx.AsyncClient() as client:
            res = await client.post(
                f"{base}/api/config",
                headers={"content-type": "application/json"},
                content=json.dumps({"tools": {"allowList": ["file.read"]}}),
            )
        assert res.status_code == 200
        assert not hasattr(router, "tools")
        assert "tools" not in router.config._cfg.model_dump()
    finally:
        await gw.close()


async def test_rejects_invalid_config_patches(tmp_path) -> None:
    gw, router, base = await _start(tmp_path, local=FakeLocal(["x"]))
    try:
        async with httpx.AsyncClient() as client:
            bad_mode = await client.post(
                f"{base}/api/config",
                headers={"content-type": "application/json"},
                content=json.dumps({"privacy": {"mode": "sideways"}}),
            )
            assert bad_mode.status_code == 400
            bad_regex = await client.post(
                f"{base}/api/config",
                headers={"content-type": "application/json"},
                content=json.dumps({"privacy": {"patterns": [{"label": "bad", "regex": "["}]}}),
            )
            assert bad_regex.status_code == 400
    finally:
        await gw.close()


async def test_blocks_widening_changes_until_danger_confirmed(tmp_path) -> None:
    gw, router, base = await _start(tmp_path, local=FakeLocal(["x"]))
    try:
        body = {"privacy": {"enabled": False}}
        async with httpx.AsyncClient() as client:
            no_confirm = await client.post(
                f"{base}/api/config",
                headers={"content-type": "application/json"},
                content=json.dumps(body),
            )
        assert no_confirm.status_code == 409
        assert no_confirm.json()["error"]["type"] == "danger_zone_required"
        assert router.config.privacy.enabled is True

        async with httpx.AsyncClient() as client:
            confirmed = await client.post(
                f"{base}/api/config",
                headers={"content-type": "application/json", "x-confirm-danger": "true"},
                content=json.dumps(body),
            )
        assert confirmed.status_code == 200
        assert router.config.privacy.enabled is False
    finally:
        await gw.close()


async def test_passes_harmless_changes_without_confirmation(tmp_path) -> None:
    gw, router, base = await _start(tmp_path, local=FakeLocal(["x"]))
    try:
        body = {"privacy": {"patterns": [{"label": "codename", "regex": "blackrock", "severity": "critical"}]}}
        async with httpx.AsyncClient() as client:
            res = await client.post(
                f"{base}/api/config",
                headers={"content-type": "application/json"},
                content=json.dumps(body),
            )
        assert res.status_code == 200
        assert router.config.privacy.patterns[0].label == "codename"
    finally:
        await gw.close()


async def test_rejects_config_writes_in_read_only_mode(tmp_path) -> None:
    path = _cfg_path(tmp_path)
    router = await Outfall.init(path, RouterDeps(local=FakeLocal(["x"])))
    gw = LlmGateway(router, port=0, read_only=True)
    port = await gw.start()
    base = f"http://127.0.0.1:{port}"
    try:
        async with httpx.AsyncClient() as client:
            res = await client.post(
                f"{base}/api/config",
                headers={"content-type": "application/json"},
                content=json.dumps({"privacy": {"mode": "rewrite"}}),
            )
        assert res.status_code == 403
    finally:
        await gw.close()


async def test_adds_removes_providers(tmp_path) -> None:
    gw, router, base = await _start(tmp_path, local=FakeLocal(["x"]))
    try:
        add = {
            "providers": [
                {
                    "name": "deepseek",
                    "type": "openai-compat",
                    "models": ["deepseek-chat"],
                    "apiKey": "sk-key",
                    "enabled": True,
                }
            ]
        }
        async with httpx.AsyncClient() as client:
            res = await client.post(
                f"{base}/api/config",
                headers={"content-type": "application/json"},
                content=json.dumps(add),
            )
        assert res.status_code == 200
        assert router.remotes.list() == ["deepseek"]

        async with httpx.AsyncClient() as client:
            res2 = await client.post(
                f"{base}/api/config",
                headers={"content-type": "application/json"},
                content=json.dumps({"providers": []}),
            )
        assert res2.status_code == 200
        assert router.remotes.list() == []
    finally:
        await gw.close()


async def test_audit_log_is_served(tmp_path) -> None:
    log_path = str(tmp_path / "audit.jsonl")
    cfg = {
        "privacy": {
            "enabled": True,
            "mode": "redact",
            "blockOnCritical": False,
            "auditLogPath": log_path,
        }
    }
    local = FakeLocal(["DELEGATE report mentions a key AKIAIOSFODNN7EXAMPLE in it"])
    gw, router, base = await _start(
        tmp_path,
        cfg=_cfg_path(tmp_path, extra=cfg),
        local=local,
        remotes=[FakeRemote("deepseek")],
    )
    try:
        async with httpx.AsyncClient() as client:
            chat = await client.post(
                f"{base}/v1/chat/completions",
                headers={"content-type": "application/json"},
                content=json.dumps(
                    {"model": "router", "messages": [{"role": "user", "content": "email me at alice@corp.com"}]}
                ),
            )
            assert chat.status_code == 200
            res = await client.get(f"{base}/api/audit?limit=10")
        assert res.status_code == 200
        data = res.json()
        assert isinstance(data["entries"], list)
        assert len(data["entries"]) >= 1
        # The audit records the gate stage that ran over the payload. Only the
        # worker's brief is forwarded, and that brief carries the AWS key, so the
        # credential stage is what fires — `redacted`. It used to be audited as
        # `generalised`, because the user's email was forwarded alongside and
        # removed by the earlier stage.
        assert data["entries"][0]["outcome"] == "redacted"
        assert data["entries"][0]["taskId"]
    finally:
        await gw.close()


async def test_streams_events(tmp_path) -> None:
    gw, router, base = await _start(tmp_path, local=FakeLocal(["hello"]))
    try:
        async with httpx.AsyncClient() as client, client.stream("GET", f"{base}/api/events") as res:
            assert res.status_code == 200
            assert "text/event-stream" in res.headers.get("content-type", "")
            buf = b""
            async for chunk in res.aiter_bytes():
                buf += chunk
                if b"snapshot" in buf:
                    break
        text = buf.decode(errors="replace")
        assert "retry: 2000" in text
        assert '"kind":"snapshot"' in text
    finally:
        await gw.close()


async def test_dashboard_public_but_api_gated(tmp_path) -> None:
    gw, router, base = await _start(tmp_path, local=FakeLocal(["x"]), auth_token="opensesame")
    try:
        async with httpx.AsyncClient() as client:
            page = await client.get(f"{base}/dashboard")
            assert page.status_code == 200
            noauth_api = await client.get(f"{base}/api/runners")
            assert noauth_api.status_code == 401
            withauth = await client.get(f"{base}/api/runners", headers={"authorization": "Bearer opensesame"})
            assert withauth.status_code == 200
    finally:
        await gw.close()
