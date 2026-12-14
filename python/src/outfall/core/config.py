"""Port of `src/core/config.ts` — config discovery, merge, runtime patching."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from pydantic import BaseModel, ValidationError

from outfall.contracts import (
    DecisionLogConfig,
    DelegationConfig,
    DelegationTarget,
    KnowledgeConfig,
    LocalModelConfig,
    PrivacyConfig,
    ProviderConfig,
    RequestLogConfig,
    ResponseStyleConfig,
    RouterConfig,
    TeacherConfig,
    WorkerConfig,
)

from .secure_io import write_private


class ConfigError(Exception):
    """The config file exists and parsed, but it is not usable."""


def _readable(err: ValidationError) -> str:
    """Flatten pydantic's error list into short, actionable lines."""
    lines: list[str] = []
    for e in err.errors():
        loc = ".".join(str(p) for p in e.get("loc", ())) or "config"
        msg = str(e.get("msg", "invalid")).replace("Value error, ", "")
        lines.append(f"  - {loc}: {msg}")
    return "\n".join(lines)


def _defaults() -> dict:
    return {
        "local": {
            # Ollama is the worker host (docs/ARCHITECTURE-LENS.md D5). It is the
            # only host that is native about tool calls: it renders the model's
            # own template and returns OpenAI-shaped calls. The model path is
            # deliberately empty — `outfall init` or `outfall` picks a model that
            # is actually installed, rather than naming one that may not be.
            "provider": "openai",
            "modelPath": "",
            "nCtx": 16384,
            "nGpuLayers": -1,
            "baseUrl": "http://127.0.0.1:11434/v1",
        },
        "providers": [],
        "delegation": {
            "targets": [],
            "defaults": {"maxCost": 0.1, "maxIterations": 3, "timeoutSec": 120},
        },
        # "redact", not the legacy "rewrite". The default used to say rewrite, so
        # every fresh install advertised a mode that does not exist and reported
        # itself as "rewrite" on /api/status. It always behaved as redact.
        "privacy": {"enabled": True, "mode": "redact", "blockOnCritical": True},
        "tools": {
            "enabled": True,
            "allowList": [],
            "cwd": os.getcwd(),
            "shell": {"allowCommands": [], "allowAll": False},
            "compression": {"enabled": True, "maxInputChars": 4000},
            "autoApprove": True,
        },
        "legacyDelegation": False,
        "style": {"worker": "none", "remote": "none"},
        "requestLog": {"enabled": False},
        "teacher": None,
        "knowledge": {"dir": "~/.outfall/knowledge", "topK": 3, "maxNotes": 500, "stalenessDays": 30},
    }


def _deep_merge(base: dict, override: dict) -> dict:
    out = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


DEFAULT_SEARCH_PATHS = [
    "outfall.config.json",
    "~/.outfall/config.json",
    ".outfallrc",
]


def config_paths(custom_path: str | None = None) -> list[str]:
    if custom_path:
        return [custom_path]
    paths: list[str] = []
    for p in DEFAULT_SEARCH_PATHS:
        if p.startswith("~"):
            paths.append(os.path.join(os.path.expanduser("~"), p[2:]))
        else:
            paths.append(p)
    return paths


class ConfigManager:
    """Mutable view over the router config, backed by pydantic validation.

    Attribute access mirrors the pydantic fields; `update()` applies a partial
    camelCase patch (dashboard/gateway round-trip) with the same semantics as
    the TS implementation (apiKey None = keep existing, "" = clear).
    """

    def __init__(self, cfg: RouterConfig, source_path: str) -> None:
        self._cfg = cfg
        self._path = source_path

    @staticmethod
    def _to_camel(v: object) -> object:
        if isinstance(v, BaseModel):
            return json.loads(v.model_dump_json(by_alias=True))
        return v

    def _replace(self, **updates: object) -> None:
        data = self.as_dict()
        for key, value in updates.items():
            data[key] = ConfigManager._to_camel(value)
        self._cfg = RouterConfig.model_validate(data)

    @property
    def local(self) -> LocalModelConfig:
        return self._cfg.local

    @local.setter
    def local(self, value: object) -> None:
        self._replace(local=value)

    @property
    def providers(self) -> list[ProviderConfig]:
        return self._cfg.providers

    @providers.setter
    def providers(self, value: list[ProviderConfig]) -> None:
        self._replace(providers=value)

    @property
    def delegation(self) -> DelegationConfig:
        return self._cfg.delegation

    @delegation.setter
    def delegation(self, value: object) -> None:
        self._replace(delegation=value)

    @property
    def privacy(self) -> PrivacyConfig | None:
        return self._cfg.privacy

    @privacy.setter
    def privacy(self, value: object) -> None:
        self._replace(privacy=value)

    @property
    def legacy_delegation(self) -> bool | None:
        return self._cfg.legacy_delegation

    @legacy_delegation.setter
    def legacy_delegation(self, value: bool | None) -> None:
        self._replace(legacyDelegation=value)

    @property
    def style(self) -> ResponseStyleConfig | None:
        return self._cfg.style

    @style.setter
    def style(self, value: object) -> None:
        self._replace(style=value)

    @property
    def request_log(self) -> RequestLogConfig | None:
        return self._cfg.request_log

    @request_log.setter
    def request_log(self, value: object) -> None:
        self._replace(requestLog=value)

    @property
    def decision_log(self) -> DecisionLogConfig | None:
        return self._cfg.decision_log

    @decision_log.setter
    def decision_log(self, value: object) -> None:
        self._replace(decisionLog=value)

    @property
    def teacher(self) -> TeacherConfig | None:
        return self._cfg.teacher

    @teacher.setter
    def teacher(self, value: object) -> None:
        self._replace(teacher=value)

    @property
    def knowledge(self) -> KnowledgeConfig | None:
        return self._cfg.knowledge

    @knowledge.setter
    def knowledge(self, value: object) -> None:
        self._replace(knowledge=value)

    @property
    def worker(self) -> WorkerConfig | None:
        return self._cfg.worker

    @worker.setter
    def worker(self, value: object) -> None:
        self._replace(worker=value)

    @property
    def system_prompt(self) -> str | None:
        return self._cfg.system_prompt

    @system_prompt.setter
    def system_prompt(self, value: object) -> None:
        self._replace(systemPrompt=value)

    @property
    def has_remote_providers(self) -> bool:
        return any(p.enabled for p in self._cfg.providers)

    @property
    def source_path(self) -> str:
        return self._path

    def as_dict(self) -> dict[str, object]:
        return json.loads(self._cfg.model_dump_json(by_alias=True))  # type: ignore[no-any-return]

    async def save(self) -> None:
        """Write the config atomically, owner-only.

        The config holds provider API keys in plaintext — there is no secret store
        yet — so it must not be world-readable. See `core/secure_io.py`.
        """
        write_private(self._path, self._cfg.model_dump_json(by_alias=True, indent=2))

    @staticmethod
    async def load(custom_path: str | None = None) -> ConfigManager:
        """Load the first readable config, but never paper over a broken one.

        An unreadable file (bad JSON) falls through to the next search path — that
        is recoverable. A file that *parses* but is semantically invalid is a hard
        error: silently substituting defaults would leave the machine running a
        configuration the user never asked for.
        """
        for p in config_paths(custom_path):
            path = Path(os.path.expanduser(p))
            if not path.exists():
                continue
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as err:
                print(f"Config unreadable at {p}: {err}", file=sys.stderr)
                continue
            if not isinstance(raw, dict):
                raise ConfigError(f"{p}: config root must be a JSON object")
            try:
                cfg = RouterConfig.model_validate(_deep_merge(_defaults(), raw))
            except ValidationError as err:
                raise ConfigError(f"{p} is not a valid outfall config:\n{_readable(err)}") from err
            return ConfigManager(cfg, str(path))
        cfg = RouterConfig.model_validate(_defaults())
        return ConfigManager(cfg, os.path.expanduser(config_paths(custom_path)[0]))

    def add_provider(self, p: ProviderConfig) -> None:
        self.providers = [x for x in self.providers if x.name != p.name] + [p]

    def remove_provider(self, name: str) -> None:
        self.providers = [p for p in self.providers if p.name != name]

    def add_delegation_target(self, t: DelegationTarget) -> None:
        target_model = self._cfg.delegation.model_copy(update={"targets": [*self._cfg.delegation.targets, t]})
        self._cfg = self._cfg.model_copy(update={"delegation": target_model})

    def update(self, patch: dict) -> None:
        """Apply a partial camelCase patch in place (runtime config editor)."""
        current = self.as_dict()
        merged: dict = dict(current)

        # Normalize pydantic-model values (from applyConfig round-trips in code)
        def model_dict(v: object) -> object:
            if isinstance(v, BaseModel):
                return json.loads(v.model_dump_json(by_alias=True))
            return v

        patch = {k: model_dict(v) for k, v in patch.items()}

        if isinstance(patch.get("local"), dict):
            local = dict(merged.get("local") or {})
            local.update(patch["local"])
            if "apiKey" in patch["local"]:
                api_key = patch["local"]["apiKey"]
                local["apiKey"] = "" if api_key is None else api_key
            merged["local"] = local

        if isinstance(patch.get("providers"), list):
            providers: list = []
            for raw in patch["providers"]:
                row = dict(raw)
                prev = next((x for x in (merged.get("providers") or []) if x.get("name") == row.get("name")), None)
                # A provider row is patched, not replaced: the settings form
                # renders the fields it can edit, while `accounts`, `quota` and
                # custom pricing are Advanced-JSON only. Replacing the row
                # wholesale would delete those from a config the form never
                # showed. Explicit keys still win, and a provider omitted from
                # the patch is still removed.
                p = {**(prev or {}), **row}
                if "apiKey" in row:
                    key: str | None = row["apiKey"]
                else:
                    key = (prev or {}).get("apiKey") or ""
                p["apiKey"] = "" if key is None else key
                providers.append(p)
            merged["providers"] = providers

        if isinstance(patch.get("delegation"), dict):
            d = dict(merged.get("delegation") or {})
            for k in ("targets", "fallback", "defaults"):
                if k in patch["delegation"]:
                    d[k] = patch["delegation"][k]
            merged["delegation"] = d

        if isinstance(patch.get("privacy"), dict):
            pr = dict(merged.get("privacy") or {})
            pr.update(patch["privacy"])
            merged["privacy"] = pr

        if isinstance(patch.get("tools"), dict):
            t = dict(merged.get("tools") or {})
            for k, v in patch["tools"].items():
                if k in ("shell", "web", "compression") and isinstance(v, dict):
                    t[k] = {**(t.get(k) or {}), **v}
                else:
                    t[k] = v
            merged["tools"] = t

        # Structured settings that the dashboard form edits as one object. A
        # partial patch updates the keys it names rather than replacing the
        # whole section, so a form that leaves a field alone does not erase it.
        for key in ("knowledge", "teacher", "decisionLog", "worker"):
            if isinstance(patch.get(key), dict):
                section = dict(merged.get(key) or {})
                section.update(patch[key])
                merged[key] = section

        for key in ("legacyDelegation", "style", "requestLog", "systemPrompt"):
            if key in patch:
                merged[key] = patch[key]

        self._cfg = RouterConfig.model_validate(merged)


__all__ = ["ConfigError", "ConfigManager", "config_paths"]
