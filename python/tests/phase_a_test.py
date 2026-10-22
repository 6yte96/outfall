"""Phase A — fail loudly: contradictory worker config, hard config errors,
and setup being the single source of truth."""

from __future__ import annotations

import json

import pytest

from outfall.contracts import LocalModelConfig
from outfall.contracts.types import DEFAULT_WORKER_BASE_URL
from outfall.core.config import ConfigError, ConfigManager


def _write(tmp_path, payload) -> str:
    p = tmp_path / "config.json"
    p.write_text(json.dumps(payload))
    return str(p)


def _base(local: dict) -> dict:
    return {
        "local": local,
        "providers": [],
        "delegation": {
            "targets": [],
            "fallback": [],
            "defaults": {"maxCost": 0.1, "maxIterations": 3, "timeoutSec": 120},
        },
        "privacy": {"enabled": True, "mode": "redact"},
        "tools": {"cwd": "/tmp", "allowList": []},
        "legacyDelegation": False,
    }


# ---------------------------------------------------------------------------
# a worker host that cannot serve the contract is rejected
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("provider", ["ollama", "node-llama-cpp"])
def test_a_templating_worker_host_is_refused(provider):
    """One runner: llama.cpp behind "completions" (docs/ROADMAP.md §0.1).

    Both of these apply their own chat template to the tools block, so the
    worker answers with prose instead of a call (docs/WORKER-CONTRACT.md §3).
    They are refused at config load rather than discovered at the first tool
    turn.
    """
    with pytest.raises(ValueError, match="no longer supported as a worker host"):
        LocalModelConfig(provider=provider, modelPath="qwen2.5:3b", nCtx=4096)


def test_the_refusal_says_what_to_use_instead():
    """An error that only says "no" sends the reader to the source."""
    with pytest.raises(ValueError) as err:
        LocalModelConfig(provider="ollama", modelPath="qwen2.5:3b", nCtx=4096)
    text = str(err.value)
    assert '"provider": "completions"' in text
    assert "WORKER-CONTRACT.md" in text
    assert "outfall init" in text


def test_a_completion_host_without_a_base_url_is_refused():
    with pytest.raises(ValueError, match="baseUrl is empty"):
        LocalModelConfig(provider="completions", modelPath="worker.gguf", nCtx=4096)


def test_a_completion_host_config_is_accepted():
    cfg = LocalModelConfig(
        provider="completions",
        modelPath="/models/phi4-mini-q4_k_m.gguf",
        nCtx=4096,
        baseUrl="http://127.0.0.1:8899/v1",
    )
    assert cfg.provider == "completions"
    assert cfg.n_ctx == 4096


# ---------------------------------------------------------------------------
# an invalid config fails loudly instead of silently using defaults
# ---------------------------------------------------------------------------


def test_load_raises_on_a_contradictory_config(tmp_path):
    path = _write(
        tmp_path,
        _base({"provider": "ollama", "modelPath": "qwen2.5:3b", "nCtx": 4096}),
    )
    import asyncio

    with pytest.raises(ConfigError) as err:
        asyncio.run(ConfigManager.load(path))
    assert "not a valid outfall config" in str(err.value)


def test_load_error_is_actionable(tmp_path):
    path = _write(
        tmp_path,
        _base({"provider": "node-llama-cpp", "modelPath": "qwen2.5:3b", "nCtx": 4096}),
    )
    import asyncio

    with pytest.raises(ConfigError) as err:
        asyncio.run(ConfigManager.load(path))
    text = str(err.value)
    assert "local:" in text
    assert '"provider": "completions"' in text


def test_unparseable_json_falls_through_rather_than_hard_failing(tmp_path):
    """A corrupt file is recoverable — the next search path may still be valid."""
    import asyncio

    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    manager = asyncio.run(ConfigManager.load(str(bad)))
    assert manager.local.provider == "completions"


def test_valid_config_loads(tmp_path):
    import asyncio

    path = _write(
        tmp_path,
        _base(
            {
                "provider": "completions",
                "modelPath": "/models/phi4-mini-q4_k_m.gguf",
                "nCtx": 4096,
                "baseUrl": "http://127.0.0.1:8899/v1",
            }
        ),
    )
    manager = asyncio.run(ConfigManager.load(path))
    assert manager.local.model_path == "/models/phi4-mini-q4_k_m.gguf"


# ---------------------------------------------------------------------------
# setup writes its choice into the config the router reads
# ---------------------------------------------------------------------------


def test_setup_choice_is_written_into_the_config(tmp_path):
    import asyncio

    from outfall.core.router import Outfall
    from outfall.core.runners.setup import SetupManager

    path = _write(
        tmp_path,
        _base(
            {
                "provider": "completions",
                "modelPath": "/models/old.gguf",
                "nCtx": 4096,
                "baseUrl": "http://127.0.0.1:9999/v1",
            }
        ),
    )
    models = tmp_path / "models"
    models.mkdir()
    gguf = models / "phi4-mini-q4_k_m.gguf"
    gguf.write_bytes(b"GGUF")

    async def run() -> None:
        router = await Outfall.init(path, auto_load_local=False)
        manager = _FakeManager(router)
        manager.llamacpp.models_dir = str(models)
        setup = SetupManager(manager, setup_dir=str(tmp_path / "setup"))
        out = await setup.complete("llama.cpp", gguf.name)
        assert out["configSync"]["ok"] is True
        assert router.config.local.provider == "completions"
        assert router.config.local.model_path == str(gguf)
        # the wizard runs before any server does, so it writes the port outfall
        # will start one on; a launch overwrites it with the port it bound.
        assert router.config.local.base_url == DEFAULT_WORKER_BASE_URL
        # and it must survive a reload from disk
        await router.stop()
        reloaded = await ConfigManager.load(path)
        assert reloaded.local.provider == "completions"
        assert reloaded.local.model_path == str(gguf)

    asyncio.run(run())


def test_setup_reports_why_llamacpp_could_not_sync(tmp_path):
    import asyncio

    from outfall.core.router import Outfall
    from outfall.core.runners.setup import SetupManager

    path = _write(
        tmp_path,
        _base(
            {
                "provider": "completions",
                "modelPath": "/models/old.gguf",
                "nCtx": 4096,
                "baseUrl": "http://127.0.0.1:9999/v1",
            }
        ),
    )

    async def run() -> None:
        router = await Outfall.init(path, auto_load_local=False)
        manager = _FakeManager(router)
        manager.llamacpp.models_dir = str(tmp_path / "models")
        setup = SetupManager(manager, setup_dir=str(tmp_path / "setup"))
        out = await setup.complete("llama.cpp", "some-model")
        assert out["configSync"]["ok"] is False
        assert "models dir" in out["configSync"]["reason"]
        # config must be left untouched rather than half-written
        assert router.config.local.model_path == "/models/old.gguf"
        await router.stop()

    asyncio.run(run())


class _FakeLlama:
    models_dir = "/tmp/does-not-exist"


class _FakeOllama:
    base_url = "http://localhost:11434"


class _FakeManager:
    def __init__(self, router) -> None:
        self.router = router
        self.ollama = _FakeOllama()
        self.llamacpp = _FakeLlama()
