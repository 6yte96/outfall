"""`outfall` with no arguments — the user journey's first step.

The bug this file exists to prevent: the default config ships
`local.modelPath = "worker"` so a fresh install fails loudly. `up` treated that
placeholder as a configured worker and tried to launch a file called `worker`,
which is exactly the kind of first-run failure a user cannot diagnose.
"""

from __future__ import annotations

import asyncio
import json
import socket

import httpx
import respx

from outfall.cli import ollama as ollama_host
from outfall.cli import up
from outfall.core.config import ConfigManager


def _config(tmp_path, local: dict | None = None) -> ConfigManager:
    body: dict = {"privacy": {"enabled": True, "mode": "redact", "blockOnCritical": True}}
    if local is not None:
        body["local"] = local
    p = tmp_path / "config.json"
    p.write_text(json.dumps(body))
    import asyncio

    return asyncio.run(ConfigManager.load(str(p)))


def test_the_placeholder_model_is_not_a_configured_worker(tmp_path) -> None:
    """A fresh install must fall through to detection, not launch `worker`."""
    config = _config(tmp_path)
    import asyncio

    assert asyncio.run(up._configured_worker(config)) is None


def test_a_completions_model_that_does_not_exist_is_not_a_worker(tmp_path) -> None:
    config = _config(
        tmp_path,
        {"provider": "completions", "modelPath": "nope-Q4_K_M.gguf", "nCtx": 4096},
    )
    import asyncio

    assert asyncio.run(up._configured_worker(config)) is None


def test_a_completions_model_that_exists_is_a_worker(tmp_path, monkeypatch) -> None:  # noqa: ANN001
    models = tmp_path / "models"
    models.mkdir()
    (models / "w.gguf").write_bytes(b"x")
    monkeypatch.setenv("OUTFALL_MODELS_DIR", str(models))
    config = _config(tmp_path, {"provider": "completions", "modelPath": "w.gguf", "nCtx": 4096})
    import asyncio

    assert asyncio.run(up._configured_worker(config)) is not None


def test_free_port_returns_something_bindable() -> None:
    port = up._free_port(18900)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", port))


def test_ollama_cloud_models_are_not_local_workers() -> None:
    """Ollama lists cloud tags beside local ones; they are answered by ollama.com.

    Picking one as the worker would send every request the product promises to
    keep local off the machine, while the host still reads 127.0.0.1 — the exact
    failure a privacy product cannot have. Both the name suffix and the reported
    `remote_host` are checked, because the name is not the only shape a runtime
    uses for the same fact.
    """
    entries = [
        {"name": "glm-5:cloud", "size": 323},
        {"name": "gpt-oss:20b-cloud", "size": 0},
        {"name": "qwen3:4b", "size": 2_500_000_000},
        {"name": "mystery:latest", "size": 1_000_000_000, "remote_host": "https://ollama.com:443"},
    ]
    assert [ollama_host.is_cloud(e) for e in entries] == [True, True, False, True]
    assert ollama_host.names(ollama_host.local_entries(entries)) == ["qwen3:4b"]


def test_autodetect_refuses_to_pick_a_cloud_only_install(monkeypatch) -> None:  # noqa: ANN001
    """With only cloud tags, `outfall` must find no worker — and name them."""
    entries = [{"name": "glm-5:cloud", "remote_host": "https://ollama.com:443"}]

    async def fake_fetch(*_a, **_k):  # noqa: ANN001, ANN202
        return entries

    monkeypatch.setattr(up.ollama, "fetch", fake_fetch)
    batch = asyncio.run(up._ollama_worker())
    assert batch == (None, ["glm-5:cloud"])


def test_autodetect_picks_a_local_model_beside_a_cloud_one(monkeypatch) -> None:  # noqa: ANN001
    entries = [
        {"name": "glm-5:cloud", "remote_host": "https://ollama.com:443"},
        {"name": "llama3.2:3b", "size": 2_000_000_000},
    ]

    async def fake_fetch(*_a, **_k):  # noqa: ANN001, ANN202
        return entries

    monkeypatch.setattr(up.ollama, "fetch", fake_fetch)
    batch = asyncio.run(up._ollama_worker())
    assert batch[0] is not None
    assert batch[0].model_path == "llama3.2:3b"
    assert batch[1] == ["glm-5:cloud"]


def test_a_configured_vllm_worker_is_recognized(tmp_path) -> None:
    """`outfall` accepts a vLLM worker configured through the runner/API."""
    model = "Qwen/Qwen3-Coder-30B-A3B-Instruct-FP8"
    config = _config(
        tmp_path,
        {
            "provider": "openai",
            "modelPath": model,
            "nCtx": 262144,
            "baseUrl": "http://127.0.0.1:8000/v1",
            "apiKey": "wk-test.ws-secret",
        },
    )
    with respx.mock:
        route = respx.get("http://127.0.0.1:8000/v1/models").mock(
            return_value=httpx.Response(200, json={"data": [{"id": model}]})
        )
        worker = asyncio.run(up._configured_worker(config))
    assert worker is not None
    assert worker.model_path == model
    assert route.calls.last.request.headers["authorization"] == "Bearer wk-test.ws-secret"
