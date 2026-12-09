"""Port of `src/server/resolve.ts` — model field → routing target."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from outfall.core.router import TargetHint

ModelList = list[Any]


@dataclass
class TargetResolution:
    kind: str
    provider: str = ""
    model: str = ""


def resolve_model(model: str | None, router: Any) -> TargetResolution:
    m = (model or "").strip()
    lower = m.lower()

    if not m or lower == "router":
        return TargetResolution(kind="auto")
    # `guide` is the advertised consult id; `ask` is a hidden alias. Checked
    # before the worker and provider ids so neither can shadow the capability.
    if lower in ("guide", "ask"):
        return TargetResolution(kind="ask")
    if lower == "local" and router.local:
        return TargetResolution(kind="worker")
    if router.local and router.local.model_id and lower == router.local.model_id.lower():
        return TargetResolution(kind="worker")

    for p in router.config.providers:
        if not p.enabled:
            continue
        if lower == p.name.lower():
            mdl = p.default_model or (p.models[0] if p.models else None)
            return TargetResolution(kind="remote", provider=p.name, model=mdl) if mdl else TargetResolution(kind="auto")
        if lower.startswith(f"{p.name.lower()}/"):
            requested = m[m.index("/") + 1 :]
            found = next((x for x in p.models if x.lower() == requested.lower()), None)
            return TargetResolution(kind="remote", provider=p.name, model=found or requested)
        found = next((x for x in p.models if x.lower() == lower), None)
        if found:
            return TargetResolution(kind="remote", provider=p.name, model=found)

    return TargetResolution(kind="auto")


def to_target(r: TargetResolution) -> TargetHint:
    if r.kind == "ask":
        return {"mode": "ask"}
    if r.kind == "remote":
        return {"mode": "remote", "provider": r.provider, "model": r.model}
    if r.kind == "worker":
        return {"mode": "worker-only"}
    return {"mode": "auto"}


__all__ = ["TargetResolution", "resolve_model", "to_target"]
