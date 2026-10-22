"""Contract tests: config JSON byte-compatibility + delegation round-trips."""

from __future__ import annotations

import json

import pytest
from pydantic import ValidationError

from outfall.contracts import (
    Delegation,
    DelegationConfig,
    DelegationResult,
    RouterConfig,
    RouterEvent,
)
from outfall.protocol import create_event

EXAMPLE_JSON = """{
  "local": {
    "provider": "completions",
    "modelPath": "phi4-mini-instruct-q4_k_m.gguf",
    "baseUrl": "http://127.0.0.1:8080/v1",
    "nCtx": 4096,
    "nGpuLayers": -1
  },
  "providers": [
    {
      "type": "openai-compat",
      "name": "deepseek",
      "apiKey": "sk-test",
      "baseUrl": "https://api.deepseek.com/v1",
      "models": ["deepseek-chat"],
      "defaultModel": "deepseek-chat",
      "pricing": { "inputPerMtok": 0.27, "outputPerMtok": 1.1 },
      "accounts": [{ "name": "fallback-account", "apiKey": "sk-fallback" }],
      "quota": { "window": "5h", "tokenLimit": 400000, "resetTime": "00:00" },
      "enabled": true
    }
  ],
  "delegation": {
    "targets": [
      {
        "taskPattern": "refactor|architecture",
        "provider": "deepseek",
        "model": "deepseek-chat",
        "fallback": [{ "provider": "glm", "model": "glm-4.7" }]
      }
    ],
    "fallback": [{ "provider": "glm", "model": "glm-4.7" }],
    "defaults": { "maxCost": 0.1, "maxIterations": 3, "timeoutSec": 120 }
  },
  "privacy": {
    "enabled": true,
    "mode": "rewrite",
    "blockOnCritical": true,
    "auditLogPath": "/var/log/outfall/audit.jsonl"
  },
  "legacyDelegation": false,
  "style": { "worker": "none", "remote": "none" },
  "requestLog": { "enabled": false, "path": "~/.outfall/requests.jsonl" }
}
"""


def test_config_json_parses_byte_compatible() -> None:
    cfg = RouterConfig.model_validate(json.loads(EXAMPLE_JSON))

    assert cfg.local.provider == "completions"
    assert cfg.local.model_path == "phi4-mini-instruct-q4_k_m.gguf"
    assert cfg.local.n_ctx == 4096
    assert cfg.local.base_url == "http://127.0.0.1:8080/v1"

    p = cfg.providers[0]
    assert p.type == "openai-compat"
    assert p.name == "deepseek"
    assert p.api_key == "sk-test"
    assert p.default_model == "deepseek-chat"
    assert p.pricing is not None
    assert p.pricing.input_per_mtok == 0.27
    assert p.accounts[0].api_key == "sk-fallback"
    assert p.quota is not None
    assert p.quota.window == "5h"
    assert p.quota.token_limit == 400000

    assert cfg.delegation.targets[0].task_pattern == "refactor|architecture"
    assert cfg.delegation.targets[0].fallback[0].provider == "glm"
    assert cfg.delegation.defaults.max_cost == 0.1
    assert cfg.delegation.defaults.max_iterations == 3

    assert cfg.privacy is not None
    assert cfg.privacy.mode == "rewrite"
    assert cfg.privacy.block_on_critical is True
    assert cfg.legacy_delegation is False
    assert cfg.style is not None
    assert cfg.style.worker == "none"
    assert cfg.request_log is not None
    assert cfg.request_log.path == "~/.outfall/requests.jsonl"


def test_config_serializes_with_camel_case_keys() -> None:
    cfg = RouterConfig.model_validate(json.loads(EXAMPLE_JSON))
    raw = json.loads(cfg.model_dump_json(by_alias=True))
    assert "modelPath" in raw["local"]
    assert "nCtx" in raw["local"]
    assert "tokenLimit" in raw["providers"][0]["quota"]
    assert "blockOnCritical" in raw["privacy"]
    assert "legacyDelegation" in raw


def test_config_missing_optionals_have_defaults() -> None:
    cfg = RouterConfig.model_validate(
        {
            "local": {
                "provider": "completions",
                "modelPath": "worker",
                "baseUrl": "http://127.0.0.1:8080/v1",
                "nCtx": 4096,
            },
            "providers": [],
            "delegation": {
                "targets": [],
                "defaults": {"maxCost": 0.1, "maxIterations": 3, "timeoutSec": 120},
            },
        }
    )
    assert cfg.local.n_gpu_layers == -1
    assert cfg.legacy_delegation is None
    assert cfg.privacy is None


def test_delegation_round_trip() -> None:
    d = Delegation(
        taskId="task-1",
        task="refactor the module",
        context=[{"type": "snippet", "content": "user: hello"}],
        allowedTools=[],
        constraints={
            "maxIterations": 3,
            "maxCost": 0.1,
            "timeoutSec": 120,
            "maxOutputTokens": 4096,
        },
        responseFormat={
            "requiredSections": ["analysis"],
            "includeCodeBlocks": True,
            "includeExplanation": True,
        },
    )
    assert d.task_id == "task-1"
    assert d.constraints.timeout_sec == 120
    assert d.response_format.required_sections == ["analysis"]
    back = json.loads(d.model_dump_json(by_alias=True))
    assert back["taskId"] == "task-1"
    assert back["constraints"]["maxOutputTokens"] == 4096


def test_delegation_result_defaults() -> None:
    r = DelegationResult(taskId="t", success=True, summary="s", details="d")
    assert r.tokens_in == 0
    assert r.cost == 0.0
    assert r.artifacts == []
    assert r.error is None


def test_create_event_shape() -> None:
    ev = create_event("delegation_sent", {"provider": "claude", "model": "sonnet", "iteration": 1})
    assert isinstance(ev, RouterEvent)
    assert ev.type == "delegation_sent"
    assert ev.data["provider"] == "claude"
    assert ev.timestamp.endswith("Z")


def test_tool_events_are_no_longer_accepted() -> None:
    """Tool events died with the tool surface; nothing may emit them."""
    with pytest.raises(ValidationError):
        create_event("tool_call", {"name": "file.read", "args": {}})  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        create_event("tool_result", {"name": "file.read", "ok": True})  # type: ignore[arg-type]


def test_delegation_config_validation() -> None:
    dc = DelegationConfig.model_validate(
        {
            "targets": [{"taskPattern": "x", "provider": "a", "model": "m"}],
            "defaults": {"maxCost": 1.0, "maxIterations": 5, "timeoutSec": 60},
        }
    )
    assert dc.targets[0].provider == "a"
    assert dc.defaults.max_iterations == 5
    assert dc.fallback == []
