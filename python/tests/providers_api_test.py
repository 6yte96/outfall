"""Provider registry tests — catalog shape, add/update/remove key flows with
masking, the danger-confirm 409 contract, and a hermetic live-test call."""

from __future__ import annotations

import asyncio
import json

from fastapi.testclient import TestClient

from outfall.gateway import providers_api as pa
from outfall.gateway.gateway import LlmGateway
from outfall.providers.catalog import CATALOG, PROVIDER_CATALOG, catalog_dicts, spec_for
from outfall.providers.remote.base import ProviderCallResult


async def _router(tmp_path):  # noqa: ANN001
    from outfall.core.router import Outfall

    cfg = {
        "knowledge": {"dir": str(tmp_path / "k"), "topK": 3, "maxNotes": 10, "stalenessDays": 30},
        "privacy": {"enabled": True, "mode": "rewrite", "blockOnCritical": True},
    }
    p = str(tmp_path / "config.json")
    with open(p, "w") as f:
        json.dump(cfg, f)
    return await Outfall.init(p)


def _gw(tmp_path, **kw) -> LlmGateway:  # noqa: ANN001
    router = asyncio.run(_router(tmp_path))
    return LlmGateway(router, port=0, auth_token="t", **kw)


def _h() -> dict:  # noqa: ANN001
    # Adding/redirecting a provider is a dangerous change; the dashboard's
    # explicit "save" click sends this header. Tests use the same confirmation.
    return {"Authorization": "Bearer t", "x-confirm-danger": "true"}


# ---------------------------------------------------------------------------
# catalog
# ---------------------------------------------------------------------------


def test_catalog_shape() -> None:
    assert 20 <= len(PROVIDER_CATALOG) <= 40, "registry should cover ~20-30 common providers"
    ids = [p.id for p in PROVIDER_CATALOG]
    assert len(set(ids)) == len(ids), "catalog ids must be unique"
    for p in PROVIDER_CATALOG:
        assert p.type in ("openai-compat", "anthropic")
        assert p.baseUrl.startswith("https://")
        assert p.defaultModel
        assert spec_for(p.id) is p
    d = catalog_dicts()
    assert d[0]["id"] == "openai" and d[0]["type"] == "openai-compat"
    assert "anthropic" in CATALOG


# ---------------------------------------------------------------------------
# API surface
# ---------------------------------------------------------------------------


def test_providers_get_auth_and_shape(tmp_path) -> None:  # noqa: ANN001
    gw = _gw(tmp_path)
    with TestClient(gw.app) as client:
        assert client.get("/api/providers").status_code == 401
        r = client.get("/api/providers", headers=_h())
        assert r.status_code == 200
        body = r.json()
        assert len(body["catalog"]) >= 20 and body["accounts"] == [] and body["readOnly"] is False
    asyncio.run(gw.router.stop())


def test_providers_get_masks_keys(tmp_path) -> None:  # noqa: ANN001
    gw = _gw(tmp_path)
    client = TestClient(gw.app)
    with client:
        secret = "sk-abcdef1234567890-wxyz"
        r = client.post(
            "/api/providers/key",
            json={"providerId": "openai", "apiKey": secret, "model": "gpt-4o-mini"},
            headers=_h(),
        )
        assert r.status_code == 200
        out = r.json()
        assert out["ok"] is True
        acc = out["account"]
        assert acc["apiKeySet"] is True
        assert acc["apiKeyMasked"] is not None and secret not in json.dumps(out)
        assert acc["apiKeyMasked"].startswith("sk-a") and acc["apiKeyMasked"].endswith("wxyz")
        assert acc["enabled"] is True and acc["type"] == "openai-compat"
        assert acc["baseUrl"] == "https://api.openai.com/v1"
        get = client.get("/api/providers", headers=_h()).json()
        assert get["accounts"][0]["apiKeyMasked"] == acc["apiKeyMasked"]
        assert secret not in json.dumps(get)
    asyncio.run(gw.router.stop())


def test_add_key_updates_config_and_registry(tmp_path) -> None:  # noqa: ANN001
    gw = _gw(tmp_path)
    client = TestClient(gw.app)
    with client:
        r = client.post(
            "/api/providers/key",
            json={"providerId": "deepseek", "apiKey": "sk-ds-1111", "model": "deepseek-chat"},
            headers=_h(),
        )
        assert r.status_code == 200
        cfg = gw.router.config
        ds = next((p for p in cfg.providers if p.name == "deepseek"), None)
        assert ds is not None and ds.api_key == "sk-ds-1111" and ds.enabled is True
        assert ds.models == ["deepseek-chat", "deepseek-chat", "deepseek-reasoner"] or "deepseek-chat" in ds.models
        assert ds.base_url == "https://api.deepseek.com/v1"
        assert "deepseek" in gw.router.remotes.list(), "apply_config must register the live pool"

        r2 = client.post(
            "/api/providers/key",
            json={"providerId": "deepseek", "apiKey": "sk-ds-2222", "model": "deepseek-reasoner"},
            headers=_h(),
        )
        assert r2.status_code == 200
        cfg2 = gw.router.config
        ds2 = next((p for p in cfg2.providers if p.name == "deepseek"), None)
        assert ds2 is not None and ds2.api_key == "sk-ds-2222"
        assert ds2.default_model == "deepseek-reasoner"
        assert "deepseek-chat" in ds2.models, "models should merge, not reset"
    asyncio.run(gw.router.stop())


def test_add_key_validation(tmp_path) -> None:  # noqa: ANN001
    gw = _gw(tmp_path)
    client = TestClient(gw.app)
    with client:
        r = client.post("/api/providers/key", json={"providerId": "not-a-provider", "apiKey": "x"}, headers=_h())
        assert r.status_code == 400
        assert "catalog" in r.json()["error"]["message"]

        r = client.post("/api/providers/key", json={"providerId": "openai"}, headers=_h())
        assert r.status_code == 400 and "apiKey" in r.json()["error"]["message"]

        r = client.post("/api/providers/key", json={"providerId": "openai", "apiKey": "  "}, headers=_h())
        assert r.status_code == 400
    asyncio.run(gw.router.stop())


def test_update_model_keeps_existing_key(tmp_path) -> None:  # noqa: ANN001
    gw = _gw(tmp_path)
    client = TestClient(gw.app)
    with client:
        client.post(
            "/api/providers/key",
            json={"providerId": "cerebras", "apiKey": "csk-99", "model": "llama-3.3-70b"},
            headers=_h(),
        )
        r = client.post("/api/providers/key", json={"providerId": "cerebras", "model": "llama-3.1-8b"}, headers=_h())
        assert r.status_code == 200
        cfg = gw.router.config
        c = next((p for p in cfg.providers if p.name == "cerebras"), None)
        assert c is not None and c.api_key == "csk-99", "empty apiKey must keep the stored key"
        assert c.default_model == "llama-3.1-8b"
    asyncio.run(gw.router.stop())


def test_partial_updates_keep_enabled_base_url_and_pricing(tmp_path) -> None:  # noqa: ANN001
    """Editing one field must not reset the others.

    The old handler filled missing model/baseUrl from the *catalog* and forced
    `enabled=True`, so changing a model on a disabled provider silently
    re-enabled it and moved a custom endpoint back to the vendor default.
    """
    gw = _gw(tmp_path)
    client = TestClient(gw.app)
    with client:
        added = client.post(
            "/api/providers/key",
            json={
                "providerId": "deepseek",
                "apiKey": "sk-ds-custom",
                "model": "deepseek-reasoner",
                "baseUrl": "https://proxy.example/v1",
                "pricing": {"inputPerMtok": 0.2, "outputPerMtok": 0.8},
                "reasoningEffort": "none",
            },
            headers=_h(),
        )
        assert added.status_code == 200, added.text

        toggled = client.post(
            "/api/providers/key",
            json={"providerId": "deepseek", "enabled": False},
            headers=_h(),
        )
        assert toggled.status_code == 200
        ds = next(p for p in gw.router.config.providers if p.name == "deepseek")
        assert ds.enabled is False
        assert ds.api_key == "sk-ds-custom"
        assert ds.base_url == "https://proxy.example/v1"
        assert ds.default_model == "deepseek-reasoner"
        assert ds.pricing is not None and ds.pricing.input_per_mtok == 0.2
        assert ds.reasoning_effort == "none"

        # A later model edit must not turn it back on or lose the destination.
        edited = client.post(
            "/api/providers/key",
            json={"providerId": "deepseek", "models": ["deepseek-chat", "deepseek-reasoner"]},
            headers=_h(),
        )
        assert edited.status_code == 200
        ds2 = next(p for p in gw.router.config.providers if p.name == "deepseek")
        assert ds2.enabled is False
        assert ds2.base_url == "https://proxy.example/v1"
        assert ds2.models == ["deepseek-chat", "deepseek-reasoner"]

        account = client.get("/api/providers", headers=_h()).json()["accounts"][0]
        assert account["pricing"]["outputPerMtok"] == 0.8
        assert account["reasoningEffort"] == "none"
        assert isinstance(account["health"], list)
    asyncio.run(gw.router.stop())


def test_delete_key_danger_confirm(tmp_path) -> None:  # noqa: ANN001
    gw = _gw(tmp_path)
    client = TestClient(gw.app)
    with client:
        client.post(
            "/api/providers/key",
            json={"providerId": "groq", "apiKey": "gsk-1234", "model": "llama-3.3-70b-versatile"},
            headers=_h(),
        )
        before = len(gw.router.config.providers)
        unconfirmed = {"Authorization": "Bearer t"}
        r = client.request("DELETE", "/api/providers/key", json={"providerId": "groq"}, headers=unconfirmed)
        assert r.status_code == 409
        danger = r.json()["error"]
        assert danger["type"] == "danger_zone_required" and "groq" in danger["dangerous_changes"][0]
        assert len(gw.router.config.providers) == before, "unconfirmed delete must not apply"

        r2 = client.request(
            "DELETE", "/api/providers/key", json={"providerId": "groq"}, headers={**_h(), "x-confirm-danger": "true"}
        )
        assert r2.status_code == 200 and r2.json()["removed"] == "groq"
        assert len(gw.router.config.providers) == before - 1
        assert "groq" not in gw.router.remotes.list()

        r3 = client.request(
            "DELETE", "/api/providers/key", json={"providerId": "groq"}, headers={**_h(), "x-confirm-danger": "true"}
        )
        assert r3.status_code == 404
    asyncio.run(gw.router.stop())


class _FakeRemote:
    type = "openai-compat"
    name = "fake"

    async def call(self, model, messages, options=None):  # noqa: ANN001, ANN202
        self.called_model = model
        return ProviderCallResult(content="pong", model=model, tokens_in=1, tokens_out=1, latency_ms=42)

    async def aclose(self) -> None:  # noqa: ANN201
        pass


def test_providers_test_endpoint(tmp_path, monkeypatch) -> None:  # noqa: ANN001
    gw = _gw(tmp_path)
    client = TestClient(gw.app)
    fake = _FakeRemote()

    def _fake_build(cfg, key):  # noqa: ANN001, ANN202
        return fake

    monkeypatch.setattr(pa, "build_provider", _fake_build)
    with client:
        r = client.post(
            "/api/providers/key",
            json={"providerId": "mistral", "apiKey": "mg-1", "model": "mistral-small-latest"},
            headers=_h(),
        )
        assert r.status_code == 200
        t = client.post(
            "/api/providers/test",
            json={"providerId": "mistral", "model": "mistral-small-latest"},
            headers=_h(),
        )
        assert t.status_code == 200
        out = t.json()
        assert out["ok"] is True and out["latencyMs"] == 42 and out["reply"] == "pong"
        assert fake.called_model == "mistral-small-latest"

        nf = client.post("/api/providers/test", json={"providerId": "nope"}, headers=_h())
        assert nf.status_code == 404
    asyncio.run(gw.router.stop())


def test_providers_key_blocked_on_read_only(tmp_path) -> None:  # noqa: ANN001
    gw = _gw(tmp_path, read_only=True)
    client = TestClient(gw.app)
    with client:
        assert (
            client.post("/api/providers/key", json={"providerId": "openai", "apiKey": "x"}, headers=_h()).status_code
            == 403
        )
        req = client.request("DELETE", "/api/providers/key", json={"providerId": "openai"}, headers=_h())
        assert req.status_code == 403
    asyncio.run(gw.router.stop())


# ---------------------------------------------------------------------------
# model discovery — the add-key form asks the provider what it can serve
# ---------------------------------------------------------------------------


def test_models_endpoint_uses_the_stored_key(tmp_path, monkeypatch) -> None:  # noqa: ANN001
    gw = _gw(tmp_path)
    client = TestClient(gw.app)
    captured: dict = {}

    async def fake_list(kind: str, base_url: str, api_key: str) -> list[str]:
        captured.update(kind=kind, base_url=base_url, api_key=api_key)
        return ["gpt-4o", "gpt-4o-mini"]

    monkeypatch.setattr(pa, "list_models", fake_list)
    with client:
        assert client.post("/api/providers/models", json={}).status_code == 401

        added = client.post(
            "/api/providers/key",
            json={"providerId": "openai", "apiKey": "sk-secret-123", "model": "gpt-4o-mini"},
            headers=_h(),
        )
        assert added.status_code == 200

        r = client.post("/api/providers/models", json={"providerId": "openai"}, headers=_h())
        assert r.status_code == 200
        assert r.json() == {"ok": True, "models": ["gpt-4o", "gpt-4o-mini"], "count": 2}
        assert captured == {
            "kind": "openai-compat",
            "base_url": "https://api.openai.com/v1",
            "api_key": "sk-secret-123",
        }
        assert "sk-secret-123" not in r.text, "the key must never come back"

        # A key can be checked before it is saved: the ad-hoc triple wins.
        adhoc = client.post(
            "/api/providers/models",
            json={"type": "anthropic", "baseUrl": "https://api.anthropic.com", "apiKey": "sk-ant-1"},
            headers=_h(),
        )
        assert adhoc.json()["ok"] is True
        assert captured["kind"] == "anthropic" and captured["api_key"] == "sk-ant-1"

        # No key anywhere is an answer for the form, not a crash.
        no_key = client.post("/api/providers/models", json={"providerId": "mistral"}, headers=_h())
        assert no_key.status_code == 200
        assert no_key.json()["ok"] is False and "key" in no_key.json()["error"]
    asyncio.run(gw.router.stop())


def test_models_endpoint_reports_a_provider_refusal(tmp_path, monkeypatch) -> None:  # noqa: ANN001
    gw = _gw(tmp_path)
    client = TestClient(gw.app)

    async def refused(kind: str, base_url: str, api_key: str) -> list[str]:
        raise pa.DiscoveryError("the provider rejected this key (HTTP 401)")

    monkeypatch.setattr(pa, "list_models", refused)
    with client:
        r = client.post(
            "/api/providers/models",
            json={"type": "openai-compat", "baseUrl": "https://api.example/v1", "apiKey": "sk-x"},
            headers=_h(),
        )
        assert r.status_code == 200, "a refusal is a 200 {'ok': false}, like the test call"
        assert r.json() == {"ok": False, "error": "the provider rejected this key (HTTP 401)"}
    asyncio.run(gw.router.stop())


def test_models_endpoint_is_allowed_on_read_only(tmp_path, monkeypatch) -> None:  # noqa: ANN001
    """Listing models changes nothing, so a read-only gateway may still answer."""
    gw = _gw(tmp_path, read_only=True)
    client = TestClient(gw.app)

    async def fake_list(kind: str, base_url: str, api_key: str) -> list[str]:
        return ["m1"]

    monkeypatch.setattr(pa, "list_models", fake_list)
    with client:
        r = client.post(
            "/api/providers/models",
            json={"type": "openai-compat", "baseUrl": "https://api.example/v1", "apiKey": "sk-x"},
            headers=_h(),
        )
        assert r.status_code == 200 and r.json()["models"] == ["m1"]
    asyncio.run(gw.router.stop())
