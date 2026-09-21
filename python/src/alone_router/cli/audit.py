"""Port of `src/cli/audit.ts` — tail the privacy audit log."""

from __future__ import annotations

import sys
from contextlib import suppress

from alone_router.core.router import AloneRouter
from alone_router.gateway.api import read_audit_log


async def main(args: list[str], config_path: str | None = None) -> None:
    limit = 20
    outcome: str | None = None
    q: str | None = None
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--limit" and i + 1 < len(args):
            with suppress(ValueError):
                limit = min(int(args[i + 1]), 500)
            i += 2
        elif a == "--outcome" and i + 1 < len(args):
            outcome = args[i + 1]
            i += 2
        elif a == "--q" and i + 1 < len(args):
            q = args[i + 1]
            i += 2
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
        privacy = router.config.privacy
        path = privacy.audit_log_path if privacy else None
        if not path:
            print("no privacy.auditLogPath configured — no audit log to read", file=sys.stderr)
            sys.exit(1)

        entries = await read_audit_log(path, limit, outcome, q)

        if not entries:
            print("(no audit entries match)")
        else:
            for e in entries:
                hits = ", ".join(f"{h.get('label')}({h.get('severity')})" for h in (e.get("hits") or [])) or "-"
                print(
                    "  ".join(
                        [
                            str(e.get("timestamp", "")),
                            str(e.get("outcome", "")).ljust(9),
                            f"{e.get('targetProvider')}/{e.get('targetModel')}".ljust(24),
                            f"{e.get('charsIn')}->{e.get('charsOut')}".ljust(11),
                            hits,
                        ]
                    )
                )
    finally:
        await router.stop()


__all__ = ["main"]
