"""Port of `test/dashboard.test.ts` — control-plane API."""

from __future__ import annotations

import json
from pathlib import Path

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
        # The shell: a persistent rail (still the #tabs hook every loader uses),
        # a page header, and a theme toggle that does not need a build step.
        assert 'class="sidebar"' in html
        assert 'id="tabs"' in html
        assert 'id="page-crumb"' in html
        assert 'id="theme-toggle"' in html
        # The SPA has no build step: the asset URLs must change when the files
        # do, or a proxy/browser can keep serving yesterday's app.js.
        assert "/dashboard/app.js?v=" in html
        assert "/dashboard/styles.css?v=" in html
    finally:
        await gw.close()


async def test_the_chat_renders_remote_markdown(tmp_path) -> None:
    """A remote answer is markdown and the chat must format it, safely.

    The renderer escapes first, so model output cannot inject HTML, and it only
    links http(s)/mailto/relative targets. Pinned structurally because the SPA
    has no build step and no JS test runner.
    """
    gw, router, base = await _start(tmp_path, local=FakeLocal(["x"]))
    try:
        async with httpx.AsyncClient() as client:
            js = (await client.get(f"{base}/dashboard/app.js")).text
            css = (await client.get(f"{base}/dashboard/styles.css")).text
            html = (await client.get(f"{base}/dashboard")).text
        assert "function renderMarkdown" in js
        assert "let text = esc(String(src))" in js
        assert 'body.innerHTML = renderMarkdown(m.content)' in js
        assert ".msg-body.md" in css
        assert "pre.md-pre" in css
        # Usage separates the two units: requests are turns, model calls are
        # provider invocations (a delegated turn writes one local and one
        # remote call). The share panel includes the local tier.
        assert "local calls" in js
        assert "Model calls" in js
        assert "Call share" in html
    finally:
        await gw.close()


class _ProbingLocal(FakeLocal):
    def __init__(self) -> None:
        super().__init__(["x"])
        self.probes = 0

    async def probe(self) -> None:
        self.probes += 1


async def test_status_probes_the_worker_endpoint(tmp_path) -> None:
    local = _ProbingLocal()
    gw, router, base = await _start(tmp_path, local=local)
    try:
        async with httpx.AsyncClient() as client:
            res = await client.get(f"{base}/api/status")
        assert res.status_code == 200
        assert local.probes == 1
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
        body = {
            "local": {
                "provider": "completions",
                "modelPath": "phi4-mini-instruct-q4_k_m.gguf",
                "baseUrl": "http://127.0.0.1:8080/v1",
                "nCtx": 4096,
            }
        }
        async with httpx.AsyncClient() as client:
            res = await client.post(
                f"{base}/api/config",
                headers={"content-type": "application/json", "x-confirm-danger": "true"},
                content=json.dumps(body),
            )
        assert res.status_code == 200
        assert router.config.local.model_path == "phi4-mini-instruct-q4_k_m.gguf"
        assert router.config.local.n_ctx == 4096
    finally:
        await gw.close()


async def test_settings_patch_covers_the_form_sections(tmp_path) -> None:
    """The settings form edits every section it shows, not just the worker.

    A UI that renders a field the API silently drops is worse than no field:
    the user watches the value revert on reload. This walks the patch through
    the real endpoint and reads it back from `GET /api/config`.
    """
    gw, router, base = await _start(tmp_path, local=FakeLocal(["x"]))
    try:
        body = {
            "local": {
                "provider": "completions",
                "modelPath": "phi4-mini-instruct-q4_k_m.gguf",
                "baseUrl": "http://127.0.0.1:8080/v1",
                "nCtx": 4096,
                "grammar": False,
                "reasoningEffort": "none",
            },
            "style": {"worker": "terse", "remote": "none"},
            "requestLog": {"enabled": True, "path": str(tmp_path / "requests.jsonl")},
            "knowledge": {
                "dir": str(tmp_path / "knowledge"),
                "topK": 2,
                "maxNotes": 12,
                "stalenessDays": 7,
            },
            "teacher": {
                "targets": [{"provider": "deepseek", "model": "deepseek-chat", "taskPattern": "math"}],
                "autoAsk": "on-tool-error",
                "maxAsksPerTask": 1,
                "maxOutputTokens": 420,
            },
        }
        async with httpx.AsyncClient() as client:
            res = await client.post(
                f"{base}/api/config",
                headers={"content-type": "application/json", "x-confirm-danger": "true"},
                content=json.dumps(body),
            )
            assert res.status_code == 200, res.text
            saved = (await client.get(f"{base}/api/config")).json()

        assert router.config.local.grammar is False
        assert router.config.local.reasoning_effort == "none"
        assert router.config.style is not None and router.config.style.worker == "terse"
        assert router.config.request_log is not None and router.config.request_log.enabled is True
        assert router.config.knowledge is not None and router.config.knowledge.top_k == 2
        assert router.config.teacher is not None and router.config.teacher.auto_ask == "on-tool-error"
        assert router.request_log is not None
        assert saved["style"]["worker"] == "terse"
        assert saved["requestLog"]["enabled"] is True
        assert saved["knowledge"]["topK"] == 2
        assert saved["teacher"]["autoAsk"] == "on-tool-error"
    finally:
        await gw.close()


async def test_a_settings_provider_edit_keeps_accounts_and_quota(tmp_path) -> None:
    """The settings form patches the fields it renders, not the whole provider.

    `accounts`, `quota` and custom pricing are Advanced-JSON only. Replacing
    the row with the form's seven fields deleted them from a config the form
    never showed, and null pricing became 0/0 ("unpriced" -> "free").
    """
    cfg = _cfg_path(
        tmp_path,
        extra={
            "providers": [
                {
                    "name": "deepseek",
                    "type": "openai-compat",
                    "baseUrl": "https://api.deepseek.com/v1",
                    "models": ["deepseek-chat"],
                    "defaultModel": "deepseek-chat",
                    "apiKey": "sk-live",
                    "accounts": [{"name": "pool-b", "apiKey": "sk-second"}],
                    "quota": {"window": "5h", "tokenLimit": 400000},
                }
            ],
            "delegation": {
                "targets": [{"provider": "deepseek", "model": "deepseek-chat"}],
                "defaults": {},
            },
        },
    )
    gw, router, base = await _start(tmp_path, cfg=cfg, local=FakeLocal(["x"]))
    try:
        # Exactly what collectProviders() sends after a model edit: no
        # accounts, no quota, no pricing key (the provider had no price table).
        body = {
            "providers": [
                {
                    "name": "deepseek",
                    "type": "openai-compat",
                    "baseUrl": "https://api.deepseek.com/v1",
                    "models": ["deepseek-chat", "deepseek-reasoner"],
                    "defaultModel": "deepseek-reasoner",
                    "enabled": True,
                }
            ]
        }
        async with httpx.AsyncClient() as client:
            res = await client.post(
                f"{base}/api/config",
                headers={"content-type": "application/json", "x-confirm-danger": "true"},
                content=json.dumps(body),
            )
            assert res.status_code == 200, res.text

        saved = router.config.providers[0]
        assert saved.default_model == "deepseek-reasoner"
        assert saved.api_key == "sk-live"
        assert [a.name for a in saved.accounts or []] == ["pool-b"]
        assert saved.quota is not None and saved.quota.token_limit == 400000
        assert saved.pricing is None, "an unpriced provider became priced at 0/0"

        # Omission keeps a field; an explicit null / [] clears it. That is how
        # Advanced JSON removes an account pool or a quota.
        clear = {
            "providers": [
                {
                    "name": "deepseek",
                    "type": "openai-compat",
                    "baseUrl": "https://api.deepseek.com/v1",
                    "models": ["deepseek-reasoner"],
                    "defaultModel": "deepseek-reasoner",
                    "enabled": True,
                    "quota": None,
                    "accounts": [],
                }
            ]
        }
        async with httpx.AsyncClient() as client:
            res = await client.post(
                f"{base}/api/config",
                headers={"content-type": "application/json", "x-confirm-danger": "true"},
                content=json.dumps(clear),
            )
            assert res.status_code == 200, res.text
        cleared = router.config.providers[0]
        assert cleared.quota is None
        assert cleared.accounts == []
    finally:
        await gw.close()


async def test_a_completion_host_patch_needs_a_base_url(tmp_path) -> None:
    """The config zone must not accept a worker host with nowhere to send bytes."""
    gw, router, base = await _start(tmp_path, local=FakeLocal(["x"]))
    try:
        async with httpx.AsyncClient() as client:
            missing = await client.post(
                f"{base}/api/config",
                headers={"content-type": "application/json", "x-confirm-danger": "true"},
                content=json.dumps(
                    {"local": {"provider": "completions", "modelPath": "phi4-mini", "nCtx": 8192}}
                ),
            )
            assert missing.status_code == 400
            assert "baseUrl" in missing.json()["error"]["message"]
            accepted = await client.post(
                f"{base}/api/config",
                headers={"content-type": "application/json", "x-confirm-danger": "true"},
                content=json.dumps(
                    {
                        "local": {
                            "provider": "completions",
                            "modelPath": "phi4-mini",
                            "nCtx": 8192,
                            "baseUrl": "http://127.0.0.1:18080/v1",
                        }
                    }
                ),
            )
        assert accepted.status_code == 200
        assert router.config.local.provider == "completions"
        assert router.config.local.base_url == "http://127.0.0.1:18080/v1"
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
                headers={
                    "content-type": "application/json",
                    "x-confirm-danger": "true",
                },
                content=json.dumps(add),
            )
        assert res.status_code == 200
        assert router.remotes.list() == ["deepseek"]

        async with httpx.AsyncClient() as client:
            res2 = await client.post(
                f"{base}/api/config",
                headers={
                    "content-type": "application/json",
                    "x-confirm-danger": "true",
                },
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


async def test_usage_summary_is_served_from_the_request_log(tmp_path) -> None:
    """The dashboard's Usage tab reads the same request log the CLI reads.

    The numbers on screen must be the numbers `outfall usage` prints — the
    parser lives beside the writer (`core/request_log.py`) for exactly that
    reason, so this test writes the log the gateway itself would, including a
    torn final line that a killed process leaves behind, and asserts the
    served summary agrees with the file's facts.
    """
    log_path = str(tmp_path / "requests.jsonl")
    cfg = {"requestLog": {"enabled": True, "path": log_path}}
    entries = [
        {
            "ts": "2026-11-09T10:00:00Z",
            "kind": "remote",
            "provider": "deepseek",
            "model": "deepseek-chat",
            "tokensIn": 3100,
            "tokensOut": 240,
            "cost": 0.0032,
            "ok": True,
        },
        {
            "ts": "2026-11-09T10:01:00Z",
            "kind": "remote",
            "provider": "deepseek",
            "model": "deepseek-chat",
            "tokensIn": 530,
            "tokensOut": 12,
            "cost": 0.0004,
            "ok": False,
        },
        {"ts": "2026-11-09T10:02:00Z", "kind": "worker", "tokensIn": 40, "tokensOut": 30, "cost": 0.0, "ok": True},
    ]
    torn = '{ "ts": "2026-11-09T10:03:00Z", "kind": "remote", "provider": "deep'  # killed mid-write
    Path(log_path).write_text(
        "\n".join(json.dumps(e) for e in entries) + "\n" + torn + "\n", encoding="utf-8"
    )
    gw, router, base = await _start(tmp_path, cfg=_cfg_path(tmp_path, extra=cfg), auth_token="opensesame")
    try:
        async with httpx.AsyncClient() as client:
            # The default view is the last 24h; this fixture is from 2026-11-09,
            # so it is excluded. `hours=all` is the lifetime view below.
            res_recent = await client.get(f"{base}/api/usage", headers={"Authorization": "Bearer opensesame"})
            assert res_recent.status_code == 200
            recent = res_recent.json()
            assert recent["hours"] == 24
            assert recent["totals"]["requests"] == 0
            assert recent["providers"] == {}

            res = await client.get(
                f"{base}/api/usage?hours=all", headers={"Authorization": "Bearer opensesame"}
            )
            assert res.status_code == 200
            data = res.json()
            assert data["hours"] is None
            assert data["path"].endswith("requests.jsonl")
            assert data["totals"]["requests"] == 3  # the torn line is skipped, not counted
            assert data["totals"]["remoteCalls"] == 2
            assert data["totals"]["errors"] == 1
            assert data["totals"]["remoteCost"] == 0.0036
            assert data["providers"]["deepseek"] == {
                "calls": 2,
                "failed": 1,
                "tokensIn": 3630,
                "tokensOut": 252,
                "cost": 0.0036,
            }
            assert data["trend"] == [
                {"day": "2026-11-09", "tokens": 3952, "calls": 3, "share": 1.0}
            ]
            res_missing = await client.get(
                f"{base}/api/usage", headers={"Authorization": "Bearer wrong-key"}
            )
            assert res_missing.status_code == 401
    finally:
        await gw.close()


async def test_clearing_usage_archives_the_log_and_resets_the_view(tmp_path) -> None:
    """Clearing stats is two gates and an archive, never a delete.

    The endpoint is destructive on purpose, so it needs `x-confirm-danger` like
    provider removal, and the log is moved aside rather than removed: the
    operator gets zeros on screen and keeps the history that produced them.
    """
    log_path = tmp_path / "requests.jsonl"
    log_path.write_text(
        json.dumps(
            {
                "ts": "2026-11-10T10:00:00Z",
                "kind": "worker",
                "tokensIn": 10,
                "tokensOut": 5,
                "ok": True,
            }
        )
        + "\n",
        encoding="utf-8",
    )
    cfg = {"requestLog": {"enabled": True, "path": str(log_path)}}
    gw, router, base = await _start(tmp_path, cfg=_cfg_path(tmp_path, extra=cfg), local=FakeLocal(["x"]))
    headers = {"Authorization": "Bearer opensesame"}
    try:
        async with httpx.AsyncClient() as client:
            refused = await client.post(f"{base}/api/usage/reset", headers=headers)
            assert refused.status_code == 409
            assert log_path.exists()

            ok = await client.post(
                f"{base}/api/usage/reset",
                headers={**headers, "x-confirm-danger": "true"},
            )
            assert ok.status_code == 200
            body = ok.json()
            assert body["ok"] is True
            assert body["archived"] and Path(body["archived"]).exists()
            assert not log_path.exists()

            summary = await client.get(f"{base}/api/usage", headers=headers)
            assert summary.json()["totals"]["requests"] == 0
            assert summary.json()["totals"]["workerCalls"] == 0
    finally:
        await gw.close()


async def test_model_profiles_are_served_and_annotate_models(tmp_path) -> None:
    """The strengths table is visible, and /v1/models carries it per model.

    The labels are router-side only; this test pins that they are exposed
    without changing the model ids or the wire shape a harness already reads.
    """
    cfg = {
        "providers": [
            {
                "type": "openai-compat",
                "name": "openrouter",
                "apiKey": "k",
                "baseUrl": "https://openrouter.ai/api/v1",
                "models": ["cohere/north-mini-code:free"],
                "defaultModel": "cohere/north-mini-code:free",
                "enabled": True,
            }
        ]
    }
    gw, router, base = await _start(
        tmp_path, cfg=_cfg_path(tmp_path, extra=cfg), local=FakeLocal(["x"]), auth_token="opensesame"
    )
    headers = {"Authorization": "Bearer opensesame"}
    try:
        async with httpx.AsyncClient() as client:
            profiles = await client.get(f"{base}/api/model-profiles", headers=headers)
            assert profiles.status_code == 200
            assert "cod" in profiles.json()["profiles"]["cohere/north-mini-code:free"]["strengths"]

            models = await client.get(f"{base}/v1/models", headers=headers)
            entry = next(m for m in models.json()["data"] if m["id"] == "cohere/north-mini-code:free")
            assert "cod" in entry["strengths"]
            assert "design" in entry["weaknesses"]
    finally:
        await gw.close()


async def test_bare_root_lands_on_the_dashboard(tmp_path) -> None:
    """A human who opens the bare host — http://host:8787/ or the tailnet name
    with no path — must land on the dashboard, not on an auth JSON error that
    reads as "the gateway is down". The ?token= query rides along so the
    one-link login still works; every real endpoint stays gated."""
    gw, router, base = await _start(tmp_path, local=FakeLocal(["x"]), auth_token="opensesame")
    try:
        async with httpx.AsyncClient() as client:
            root = await client.get(f"{base}/")
            assert root.status_code == 307
            assert root.headers["location"] == "/dashboard"

            with_token = await client.get(f"{base}/?token=opensesame")
            assert with_token.status_code == 307
            assert with_token.headers["location"] == "/dashboard?token=opensesame"

            # the redirect changes nothing about the gate itself
            assert (await client.get(f"{base}/api/status")).status_code == 401
            assert (await client.get(f"{base}/dashboard")).status_code == 200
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


async def test_status_and_events_survive_a_delegation_target(tmp_path) -> None:
    """The normal production config has delegation targets; the dashboard must
    not die on it. `status_snapshot` dumped `delegation.targets` as a raw list
    of pydantic models, so json.dumps failed: /api/status returned 500 and the
    events SSE aborted right after its first line — the Events tab, the KPI
    poll and the whole status view broke on exactly the install that uses the
    product (worker delegating to a remote)."""
    cfg = _cfg_path(
        tmp_path,
        {
            "providers": [
                {
                    "type": "openai-compat",
                    "name": "stub",
                    "apiKey": "k",
                    "baseUrl": "http://127.0.0.1:1/v1",
                    "models": ["stub-model"],
                    "defaultModel": "stub-model",
                }
            ],
            "delegation": {"targets": [{"taskPattern": "*", "provider": "stub", "model": "stub-model"}]},
        },
    )
    gw, router, base = await _start(tmp_path, cfg=cfg, local=FakeLocal(["x"]))
    try:
        async with httpx.AsyncClient() as client, client.stream("GET", f"{base}/api/events") as res:
            assert res.status_code == 200
            buf = b""
            async for chunk in res.aiter_bytes():
                buf += chunk
                if b"snapshot" in buf:
                    break
        text = buf.decode(errors="replace")
        assert '"delegationTargets"' in text
        assert "stub-model" in text

        async with httpx.AsyncClient() as client:
            status = await client.get(f"{base}/api/status")
        assert status.status_code == 200
        targets = status.json()["delegationTargets"]
        assert targets[0]["provider"] == "stub"
        assert targets[0]["model"] == "stub-model"
        assert targets[0]["taskPattern"] == "*"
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


async def test_status_reports_the_real_gate_state(tmp_path) -> None:
    """The dashboard must not re-interpret `legacyDelegation` itself.

    The gate banner is only truthful if the backend computes it: `active` is
    the sanitizer's existence, and a legacy flag that no longer bypasses
    anything is surfaced as `legacyIgnored` plus a warning — not as "BYPASSED".
    """
    cfg = _cfg_path(tmp_path, {"legacyDelegation": True})
    gw, router, base = await _start(tmp_path, cfg=cfg, local=FakeLocal(["x"]))
    try:
        async with httpx.AsyncClient() as client:
            status = await client.get(f"{base}/api/status")
        assert status.status_code == 200
        gate = status.json()["gate"]
        assert gate["active"] is True
        assert gate["bypass"] is False
        assert gate["legacyDelegation"] is True
        assert gate["legacyIgnored"] is True
        assert any("no longer bypasses" in w for w in gate["warnings"])
    finally:
        await gw.close()
        await router.stop()


async def test_events_sse_replays_after_last_event_id(tmp_path) -> None:
    """A reconnect fills the gap instead of showing a silent hole.

    Browsers send `Last-Event-ID` automatically on reconnect; the server must
    replay the buffered events after that id, each labelled with its sequence
    number so the next reconnect can ask from the right place.
    """
    gw, router, base = await _start(tmp_path, local=FakeLocal(["hello there"]))
    try:
        await router.chat("hi")
        seq = router.event_seq
        assert seq >= 3
        buf = ""
        async with (
            httpx.AsyncClient(timeout=5) as client,
            client.stream("GET", f"{base}/api/events", headers={"Last-Event-ID": str(seq - 2)}) as res,
        ):
            assert res.status_code == 200
            async for chunk in res.aiter_text():
                buf += chunk
                if f"id: {seq}" in buf:
                    break
        assert f"id: {seq - 1}" in buf
        assert '"kind":"event"' in buf
    finally:
        await gw.close()
        await router.stop()


async def test_events_since_zero_replays_everything_buffered(tmp_path) -> None:
    """`?since=0` is "everything you still have", not "nothing requested".

    The presence of the parameter is the signal — an explicit zero must replay
    the whole buffer, not silently fall into the live-only path.
    """
    gw, router, base = await _start(tmp_path, local=FakeLocal(["hi"]))
    try:
        await router.chat("hello")
        seq = router.event_seq
        assert seq >= 3
        buf = ""
        async with (
            httpx.AsyncClient(timeout=5) as client,
            client.stream("GET", f"{base}/api/events?since=0") as res,
        ):
            assert res.status_code == 200
            async for chunk in res.aiter_text():
                buf += chunk
                if f"id: {seq}" in buf:
                    break
        assert "id: 1" in buf
    finally:
        await gw.close()
        await router.stop()


async def test_event_stream_drops_instead_of_growing_without_bound(monkeypatch) -> None:
    """A slow dashboard tab must not accumulate events forever.

    The per-connection queue is bounded; overflow increments a dropped counter
    and the stream tells the client about the hole so it can resume from its
    last event id. This drives the handler directly so the assertion does not
    depend on socket backpressure timing.
    """
    from outfall.gateway import api as api_module
    from outfall.protocol import create_event

    monkeypatch.setattr(api_module, "SSE_QUEUE_MAX", 2)
    monkeypatch.setattr(api_module, "status_snapshot", lambda _router: {})

    class _Router:
        event_seq = 0

        def __init__(self) -> None:
            self.callback = None

        def on_event(self, cb):
            self.callback = cb
            return lambda: None

        def events_since(self, seq):
            return []

    class _GW:
        def __init__(self) -> None:
            self.router = _Router()

    class _Request:
        headers: dict = {}
        query_params: dict = {}

    gw = _GW()
    response = api_module.handle_api_events(gw, _Request())
    assert gw.router.callback is not None
    for i in range(5):
        gw.router.event_seq += 1
        gw.router.callback(create_event("text", {"text": str(i)}))

    iterator = response.body_iterator
    assert "retry" in await anext(iterator)
    assert "snapshot" in await anext(iterator)
    first = await anext(iterator)
    assert '"kind":"event"' in first
    gap = await anext(iterator)
    assert '"kind":"gap"' in gap
    assert '"dropped":3' in gap
    await iterator.aclose()
