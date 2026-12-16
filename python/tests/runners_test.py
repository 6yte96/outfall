"""Runner layer tests — hardware probe, the llama.cpp driver, smart-launch
resolution, and the dashboard control-plane endpoints.

The Ollama driver's tests are gone with the driver (`docs/history/ROADMAP.md` §0.1).
What is left of it here is deliberate: `_resolve_runner` still returns a retired
hint verbatim so `launch` can say which host was asked for, and the two refusal
tests pin that sentence.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from outfall.core.router import Outfall
from outfall.core.runners.hardware import default_n_ctx, default_n_gpu_layers, probe
from outfall.core.runners.llamacpp import LlamaCppRunner
from outfall.core.runners.manager import RunnerManager
from outfall.gateway.gateway import LlmGateway

# ---------------------------------------------------------------------------
# Hardware probe
# ---------------------------------------------------------------------------


def test_hardware_probe_gpu(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        shutil,
        "which",
        lambda name: "/usr/bin/nvidia-smi" if name == "nvidia-smi" else None,
    )

    def fake_run(cmd, **kw):  # noqa: ANN001
        class R:
            returncode = 0
            stdout = "NVIDIA GeForce RTX 4090, 24215\n"

        return R()

    monkeypatch.setattr(subprocess, "run", fake_run)
    hw = probe()
    assert hw.gpu and hw.gpu_name == "NVIDIA GeForce RTX 4090"
    assert hw.gpu_memory_gb > 20
    assert default_n_gpu_layers(hw) == -1
    assert default_n_ctx(hw) == 8192


def test_hardware_probe_cpu(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: None)
    hw = probe()
    assert not hw.gpu
    assert default_n_gpu_layers(hw) == 0
    assert default_n_ctx(hw) == 4096


# ---------------------------------------------------------------------------
# llama.cpp driver
# ---------------------------------------------------------------------------


def test_llamacpp_model_scan(tmp_path) -> None:  # noqa: ANN001
    d = tmp_path / "models"
    d.mkdir()
    (d / "qwen2.5-3b-instruct-q4_k_m.gguf").write_bytes(b"x" * 1024)
    (d / "notes.txt").write_text("not a model")
    runner = LlamaCppRunner(str(d))
    models = runner.list_models()
    assert len(models) == 1
    assert models[0]["id"] == "qwen2.5-3b-instruct-q4_k_m.gguf"
    assert models[0]["quant"] == "q4_k_m" or models[0]["quant"] == "Q4_K_M"
    assert runner.find_model("qwen2.5") is not None
    assert runner.find_model("missing") is None


def test_llamacpp_download_and_failure(tmp_path) -> None:  # noqa: ANN001
    payload = b"GGUF" * 4096

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/resolve/main/model.gguf"):
            return httpx.Response(200, content=payload, headers={"content-length": str(len(payload))})
        return httpx.Response(404)

    runner = LlamaCppRunner(str(tmp_path / "m"), http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    import asyncio

    async def run() -> None:
        path = await runner.download("unsloth/Qwen2.5-3B-GGUF", "model.gguf")
        assert path is not None and os.path.exists(str(path))
        assert open(path, "rb").read() == payload  # noqa: SIM115
        missing = await runner.download("repo/nope", "absent.gguf")
        assert missing is None

    asyncio.run(run())


def test_llamacpp_start_without_binary(tmp_path) -> None:  # noqa: ANN001
    runner = LlamaCppRunner(str(tmp_path / "m"), binary_hint="/nonexistent/llama-server")

    import asyncio

    async def run() -> None:
        assert runner.binary is None
        assert not await runner.start(str(tmp_path / "m" / "x.gguf"))

    asyncio.run(run())


# ---------------------------------------------------------------------------
# Smart-launch resolution
# ---------------------------------------------------------------------------


class _RouterStub:  # noqa: D401
    pass


def test_resolve_runner() -> None:
    """vLLM is engine 1, llama.cpp engine 2; retired hints come back verbatim.

    Auto sends a GGUF (or an Ollama-looking tag) to llama.cpp and any other
    model id to vLLM when a `vllm` binary is available. A retired hint is
    returned verbatim rather than coerced, so `launch` can say what happened.
    """
    class _NoModels:
        def find_model(self, name: str):  # noqa: ANN202
            return None

    class _NoVllm:
        binary = None

    class _HasVllm:
        binary = "/usr/bin/vllm"

    m = RunnerManager(_RouterStub())  # type: ignore[arg-type]
    m.llamacpp = _NoModels()  # type: ignore[assignment]
    m.vllm = _NoVllm()  # type: ignore[assignment]
    assert m._resolve_runner("qwen2.5-3b-q4_k_m.gguf", None) == "llama.cpp"
    assert m._resolve_runner("anything", "llama.cpp") == "llama.cpp"
    assert m._resolve_runner("anything", None) == "llama.cpp"
    assert m._resolve_runner("Qwen/Qwen3-Coder-30B-A3B-Instruct-FP8", "vllm") == "vllm"
    assert m._resolve_runner("anything", "ollama") == "ollama"
    assert m._resolve_runner("anything", "node-llama-cpp") == "node-llama-cpp"

    m.vllm = _HasVllm()  # type: ignore[assignment]
    assert m._resolve_runner("Qwen/Qwen3-Coder-30B-A3B-Instruct-FP8", None) == "vllm"
    assert m._resolve_runner("anything", "vllm") == "vllm"
    assert m._resolve_runner("x.gguf", None) == "llama.cpp"
    assert m._resolve_runner("phi4-mini:latest", None) == "llama.cpp"


# ---------------------------------------------------------------------------
# Live worker status (snapshot must reflect reality, not config presence)
# ---------------------------------------------------------------------------


class _StubCfg:
    provider = "openai"
    model_path = "qwen2.5-3b.gguf"
    n_ctx = 8192
    n_gpu_layers = -1
    base_url = "http://127.0.0.1:9999/v1"


class _StubStats:
    status = "ready"


class _StubLocal:
    model_id = "qwen2.5-3b.gguf"

    def stats(self) -> _StubStats:
        return _StubStats()


class _StubLlamacppProbe:
    def __init__(self) -> None:
        self._binary = None
        self.models_dir = "/tmp/ar-models"

    @property
    def binary(self) -> str | None:
        return self._binary

    def running(self) -> bool:
        return False

    def server_url(self) -> str | None:
        return None

    def list_models(self) -> list:
        return []

    async def aclose(self) -> None:  # noqa: ANN201
        pass


class _StubUnslothProbe:
    def __init__(self) -> None:
        self.python = None

    def available(self) -> bool:
        return False

    async def available_async(self) -> bool:
        return False

    def install_hint(self) -> list:
        return []


def _manager_with(local_obj, cfg=_StubCfg) -> RunnerManager:  # noqa: ANN001
    class _R:
        local = local_obj
        config = SimpleNamespace(local=cfg)

    m = RunnerManager(_R())  # type: ignore[arg-type]
    m.llamacpp = _StubLlamacppProbe()
    m.unsloth = _StubUnslothProbe()
    return m


def test_snapshot_worker_status_live(tmp_path, monkeypatch) -> None:  # noqa: ANN001
    import asyncio

    m = _manager_with(_StubLocal())

    async def _probe_alive() -> bool:
        return True

    async def _probe_dead() -> bool:
        return False

    async def run():
        monkeypatch.setattr(m, "_worker_alive", _probe_alive)
        snap = await m.snapshot_async()
        assert snap["worker"]["status"] == "loaded" and snap["worker"]["alive"] is True
        assert snap["worker"]["phase"] == "ready"
        assert snap["worker"]["activeModel"] == "qwen2.5-3b.gguf"

        monkeypatch.setattr(m, "_worker_alive", _probe_dead)
        snap2 = await m.snapshot_async()
        assert snap2["worker"]["status"] == "down" and snap2["worker"]["alive"] is False

    asyncio.run(run())
    asyncio.run(m.aclose())


def test_snapshot_worker_status_not_loaded(tmp_path, monkeypatch) -> None:  # noqa: ANN001
    import asyncio

    m = _manager_with(None)

    async def run():
        snap = await m.snapshot_async()
        w = snap["worker"]
        assert w["status"] == "not-loaded" and w["alive"] is False
        assert w["activeModel"] is None

    asyncio.run(run())
    asyncio.run(m.aclose())


def test_worker_alive_probes_openai_endpoint(tmp_path) -> None:  # noqa: ANN001
    import asyncio

    import respx

    cfg = _StubCfg()
    m = _manager_with(_StubLocal(), cfg)

    async def run():
        with respx.mock:
            route = respx.get("http://127.0.0.1:9999/v1/models").mock(
                return_value=httpx.Response(200, json={"data": []})
            )
            assert await m._worker_alive() is True
            assert route.called

        with respx.mock:
            respx.get("http://127.0.0.1:9999/v1/models").mock(side_effect=Exception("conn refused"))
            assert await m._worker_alive() is False

    asyncio.run(run())
    asyncio.run(m.aclose())


# ---------------------------------------------------------------------------
# Control-plane endpoints
# ---------------------------------------------------------------------------


async def _router(tmp_path) -> Outfall:  # noqa: ANN001
    cfg = {
        "knowledge": {"dir": str(tmp_path / "k"), "topK": 3, "maxNotes": 10, "stalenessDays": 30},
        "privacy": {"enabled": True, "mode": "rewrite", "blockOnCritical": True},
    }
    p = str(tmp_path / "config.json")
    with open(p, "w") as f:
        json.dump(cfg, f)
    return await Outfall.init(p)


def _snapshot() -> dict:
    return {
        "hardware": {"gpu": False, "cpuCores": 4},
        "runners": [],
        "models": [],
        "tasks": {},
        "worker": {"provider": "completions", "status": "not-loaded"},
        "readOnly": False,
    }


class _StubRunners:  # noqa: D401
    """Hermetic manager — no real daemons or binaries touched."""

    async def snapshot_async(self) -> dict:
        return _snapshot()

    async def launch(
        self,
        model_id: str,
        runner_hint: str | None = None,
        n_ctx: int | None = None,
        n_gpu_layers: int | None = None,
        **extra: Any,
    ) -> dict:
        self.last_launch = {
            "model": model_id,
            "runner": runner_hint,
            "nCtx": n_ctx,
            "nGpuLayers": n_gpu_layers,
            **extra,
        }
        if model_id in ("ok-model", "vllm-model"):
            return {"ok": True, "runner": runner_hint or "llama.cpp"}
        return {"ok": False, "error": f"model '{model_id}' not found"}

    async def boot(self, runner: str) -> dict:
        if runner in ("llama.cpp", "vllm"):
            return {"ok": True, "runner": runner, "binary": f"/fake/{runner}"}
        return {"ok": False, "error": f"unknown runner '{runner}'"}

    async def stop(self) -> dict:
        return {"ok": True}

    async def download_model_url(self, url: str) -> dict:
        return {"ok": True, "model": url.split("/")[-1]}

    def register_model_file(self, path: str) -> dict:
        if not os.path.isfile(path):
            return {"ok": False, "error": f"file not found: {path}"}
        return {"ok": True, "model": os.path.basename(path)}

    async def connect_endpoint(
        self,
        base_url: str,
        model: str,
        api_key: str | None = None,
        n_ctx: int | None = None,
    ) -> dict:
        if not (base_url.startswith("http://") or base_url.startswith("https://")):
            return {"ok": False, "error": "bad scheme"}
        return {"ok": True, "runner": "openai-endpoint", "worker": model}

    async def acquire_runtime(self, params: dict | None = None, on_progress=None) -> dict:  # noqa: ANN001
        """No network and no binary: the endpoint's own validation is the subject."""
        if (params or {}).get("download") is False:
            return {
                "ok": False,
                "reason": "no usable llama-server was found and downloading is disabled",
                "tried": [],
                "target": "linux / x64 / avx2 / cpu-only",
            }
        return {"ok": True, "binary": "/usr/bin/llama-server", "source": "system", "target": "stub"}


def _gateway_with_stub(tmp_path, **kw) -> LlmGateway:  # noqa: ANN001
    import asyncio

    router = asyncio.run(_router(tmp_path))
    gw = LlmGateway(router, port=0, auth_token="t", **kw)
    gw.runners = _StubRunners()  # type: ignore[assignment]
    return gw


def test_runners_endpoint_snapshot(tmp_path) -> None:  # noqa: ANN001
    gw = _gateway_with_stub(tmp_path)
    with TestClient(gw.app) as client:
        assert client.get("/api/runners").status_code == 401
        r = client.get("/api/runners", headers={"Authorization": "Bearer t"})
        assert r.status_code == 200
        body = r.json()
        assert "hardware" in body and "runners" in body and "models" in body
        assert body["readOnly"] is False
    import asyncio

    asyncio.run(gw.router.stop())


def test_runners_endpoint_validation(tmp_path) -> None:  # noqa: ANN001
    gw = _gateway_with_stub(tmp_path)
    with TestClient(gw.app) as client:
        h = {"Authorization": "Bearer t"}
        assert client.post("/api/models/download", json={"repo": "a/b"}, headers=h).status_code == 400
        assert client.post("/api/runner/launch", json={"model": "ok-model"}, headers=h).status_code == 200
        assert client.post("/api/runner/launch", json={"model": "nope.gguf"}, headers=h).status_code == 400
    import asyncio

    asyncio.run(gw.router.stop())


def test_runner_launch_accepts_vllm_options(tmp_path) -> None:  # noqa: ANN001
    gw = _gateway_with_stub(tmp_path)
    with TestClient(gw.app) as client:
        h = {"Authorization": "Bearer t"}
        r = client.post(
            "/api/runner/launch",
            json={
                "model": "vllm-model",
                "runner": "vllm",
                "nCtx": 262144,
                "toolParser": "qwen3_xml",
                "kvDtype": "fp8",
                "tensorParallel": 2,
            },
            headers=h,
        )
        assert r.status_code == 200, r.text
        got = gw.runners.last_launch  # type: ignore[attr-defined]
        assert got["runner"] == "vllm"
        assert got["nCtx"] == 262144
        assert got["tool_parser"] == "qwen3_xml"
        assert got["kv_dtype"] == "fp8"
        assert got["tensor_parallel"] == 2
        assert client.post("/api/runner/launch", json={"model": "x", "tensorParallel": 0}, headers=h).status_code == 400
        true_tp = client.post("/api/runner/launch", json={"model": "x", "tensorParallel": True}, headers=h)
        assert true_tp.status_code == 400
        bad_parser = client.post("/api/runner/launch", json={"model": "x", "toolParser": 5}, headers=h)
        assert bad_parser.status_code == 400
        bad_kv = client.post("/api/runner/launch", json={"model": "x", "kvDtype": 5}, headers=h)
        assert bad_kv.status_code == 400
    import asyncio

    asyncio.run(gw.router.stop())


def test_runner_boot_accepts_the_two_engines(tmp_path) -> None:  # noqa: ANN001
    gw = _gateway_with_stub(tmp_path)
    with TestClient(gw.app) as client:
        h = {"Authorization": "Bearer t"}
        assert client.post("/api/runners/boot", json={"runner": "vllm"}, headers=h).status_code == 200
        assert client.post("/api/runners/boot", json={"runner": "llama.cpp"}, headers=h).status_code == 200
        assert client.post("/api/runners/boot", json={"runner": "ollama"}, headers=h).status_code == 400
    import asyncio

    asyncio.run(gw.router.stop())


def test_the_runner_log_tails_vllm(tmp_path) -> None:  # noqa: ANN001
    gw = _gateway_with_stub(tmp_path)

    class _WithVllmLog:
        def tail_log(self, lines: int = 200) -> list[str]:
            return ["vllm loading weights", "second line"][-lines:]

    gw.runners.vllm = _WithVllmLog()  # type: ignore[attr-defined]
    with TestClient(gw.app) as client:
        h = {"Authorization": "Bearer t"}
        r = client.get("/api/runners/log?runner=vllm", headers=h)
        assert r.status_code == 200
        body = r.json()
        assert body["runner"] == "vllm"
        assert body["lines"][0] == "vllm loading weights"
    import asyncio

    asyncio.run(gw.router.stop())


def test_the_ollama_only_endpoints_are_gone(tmp_path) -> None:  # noqa: ANN001
    """`/api/models/pull` and `/api/runners/daemon` were Ollama and nothing else.

    A pull reaches the Ollama library; a daemon boot/stop/restart manages the
    Ollama process. With one worker host there is nothing behind either, and an
    endpoint that answers 400 forever is worse than one that is not there —
    `docs/history/ROADMAP.md` §0.1.
    """
    gw = _gateway_with_stub(tmp_path)
    with TestClient(gw.app) as client:
        h = {"Authorization": "Bearer t"}
        assert client.post("/api/models/pull", json={"model": "qwen2.5:3b"}, headers=h).status_code == 404
        daemon = client.post("/api/runners/daemon", json={"runner": "ollama", "action": "stop"}, headers=h)
        assert daemon.status_code == 404
    import asyncio

    asyncio.run(gw.router.stop())


def test_the_runner_log_tails_llama_server(tmp_path) -> None:  # noqa: ANN001
    """The log endpoint outlived its backend, so it was repointed, not deleted.

    It is the diagnostic path for "the server says it is up and requests hang",
    and llama-server writes the only record of why a GGUF was refused.
    """
    gw = _gateway_with_stub(tmp_path)
    log = tmp_path / "llama-server-8899.log"
    log.write_text("llama_model_load: error loading model\nsecond line\n", encoding="utf-8")

    class _WithLog:
        log_path = str(log)

        def tail_log(self, lines: int = 200) -> list[str]:
            return log.read_text(encoding="utf-8").splitlines()[-lines:]

    gw.runners.llamacpp = _WithLog()  # type: ignore[attr-defined]
    with TestClient(gw.app) as client:
        h = {"Authorization": "Bearer t"}
        r = client.get("/api/runners/log", headers=h)
        assert r.status_code == 200
        body = r.json()
        assert body["runner"] == "llama.cpp"
        assert "error loading model" in body["lines"][0]

        other = client.get("/api/runners/log?runner=ollama", headers=h).json()
        assert other["lines"] == [] and "no managed log" in other["note"]
    import asyncio

    asyncio.run(gw.router.stop())


def test_runners_read_only_blocked(tmp_path) -> None:  # noqa: ANN001
    gw = _gateway_with_stub(tmp_path, read_only=True)
    with TestClient(gw.app) as client:
        h = {"Authorization": "Bearer t"}
        assert client.get("/api/runners", headers=h).status_code == 200
        assert client.post("/api/runner/launch", json={"model": "x"}, headers=h).status_code == 403
        assert client.post("/api/models/download", json={"repo": "a/b", "file": "c.gguf"}, headers=h).status_code == 403
    import asyncio

    asyncio.run(gw.router.stop())


def test_llamacpp_launch_patches_a_completion_host(tmp_path) -> None:  # noqa: ANN001
    """The launch patch must name a *completion* host, not a chat endpoint.

    This path used to apply `provider: "openai"` — llama-server's chat endpoint,
    which templates the tools block so the worker answers with prose
    (docs/WORKER-CONTRACT.md §3). Nothing asserted it, so the default launch
    path was wrong and the whole suite stayed green.
    """
    import asyncio

    applied: list[dict] = []

    class StubRouter:  # noqa: D401
        local = None
        config = None

        async def apply_config(self, patch: dict) -> None:
            applied.append(patch)

    models_dir = tmp_path / "models"
    models_dir.mkdir()
    gguf = models_dir / "phi4-mini-q4_k_m.gguf"
    gguf.write_bytes(b"GGUF")

    m = RunnerManager(StubRouter())  # type: ignore[arg-type]
    m.llamacpp = LlamaCppRunner(str(models_dir))  # type: ignore[assignment]

    class FakeServer:
        binary = "/usr/bin/llama-server"

        def find_model(self, model_id: str):  # noqa: ANN202
            return {"id": gguf.name, "path": str(gguf)}

        @staticmethod
        def free_port() -> int:
            return 8899

        async def start(self, *a, **k) -> bool:  # noqa: ANN002, ANN003
            return True

    m.llamacpp = FakeServer()  # type: ignore[assignment]

    async def run() -> dict:
        return await m.launch(gguf.name, "llama.cpp", n_ctx=4096, n_gpu_layers=0)

    out = asyncio.run(run())
    assert out["ok"] is True
    assert applied == [
        {
            "local": {
                "provider": "completions",
                "modelPath": gguf.name,
                "nCtx": 4096,
                "nGpuLayers": 0,
                "baseUrl": "http://127.0.0.1:8899/v1",
            }
        }
    ]


def test_a_retired_runner_is_refused_with_a_reason() -> None:
    """Asking for Ollama gets a sentence, not a silently different host."""
    import asyncio

    m = RunnerManager(_RouterStub())  # type: ignore[arg-type]
    out = asyncio.run(m.launch("qwen2.5:3b", "ollama"))
    assert out["ok"] is False
    assert "no longer a worker host" in out["error"]
    assert "WORKER-CONTRACT.md" in out["error"]


def test_an_ollama_tag_is_refused_as_a_gguf() -> None:
    """`phi4-mini:latest` is a registry name; llama.cpp loads files."""
    import asyncio

    m = RunnerManager(_RouterStub())  # type: ignore[arg-type]
    out = asyncio.run(m.launch("phi4-mini:latest", None))
    assert out["ok"] is False
    assert "looks like an Ollama tag" in out["error"]


def test_download_url_streams_gguf(tmp_path) -> None:  # noqa: ANN001
    """A direct .gguf URL streams into the models dir via the runner driver."""
    import asyncio

    async def run():
        lc = LlamaCppRunner(
            str(tmp_path / "models"),
            http=httpx.AsyncClient(
                transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"GGUF-DATA" * 1024))
            ),
        )
        progress: list[tuple[int, str]] = []
        path = await lc.download_url(
            "https://example.com/models/qwen.q4_k_m.gguf",
            lambda p, s: progress.append((p, s)),
        )
        assert path is not None and os.path.basename(path) == "qwen.q4_k_m.gguf"
        with open(path, "rb") as f:
            assert f.read() == b"GGUF-DATA" * 1024
        assert progress and progress[-1][0] == 100
        await lc.aclose()

    asyncio.run(run())


def test_a_redirect_does_not_get_to_name_the_file(tmp_path) -> None:  # noqa: ANN001
    """What `outfall init` actually saved on a Colab T4.

    Hugging Face resolves a `.gguf` link to a CDN path whose basename is the
    blob's SHA-256, and the destination was computed from the *final* hop — so
    the worker landed as `a76437bf…ffa0.gguf` and the model library, the config
    and every log line showed 64 hex characters where a name belongs. Naming
    from the requested URL is also the safer rule: a redirect should not choose
    a filename on this disk.
    """
    import asyncio

    blob = "a76437bf7f769e2366be97a14d1fdd2163f5a49838764ea6834e427102b3ffa0"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("Phi-4-mini-instruct-Q4_K_M.gguf"):
            # Same host: each hop is re-validated against DNS, and the point
            # here is the *basename* of the final URL, not its host.
            return httpx.Response(302, headers={"location": f"https://example.com/xet/{blob}"})
        return httpx.Response(200, content=b"GGUF-DATA")

    async def run():
        lc = LlamaCppRunner(
            str(tmp_path / "models"),
            http=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        )
        path = await lc.download_url("https://example.com/repo/Phi-4-mini-instruct-Q4_K_M.gguf")
        assert path is not None
        assert os.path.basename(path) == "Phi-4-mini-instruct-Q4_K_M.gguf", os.path.basename(path)
        assert blob not in path
        await lc.aclose()

    asyncio.run(run())


def test_register_model_file_links_and_validates(tmp_path) -> None:  # noqa: ANN001
    import asyncio

    src = tmp_path / "models" / "external-file.gguf"
    src.parent.mkdir(parents=True)
    src.write_bytes(b"x" * 16)
    models_dir = tmp_path / "lib"
    models_dir.mkdir()

    class StubRouter:  # noqa: D401
        local = None
        config = None

        async def apply_config(self, patch: dict) -> None:
            pass

    m = RunnerManager(StubRouter())  # type: ignore[arg-type]
    m.llamacpp = LlamaCppRunner(str(models_dir))  # type: ignore[assignment]  # noqa: ERA001

    out = m.register_model_file(str(src))
    assert out["ok"] is True and out["model"] == "external-file.gguf"
    listed = m.llamacpp.list_models()
    assert [x["id"] for x in listed] == ["external-file.gguf"]

    bad = m.register_model_file(str(tmp_path / "nope.gguf"))
    assert bad["ok"] is False
    wrong = m.register_model_file(str(tmp_path / "models" / "ext" / ".." / ".." / "other.txt"))
    assert wrong["ok"] is False

    async def close() -> None:
        await m.llamacpp.aclose()

    asyncio.run(close())


def test_delete_model_removes_link_not_target(tmp_path) -> None:  # noqa: ANN001
    """Deleting a registered GGUF must free the managed-dir entry, never the
    original file it points at — a web UI deleting the user's weights elsewhere
    on disk would be an unforgivable side effect."""
    import asyncio

    src = tmp_path / "weights" / "precious.gguf"
    src.parent.mkdir(parents=True)
    src.write_bytes(b"x" * 32)
    models_dir = tmp_path / "lib"
    models_dir.mkdir()

    class StubRouter:  # noqa: D401
        local = None
        config = None

        async def apply_config(self, patch: dict) -> None:
            pass

    m = RunnerManager(StubRouter())  # type: ignore[arg-type]
    m.llamacpp = LlamaCppRunner(str(models_dir))  # type: ignore[assignment]  # noqa: ERA001

    out = m.register_model_file(str(src))
    assert out["ok"] is True
    res = asyncio.run(m.delete_model("precious.gguf", "llama.cpp"))
    assert res["ok"] is True
    assert not (models_dir / "precious.gguf").exists()
    assert src.exists(), "the original weights outside the models dir must survive"

    (models_dir / "junk.gguf").write_bytes(b"y" * 64)
    res2 = asyncio.run(m.delete_model("junk.gguf", "llama.cpp"))
    assert res2["ok"] is True and res2["freedBytes"] == 64
    assert not (models_dir / "junk.gguf").exists()

    res3 = asyncio.run(m.delete_model("nope.gguf", "llama.cpp"))
    assert res3["ok"] is False

    asyncio.run(m.llamacpp.aclose())


def test_connect_endpoint_applies_a_completion_host_patch() -> None:  # noqa: ANN001
    """Connecting an endpoint wires a *completion* host with that base URL.

    It used to wire `provider: "openai"` — a chat endpoint — so pointing the
    worker at your own llama.cpp / vLLM / TGI box could never relay a tool call.
    No network is touched.
    """
    import asyncio

    applied: list[dict] = []

    class StubRouter:  # noqa: D401
        config = None
        _local = None

        @property
        def local(self):  # type: ignore[override]  # noqa: ANN201
            return self._local

        async def apply_config(self, patch: dict) -> None:
            applied.append(patch)
            self._local = type("W", (), {"model_id": patch["local"]["modelPath"]})()

    m = RunnerManager(StubRouter())  # type: ignore[arg-type]

    async def run() -> dict:
        return await m.connect_endpoint("https://api.example.com/v1/", "gpt-4o-mini", api_key="sk-x", n_ctx=2048)

    out = asyncio.run(run())
    assert out["ok"] is True and out["runner"] == "openai-endpoint"
    assert out["worker"] == "gpt-4o-mini"
    patch = applied[0]["local"]
    assert patch["provider"] == "completions"
    assert patch["baseUrl"] == "https://api.example.com/v1"
    assert patch["modelPath"] == "gpt-4o-mini"
    assert patch["apiKey"] == "sk-x"

    async def bad() -> dict:
        return await m.connect_endpoint("ftp://nope", "x")

    out_bad = asyncio.run(bad())
    assert out_bad["ok"] is False


def test_new_loading_endpoints_validation(tmp_path) -> None:  # noqa: ANN001
    """download-url / register / worker-connect validation via the gateway."""
    gw = _gateway_with_stub(tmp_path)
    with TestClient(gw.app) as client:
        h = {"Authorization": "Bearer t"}
        assert client.post("/api/models/download-url", json={}, headers=h).status_code == 400
        assert client.post("/api/models/download-url", json={"url": "ftp://x/y.gguf"}, headers=h).status_code == 400
        assert client.post("/api/models/register", json={}, headers=h).status_code == 400
        assert (
            client.post("/api/models/register", json={"path": str(tmp_path / "no.gguf")}, headers=h).status_code == 400
        )
        assert (
            client.post("/api/worker/connect", json={"baseUrl": "ftp://x", "model": "m"}, headers=h).status_code == 400
        )
        assert (
            client.post(
                "/api/worker/connect", json={"baseUrl": "https://api.example.com/v1", "model": "gpt-4o-mini"}, headers=h
            ).status_code
            == 200
        )
    import asyncio

    asyncio.run(gw.router.stop())


def test_runtime_acquire_endpoint_validates_and_refuses_unknown_fields(tmp_path, monkeypatch) -> None:  # noqa: ANN001
    """`POST /api/runtime/acquire` — the dashboard's path to a llama-server.

    Unknown fields are refused rather than dropped, the same rule the codespace
    endpoints follow: a silently ignored `accelerator` would hand back a CPU
    build and report success.
    """
    # No binary discoverable, so the call reaches a definite failure fast
    # instead of depending on what this machine happens to have installed.
    monkeypatch.setenv("PATH", "")
    monkeypatch.delenv("OUTFALL_LLAMACPP_BIN", raising=False)

    gw = _gateway_with_stub(tmp_path)
    with TestClient(gw.app) as client:
        h = {"Authorization": "Bearer t"}

        # auth is required like every other control-plane route
        assert client.post("/api/runtime/acquire", json={}).status_code in (401, 403)

        assert client.post("/api/runtime/acquire", json={"turbo": True}, headers=h).status_code == 400
        assert client.post("/api/runtime/acquire", json={"accelerator": "tpu"}, headers=h).status_code == 400
        assert client.post("/api/runtime/acquire", json={"build": 11724}, headers=h).status_code == 400
        assert client.post("/api/runtime/acquire", json={"download": "yes"}, headers=h).status_code == 400

        # A valid request that cannot succeed answers 400 with a reason, not 500.
        res = client.post("/api/runtime/acquire", json={"download": False}, headers=h)
        assert res.status_code == 400
        body = res.json()
        assert body["ok"] is False
        assert body["reason"]
        assert body["target"]

    import asyncio

    asyncio.run(gw.router.stop())


def test_quit_endpoint_invokes_callback(tmp_path) -> None:  # noqa: ANN001
    """POST /api/quit requires auth and fires the gateway's on_quit hook."""
    import asyncio

    router = asyncio.run(_router(tmp_path))

    fired: list[bool] = []
    gw = LlmGateway(router, port=0, auth_token="t", on_quit=lambda: fired.append(True))
    with TestClient(gw.app) as client:
        assert client.post("/api/quit", json={}).status_code == 401
        r = client.post("/api/quit", json={}, headers={"Authorization": "Bearer t"})
        assert r.status_code == 200
        assert r.json()["ok"] is True
        assert fired == [True]

    gw_no = LlmGateway(router, port=0, auth_token="t")
    with TestClient(gw_no.app) as client:
        r = client.post("/api/quit", json={}, headers={"Authorization": "Bearer t"})
        assert r.status_code == 400

    asyncio.run(router.stop())


# ---------------------------------------------------------------------------
# Task ledger durability
# ---------------------------------------------------------------------------


def test_task_ledger_survives_a_restart_as_interrupted(tmp_path) -> None:  # noqa: ANN001
    """A restart must not silently vaporise an in-flight transfer.

    Only active tasks are persisted — those are the ones a restart can strand.
    On the next boot they surface as `interrupted` so the dashboard can say
    what happened instead of showing an empty list.
    """

    class _R:
        local = None
        config = SimpleNamespace(local=None)

    state = str(tmp_path / "runner-tasks.json")
    m1 = RunnerManager(_R(), state_path=state)  # type: ignore[arg-type]
    m1._task("download:model.gguf", 42, "downloading", detail="1.2 GB / 2.8 GB")

    m2 = RunnerManager(_R(), state_path=state)  # type: ignore[arg-type]
    task = m2.tasks["download:model.gguf"]
    assert task["status"] == "interrupted"
    assert task["done"] is True
    assert "gateway restarted" in task["detail"]


def test_finished_tasks_are_not_persisted(tmp_path) -> None:  # noqa: ANN001
    """The ledger is for recovery, not history: done tasks are UI, not state."""

    class _R:
        local = None
        config = SimpleNamespace(local=None)

    state = str(tmp_path / "runner-tasks.json")
    m1 = RunnerManager(_R(), state_path=state)  # type: ignore[arg-type]
    m1._task("pull:phi", 100, "done", detail="ok", done=True)
    assert RunnerManager(_R(), state_path=state).tasks == {}  # type: ignore[arg-type]


def test_task_ledger_is_off_without_a_state_path(tmp_path) -> None:  # noqa: ANN001
    """Persistence is opt-in — tests and library constructions stay in-memory."""

    class _R:
        local = None
        config = SimpleNamespace(local=None)

    m = RunnerManager(_R())  # type: ignore[arg-type]
    m._task("download:x", 1, "downloading")
    assert not list(tmp_path.glob("*.json"))


async def test_probe_async_does_not_block_the_event_loop(monkeypatch) -> None:
    """`nvidia-smi` can take seconds; it must run off the loop.

    The hardware probe used to be called synchronously from async handlers, so
    a dashboard refresh froze every in-flight streaming completion.
    """
    import asyncio
    import contextlib
    import time

    from outfall.core.runners import hardware

    def slow_probe():
        time.sleep(0.15)
        return hardware.HardwareProbe(cpu_cores=4)

    monkeypatch.setattr(hardware, "probe", slow_probe)
    monkeypatch.setattr(hardware, "_hw_cached", None)

    ticks = 0

    async def ticker() -> None:
        nonlocal ticks
        while True:
            ticks += 1
            await asyncio.sleep(0.005)

    task = asyncio.create_task(ticker())
    try:
        hw = await hardware.probe_async(max_age=0)
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task
    assert hw.cpu_cores == 4
    assert ticks >= 10, "the loop should keep running while the probe is in a thread"
