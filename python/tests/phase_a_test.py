"""Phase A — fail loudly: contradictory worker config, hard config errors,
and setup being the single source of truth."""

from __future__ import annotations

import json

import pytest

from alone_router.contracts import LocalModelConfig
from alone_router.core.config import ConfigError, ConfigManager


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
# contradictory worker configs are rejected
# ---------------------------------------------------------------------------


def test_llamacpp_with_an_ollama_tag_is_rejected():
    with pytest.raises(ValueError, match="looks like an Ollama model tag"):
        LocalModelConfig(provider="node-llama-cpp", modelPath="qwen2.5:3b", nCtx=8192)


def test_llamacpp_pointing_at_ollama_port_is_rejected():
    with pytest.raises(ValueError, match="points at Ollama"):
        LocalModelConfig(
            provider="node-llama-cpp",
            modelPath="/models/qwen.gguf",
            nCtx=8192,
            baseUrl="http://localhost:11434",
        )


def test_ollama_with_a_file_path_is_rejected():
    with pytest.raises(ValueError, match="looks like a file path"):
        LocalModelConfig(provider="ollama", modelPath="/models/qwen.gguf", nCtx=8192)


def test_matching_ollama_config_is_accepted():
    cfg = LocalModelConfig(
        provider="ollama", modelPath="qwen2.5:3b", nCtx=8192, baseUrl="http://localhost:11434"
    )
    assert cfg.model_path == "qwen2.5:3b"


def test_matching_llamacpp_config_is_accepted():
    cfg = LocalModelConfig(provider="node-llama-cpp", modelPath="/models/qwen.gguf", nCtx=8192)
    assert cfg.provider == "node-llama-cpp"


# ---------------------------------------------------------------------------
# an invalid config fails loudly instead of silently using defaults
# ---------------------------------------------------------------------------


def test_load_raises_on_a_contradictory_config(tmp_path):
    path = _write(
        tmp_path,
        _base({"provider": "node-llama-cpp", "modelPath": "qwen2.5:3b", "nCtx": 8192,
               "baseUrl": "http://localhost:11434"}),
    )
    import asyncio

    with pytest.raises(ConfigError) as err:
        asyncio.run(ConfigManager.load(path))
    assert "not a valid alone-router config" in str(err.value)


def test_load_error_is_actionable(tmp_path):
    path = _write(
        tmp_path,
        _base({"provider": "node-llama-cpp", "modelPath": "qwen2.5:3b", "nCtx": 8192}),
    )
    import asyncio

    with pytest.raises(ConfigError) as err:
        asyncio.run(ConfigManager.load(path))
    text = str(err.value)
    assert "local:" in text
    assert 'provider "ollama"' in text


def test_unparseable_json_falls_through_rather_than_hard_failing(tmp_path):
    """A corrupt file is recoverable — the next search path may still be valid."""
    import asyncio

    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    manager = asyncio.run(ConfigManager.load(str(bad)))
    assert manager.local.provider == "ollama"


def test_valid_config_loads(tmp_path):
    import asyncio

    path = _write(tmp_path, _base({"provider": "ollama", "modelPath": "qwen2.5:3b", "nCtx": 8192}))
    manager = asyncio.run(ConfigManager.load(path))
    assert manager.local.model_path == "qwen2.5:3b"


# ---------------------------------------------------------------------------
# setup writes its choice into the config the router reads
# ---------------------------------------------------------------------------


def test_setup_choice_is_written_into_the_config(tmp_path):
    import asyncio

    from alone_router.core.router import AloneRouter
    from alone_router.core.runners.setup import SetupManager

    path = _write(
        tmp_path,
        _base({"provider": "node-llama-cpp", "modelPath": "/models/old.gguf", "nCtx": 8192}),
    )

    async def run() -> None:
        router = await AloneRouter.init(path, auto_load_local=False)
        manager = _FakeManager(router)
        setup = SetupManager(manager, setup_dir=str(tmp_path / "setup"))
        out = await setup.complete("ollama", "qwen2.5:3b")
        assert out["configSync"]["ok"] is True
        assert router.config.local.provider == "ollama"
        assert router.config.local.model_path == "qwen2.5:3b"
        # and it must survive a reload from disk
        await router.stop()
        reloaded = await ConfigManager.load(path)
        assert reloaded.local.provider == "ollama"
        assert reloaded.local.model_path == "qwen2.5:3b"

    asyncio.run(run())


def test_setup_reports_why_llamacpp_could_not_sync(tmp_path):
    import asyncio

    from alone_router.core.router import AloneRouter
    from alone_router.core.runners.setup import SetupManager

    path = _write(
        tmp_path,
        _base({"provider": "ollama", "modelPath": "qwen2.5:3b", "nCtx": 8192}),
    )

    async def run() -> None:
        router = await AloneRouter.init(path, auto_load_local=False)
        manager = _FakeManager(router)
        manager.llamacpp.models_dir = str(tmp_path / "models")
        setup = SetupManager(manager, setup_dir=str(tmp_path / "setup"))
        out = await setup.complete("llama.cpp", "some-model")
        assert out["configSync"]["ok"] is False
        assert "models dir" in out["configSync"]["reason"]
        # config must be left untouched rather than half-written
        assert router.config.local.provider == "ollama"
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
