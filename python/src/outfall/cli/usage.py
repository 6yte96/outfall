"""Port of `src/cli/usage.ts` — usage analytics from the request log."""

from __future__ import annotations

import json
from collections import defaultdict

from outfall.core.config import ConfigManager
from outfall.core.request_log import log_path_for, read_entries


def _load_entries(path: str) -> list[dict]:
    # Shared with the dashboard's Usage tab: one parser, one tolerance for
    # torn lines, one wire shape.
    return read_entries(path)


def _log_path_for(config: ConfigManager) -> str:
    return log_path_for(config.source_path, config.request_log)


def _day_key(ts: str) -> str:
    return ts[:10]


async def main(args: list[str], config_path: str | None = None) -> None:
    to_json = False
    log_path: str | None = None
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--json":
            to_json = True
            i += 1
        elif a == "--path" and i + 1 < len(args):
            log_path = args[i + 1]
            i += 2
        elif a == "--config" and i + 1 < len(args):
            config_path = args[i + 1]
            i += 2
        elif a.startswith("--config="):
            config_path = a[len("--config=") :]
            i += 1
        else:
            i += 1

    config = await ConfigManager.load(config_path)
    path = log_path or _log_path_for(config)
    entries = _load_entries(path)

    remote = [e for e in entries if e["kind"] == "remote"]
    worker = [e for e in entries if e["kind"] == "worker"]

    def total_tokens(arr: list[dict]) -> int:
        return sum(e["tokensIn"] + e["tokensOut"] for e in arr)

    def total_cost(arr: list[dict]) -> float:
        return float(sum(e["cost"] for e in arr))

    by_provider: dict[str, list[dict]] = defaultdict(list)
    for e in remote:
        by_provider[e["provider"] or "unknown"].append(e)

    days: dict[str, list[dict]] = defaultdict(list)
    for e in entries:
        days[_day_key(e["ts"])].append(e)
    trend = sorted(days.items())[-14:]
    max_day = max((total_tokens(es) for _, es in trend), default=0)

    per_provider: list[str] = []
    for p, es in by_provider.items():
        failed = sum(1 for e in es if not e["ok"])
        per_provider.append(
            f"  {p}: {len(es)} calls, {total_tokens(es):,} tokens, ${total_cost(es):.4f}"
            + (f", {failed} failed" if failed else "")
        )

    trend_lines: list[str] = []
    for d, es in trend:
        t = total_tokens(es)
        bar = "█" * max(1, round((t / max_day) * 24)) if max_day else ""
        trend_lines.append(f"  {d}: {t:>9,} tokens {bar}")

    errors = sum(1 for e in entries if not e["ok"])

    lines = [
        f"usage log:    {path}{' (empty or missing)' if not entries else ''}",
        "",
        "TOTALS",
        f"  requests:    {len(entries)}",
        f"  remote:      {len(remote)} calls, ${total_cost(remote):.4f}, {total_tokens(remote):,} tokens",
        f"  worker:      {len(worker)} calls, {total_tokens(worker):,} tokens (local, $0)",
        f"  errors:      {errors}",
        "",
        "PER PROVIDER",
        *(per_provider or ["  no remote usage recorded"]),
        "",
        "TREND (last 14 days)",
        *(trend_lines or ["  no data"]),
        "",
    ]

    if to_json:
        print(
            json.dumps(
                {
                    "path": path,
                    "totals": {
                        "requests": len(entries),
                        "remoteCalls": len(remote),
                        "remoteCost": round(total_cost(remote), 4),
                        "remoteTokens": total_tokens(remote),
                        "workerTokens": total_tokens(worker),
                        "errors": errors,
                    },
                    "providers": {p: len(es) for p, es in by_provider.items()},
                },
                indent=2,
            )
        )
    else:
        print("\n".join(lines))


__all__ = ["main"]
