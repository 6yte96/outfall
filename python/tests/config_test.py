"""Port of `test/config.test.ts` — ConfigManager behaviour."""

from __future__ import annotations

import json

import pytest

from outfall.core.config import ConfigManager


@pytest.mark.asyncio
async def test_loads_defaults_when_no_config_exists(tmp_path) -> None:
    cfg = await ConfigManager.load(str(tmp_path / "nonexistent.json"))
    assert cfg.local.provider == "completions"
    assert cfg.local.model_path == "worker"
    assert cfg.local.n_ctx == 4096
    assert cfg.providers == []
    assert cfg.delegation.defaults.max_iterations == 3
    assert cfg.has_remote_providers is False


@pytest.mark.asyncio
async def test_default_privacy_mode_names_the_mode_that_exists(tmp_path) -> None:
    """A fresh install must not advertise a mode the gate does not have.

    The default was `rewrite`, which since model-based rewriting was removed is
    nothing but a legacy alias for `redact`. So every new install reported
    itself as "rewrite" on `/api/status` and in `outfall status` while running
    deterministic redaction. The literal still validates, for configs written
    before the removal, but nothing new should be written with it.
    """
    cfg = await ConfigManager.load(str(tmp_path / "nonexistent.json"))
    assert cfg.privacy.mode == "redact"


@pytest.mark.asyncio
async def test_loads_and_merges_partial_config_file(tmp_path) -> None:
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"local": {"modelPath": "llama3.2:1b"}, "delegation": {"defaults": {"maxCost": 0.5}}}))
    cfg = await ConfigManager.load(str(path))
    assert cfg.local.model_path == "llama3.2:1b"
    assert cfg.local.provider == "completions"
    assert cfg.delegation.defaults.max_cost == 0.5
    assert cfg.delegation.defaults.max_iterations == 3


@pytest.mark.asyncio
async def test_adds_and_removes_providers(tmp_path) -> None:
    from outfall.contracts import ProviderConfig

    cfg = await ConfigManager.load(str(tmp_path / "nonexistent.json"))
    cfg.add_provider(
        ProviderConfig(type="openai-compat", name="openai", apiKey="sk-test", models=["gpt-4o"], enabled=True)
    )
    assert cfg.has_remote_providers is True
    cfg.add_provider(ProviderConfig(type="anthropic", name="openai", apiKey="x", models=[], enabled=True))
    assert len(cfg.providers) == 1
    assert cfg.providers[0].type == "anthropic"
    cfg.remove_provider("openai")
    assert cfg.providers == []


@pytest.mark.asyncio
async def test_saves_and_reloads_full_config(tmp_path) -> None:
    from outfall.contracts import DelegationTarget, ProviderConfig

    path = tmp_path / "config.json"
    cfg = await ConfigManager.load(str(path))
    cfg.add_provider(
        ProviderConfig(type="anthropic", name="claude", apiKey="sk-ant", models=["claude-sonnet"], enabled=True)
    )
    cfg.add_delegation_target(DelegationTarget(taskPattern="refactor", provider="claude", model="claude-sonnet"))
    await cfg.save()

    reloaded = await ConfigManager.load(str(path))
    assert len(reloaded.providers) == 1
    assert reloaded.providers[0].name == "claude"
    assert reloaded.delegation.targets[0].task_pattern == "refactor"
    assert reloaded.has_remote_providers is True


@pytest.mark.asyncio
async def test_update_patch_api_key_keep_and_clear_semantics(tmp_path) -> None:
    path = tmp_path / "config.json"
    path.write_text(
        json.dumps(
            {
                "providers": [
                    {
                        "type": "openai-compat",
                        "name": "deepseek",
                        "apiKey": "sk-original",
                        "models": ["m"],
                        "enabled": True,
                    }
                ]
            }
        )
    )
    cfg = await ConfigManager.load(str(path))

    # patch without apiKey → keep existing
    cfg.update({"providers": [{"name": "deepseek", "type": "openai-compat", "models": ["m2"], "enabled": True}]})
    assert cfg.providers[0].api_key == "sk-original"

    # explicit null → clear
    cfg.update({"providers": [{"name": "deepseek", "apiKey": None, "type": "openai-compat", "enabled": True}]})
    assert cfg.providers[0].api_key == ""

    # new value → set
    cfg.update({"providers": [{"name": "deepseek", "apiKey": "sk-new", "type": "openai-compat", "enabled": True}]})
    assert cfg.providers[0].api_key == "sk-new"


@pytest.mark.asyncio
async def test_update_local_api_key_semantics(tmp_path) -> None:
    cfg = await ConfigManager.load(str(tmp_path / "nonexistent.json"))
    cfg.update({"local": {"provider": "openai", "modelPath": "qwen2.5:3b", "nCtx": 8192, "apiKey": "sk-x"}})
    assert cfg.local.api_key == "sk-x"
    cfg.update({"local": {"apiKey": None}})
    assert cfg.local.api_key == ""
