"""First-run setup layer tests — marker flow, installers (hermetic, no real
downloads/installs), catalogs, and the setup API surface."""

from __future__ import annotations

import io
import json
import os
import zipfile

import pytest
from fastapi.testclient import TestClient

from outfall.core.runners.llamacpp import LlamaCppRunner
from outfall.core.runners.setup import GGFUF_CATALOG, OLLAMA_CATALOG, UNSLOTH_CATALOG, SetupManager
from outfall.gateway.gateway import LlmGateway

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


class _Ledger:
    def __init__(self) -> None:
        self.tasks: dict = {}

    def _task(self, key: str, pct: int, status: str, detail: str = "", done: bool = False) -> None:
        self.tasks[key] = {"key": key, "pct": pct, "status": status, "detail": detail, "done": done}


class _FakeOllama:
    base_url = "http://127.0.0.1:11434"

    def __init__(self, binary: str | None = None, up: bool = False) -> None:
        self._binary = binary
        self._up = up

    @property
    def binary(self) -> str | None:
        return self._binary

    async def is_up(self, *_a, **_k) -> bool:  # noqa: ANN002, ANN003
        return self._up


class _FakeUnsloth:
    def __init__(self, ok: bool = False) -> None:
        self._ok = ok
        self.python = "/usr/bin/python3"

    def available(self) -> bool:
        return self._ok

    async def available_async(self) -> bool:
        return self._ok


class _StubManager:
    def __init__(self, tmp_path, *, ollama_bin=None, ollama_up=False, llama_bin=None, unsloth_ok=False) -> None:
        self.ledger = _Ledger()
        self.ollama = _FakeOllama(ollama_bin, ollama_up)
        self.llamacpp = LlamaCppRunner(str(tmp_path / "models"))
        if llama_bin:
            self.llamacpp._binary_hint = llama_bin  # type: ignore[attr-defined]
        self.unsloth = _FakeUnsloth(unsloth_ok)

    def _task(self, key: str, pct: int, status: str, detail: str = "", done: bool = False) -> None:
        self.ledger._task(key, pct, status, detail, done)


# ---------------------------------------------------------------------------
# marker flow
# ---------------------------------------------------------------------------


def test_marker_flow(tmp_path) -> None:  # noqa: ANN001
    import asyncio

    sm = SetupManager(_StubManager(tmp_path), setup_dir=str(tmp_path / "setup"))

    async def run():
        assert sm.first_run() is True
        out = await sm.complete("ollama", "qwen2.5:3b")
        assert out["ok"] is True and out["model"] == "qwen2.5:3b"
        assert sm.first_run() is False
        chosen = sm.chosen()
        assert chosen["provider"] == "ollama" and chosen["model"] == "qwen2.5:3b" and chosen["skipped"] is False
        await sm.complete(skipped=True)
        assert sm.chosen()["skipped"] is True

    asyncio.run(run())


# ---------------------------------------------------------------------------
# installers (hermetic — fetch/run are faked)
# ---------------------------------------------------------------------------


def test_install_ollama_skips_when_installed(tmp_path) -> None:  # noqa: ANN001
    import asyncio

    m = _StubManager(tmp_path, ollama_bin="/usr/bin/ollama")
    sm = SetupManager(m, setup_dir=str(tmp_path / "setup"))

    async def run():
        out = await sm.install("ollama")
        assert out["ok"] is True
        assert m.ledger.tasks["setup::ollama"]["status"] == "done"

    asyncio.run(run())


def test_install_ollama_runs_downloaded_script(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: ANN001
    import asyncio

    m = _StubManager(tmp_path)
    sm = SetupManager(m, setup_dir=str(tmp_path / "setup"))
    ran: list[list[str]] = []

    async def fake_fetch(url: str, timeout: float = 45.0) -> bytes:
        assert url == "https://ollama.com/install.sh"
        return b"#!/bin/sh\necho installing\n"

    async def fake_run(cmd: list[str], *, timeout: float = 900.0, env: dict | None = None) -> tuple[int, str]:
        ran.append(cmd)
        assert cmd[0] == "sh"
        return 0, "ok"

    monkeypatch.setattr(sm, "_fetch", fake_fetch)
    monkeypatch.setattr(sm, "_run", fake_run)

    async def run():
        out = await sm.install("ollama")
        assert out["ok"] is True
        assert any(cmd and cmd[0] == "sh" for cmd in ran)

    asyncio.run(run())


def test_install_ollama_reports_installer_failure(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: ANN001
    import asyncio

    m = _StubManager(tmp_path)
    sm = SetupManager(m, setup_dir=str(tmp_path / "setup"))

    async def fake_fetch(url: str, timeout: float = 45.0) -> bytes:
        return b"#!/bin/sh\n"

    async def fake_run(cmd: list[str], *, timeout: float = 900.0, env: dict | None = None) -> tuple[int, str]:
        return 1, "need root"

    monkeypatch.setattr(sm, "_fetch", fake_fetch)
    monkeypatch.setattr(sm, "_run", fake_run)

    async def run():
        out = await sm.install("ollama")
        assert out["ok"] is False and "installer failed" in out["error"]

    asyncio.run(run())


def test_install_llamacpp_downloads_release(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: ANN001
    import asyncio

    m = _StubManager(tmp_path)
    sm = SetupManager(m, setup_dir=str(tmp_path / "setup"))

    def make_zip() -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            z.writestr("bin/llama-server", b"#! /bin/sh\n")
        return buf.getvalue()

    wanted = {"https://api.github.com/repos/ggml-org/llama.cpp/releases/latest"}

    async def fake_fetch(url: str, timeout: float = 45.0) -> bytes:
        if url in wanted:
            return json.dumps(
                {
                    "tag_name": "b4752",
                    "assets": [
                        {
                            "name": "llama-b4752-bin-ubuntu-x64.zip",
                            "browser_download_url": "https://github.com/ggml-org/llama.cpp/releases/download/b4752/llama-b4752-bin-ubuntu-x64.zip",
                        }
                    ],
                }
            ).encode()
        return make_zip()

    monkeypatch.setattr(sm, "_fetch", fake_fetch)

    async def run():
        out = await sm.install("llama.cpp")
        assert out["ok"] is True
        assert m.llamacpp.binary is not None and m.llamacpp.binary.endswith("llama-server")
        assert os.path.isfile(m.llamacpp.binary if m.llamacpp.binary else "")

    asyncio.run(run())


def test_setup_state_detects_providers(tmp_path) -> None:  # noqa: ANN001
    import asyncio

    m = _StubManager(tmp_path, ollama_bin=None, llama_bin=None, unsloth_ok=False)
    sm = SetupManager(m, setup_dir=str(tmp_path / "setup"))

    async def run():
        st = await sm.state()
        assert st["firstRun"] is True
        ids = [p["id"] for p in st["providers"]]
        assert ids == ["ollama", "llama.cpp", "unsloth"]
        by_id = {p["id"]: p for p in st["providers"]}
        assert by_id["ollama"]["installed"] is False
        assert by_id["llama.cpp"]["installed"] is False
        assert by_id["unsloth"]["installed"] is False
        assert st["catalog"]["ollama"] and st["catalog"]["gguf"] and st["catalog"]["unsloth"]

    asyncio.run(run())


def test_catalogs_are_well_formed() -> None:  # noqa: ANN001
    for slug, cat in (("ollama", OLLAMA_CATALOG), ("gguf", GGFUF_CATALOG), ("unsloth", UNSLOTH_CATALOG)):
        assert cat, slug
        for e in cat:
            assert e.get("id") and e.get("size")
        if slug == "ollama":
            assert all(":" in e["id"] for e in cat)
        else:
            assert all(e.get("repo") for e in cat)
        if slug == "gguf":
            assert all(e.get("file") and e["file"].endswith(".gguf") for e in cat)


# ---------------------------------------------------------------------------
# API surface
# ---------------------------------------------------------------------------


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
    import asyncio

    router = asyncio.run(_router(tmp_path))
    gw = LlmGateway(router, port=0, auth_token="t", **kw)
    gw.setup.dir = str(tmp_path / "setup")  # type: ignore[attr-defined]
    return gw


def test_setup_api_auth_and_shape(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: ANN001

    gw = _gw(tmp_path)

    async def fake_state():
        return {"firstRun": True, "chosen": None, "providers": [], "catalog": {}, "readOnly": False}

    monkeypatch.setattr(gw.setup, "state", fake_state)

    async def fake_install(provider: str) -> dict:
        return {"ok": True, "provider": provider}

    monkeypatch.setattr(gw.setup, "install", fake_install)

    with TestClient(gw.app) as client:
        assert client.get("/api/setup").status_code == 401
        r = client.get("/api/setup", headers={"Authorization": "Bearer t"})
        assert r.status_code == 200
        body = r.json()
        assert body["firstRun"] is True and "catalog" in body and "providers" in body

        assert client.post("/api/setup/install", json={}, headers={"Authorization": "Bearer t"}).status_code == 400
        assert (
            client.post(
                "/api/setup/install", json={"provider": "nope"}, headers={"Authorization": "Bearer t"}
            ).status_code
            == 400
        )
        assert (
            client.post(
                "/api/setup/install", json={"provider": "ollama"}, headers={"Authorization": "Bearer t"}
            ).status_code
            == 409
        )
        assert (
            client.post(
                "/api/setup/install",
                json={"provider": "ollama"},
                headers={"Authorization": "Bearer t", "x-confirm-danger": "true"},
            ).status_code
            == 200
        )

    import asyncio as _a

    _a.run(gw.router.stop())


def test_setup_complete_writes_marker(tmp_path) -> None:  # noqa: ANN001
    gw = _gw(tmp_path)
    with TestClient(gw.app) as client:
        h = {"Authorization": "Bearer t"}
        r = client.post("/api/setup/complete", json={"provider": "ollama", "model": "qwen2.5:1.5b"}, headers=h)
        assert r.status_code == 200
        assert r.json()["ok"] is True
        assert gw.setup.first_run() is False
        assert gw.setup.chosen()["model"] == "qwen2.5:1.5b"
        r2 = client.post("/api/setup/complete", json={"skipped": True}, headers=h)
        assert r2.status_code == 200 and r2.json()["skipped"] is True
        assert gw.setup.first_run() is False


def test_setup_install_blocked_on_read_only(tmp_path) -> None:  # noqa: ANN001
    import asyncio

    gw = _gw(tmp_path, read_only=True)
    with TestClient(gw.app) as client:
        h = {"Authorization": "Bearer t"}
        assert client.post("/api/setup/install", json={"provider": "ollama"}, headers=h).status_code == 403
        assert client.post("/api/setup/complete", json={"skipped": True}, headers=h).status_code == 403
    asyncio.run(gw.router.stop())
