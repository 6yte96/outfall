"""Port of `src/cli/config.ts` — show the merged config (secrets redacted)."""

from __future__ import annotations

import json

from alone_router.core.router import AloneRouter
from alone_router.gateway.api import sanitized_config

from .validate import validate_issues


async def main(args: list[str], config_path: str | None = None) -> None:
    to_json = False
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--json":
            to_json = True
            i += 1
        elif a == "--config" and i + 1 < len(args):
            config_path = args[i + 1]
            i += 2
        elif a.startswith("--config="):
            config_path = a[len("--config=") :]
            i += 1
        else:
            i += 1

    router = await AloneRouter.init(config_path)
    try:
        cfg = sanitized_config(router)

        if to_json:
            print(json.dumps(cfg, indent=2))
            return

        local = cfg["local"]
        providers = cfg["providers"]
        delegation = cfg["delegation"]
        privacy = cfg["privacy"]
        tools = cfg["tools"]

        remotes = (
            ", ".join(f"{p['name']} ({p['type']}{' @ ' + p['baseUrl'] if p.get('baseUrl') else ''})" for p in providers)
            or "none"
        )

        fallback = (
            ", ".join(f"{f['provider']}/{f['model']}" for f in (delegation.get("fallback") or []))
            if delegation.get("fallback")
            else ""
        )

        issues = validate_issues(router)
        lines = [
            f"config file:  {router.config.source_path}",
            f"worker:       {local['provider']} / {local['modelPath']} (ctx {local['nCtx']})",
            f"remotes:      {remotes}",
            f"delegation:   {len(delegation.get('targets', []))} targets"
            + (f", fallback {fallback}" if fallback else ""),
            "privacy:      "
            + (
                privacy["mode"] + (" (block critical)" if privacy.get("blockOnCritical") else "")
                if privacy.get("enabled")
                else "disabled"
            )
            + (f"\n  audit log:   {privacy.get('auditLogPath')}" if privacy.get("auditLogPath") else ""),
            f"tools:        {', '.join(tools.get('allowList', [])) if tools.get('allowList') else 'none'}"
            + ("" if tools.get("enabled") else " (disabled)"),
            f"legacy:       {'yes' if cfg['legacyDelegation'] else 'no'}",
            "",
            "VALIDATION",
            *(f"  ! {iss}" for iss in issues),
            "  ok" if not issues else "",
        ]
        print("\n".join(lines))
    finally:
        await router.stop()


__all__ = ["main"]
