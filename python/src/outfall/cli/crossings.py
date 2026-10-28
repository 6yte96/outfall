"""Read the crossing ledger — did anything leave, exactly what, and why."""

from __future__ import annotations

import asyncio
import json
import sys
from contextlib import suppress

from outfall.core.router import Outfall
from outfall.privacy.crossing import read_crossings, summarise_crossings


def _line(record: dict) -> str:
    event = str(record.get("event", "")).ljust(8)
    target = f"{record.get('provider')}/{record.get('model')}".ljust(26)
    kept = record.get("keptFraction")
    kept_s = f"kept {float(kept):.1%}" if isinstance(kept, (int, float)) else "kept -"
    chars = f"{record.get('crossedChars')}->{record.get('payloadChars')} chars"
    parts = [
        str(record.get("timestamp", "")),
        event,
        target,
        chars.ljust(24),
        kept_s.ljust(12),
        f"tokens {record.get('tokensCrossed')}/{record.get('tokensFull')}",
    ]
    if record.get("latencyMs") is not None:
        parts.append(f"{record['latencyMs']} ms")
    if record.get("ok") is not None:
        parts.append("ok" if record["ok"] else "failed")
    if record.get("costCrossed") is not None:
        parts.append(f"${record['costCrossed']} vs ${record['costFull']} full")
    parts.append(str(record.get("reason") or ""))
    return "  ".join(parts)


async def main(args: list[str], config_path: str | None = None) -> None:
    limit = 40
    task_id: str | None = None
    as_json = False
    payload = False
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--limit" and i + 1 < len(args):
            with suppress(ValueError):
                limit = min(int(args[i + 1]), 500)
            i += 2
        elif a in ("--task", "--task-id") and i + 1 < len(args):
            task_id = args[i + 1]
            i += 2
        elif a == "--json":
            as_json = True
            i += 1
        elif a == "--payload":
            payload = True
            i += 1
        else:
            i += 1

    router = await Outfall.init(config_path)
    try:
        path = router.crossings.path
        records = await asyncio.to_thread(
            read_crossings, path, limit, task_id=task_id, include_payload=True
        )
        if as_json:
            print(json.dumps({"records": records, "summary": summarise_crossings(records)}, indent=2))
            return
        if not path:
            print("no crossing log configured", file=sys.stderr)
            sys.exit(1)
        if not records:
            print(f"no crossings recorded in {path}")
            return
        summary = summarise_crossings(records)
        print(f"{path} — {summary['records']} records, {summary['crossings']} crossed")
        for record in records:
            print(_line(record))
            if payload and record.get("payload"):
                for message in record["payload"]:
                    role = message.get("role", "?")
                    content = message.get("content", "")
                    print(f"    [{role}] {content}")
    finally:
        await router.stop()


__all__ = ["main"]
