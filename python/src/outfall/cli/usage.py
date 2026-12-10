"""Port of `src/cli/usage.ts` — usage analytics from the request log.

The numbers come from `core/request_log.summarise_usage`, the same function the
dashboard's Usage tab reads through `/api/usage`. One definition of "a request",
one definition of a call, so the terminal and the browser cannot disagree.
"""

from __future__ import annotations

import json

from outfall.core.config import ConfigManager
from outfall.core.request_log import log_path_for, read_entries, summarise_usage


async def main(args: list[str], config_path: str | None = None) -> None:
    to_json = False
    log_path: str | None = None
    # The default is the last 24 hours: the failure/success ratios are for
    # deciding what to do now, and a lifetime average hides a regression that
    # started today. `--all` is the history.
    hours: float | None = 24.0
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--json":
            to_json = True
            i += 1
        elif a == "--all":
            hours = None
            i += 1
        elif a == "--hours" and i + 1 < len(args):
            try:
                value = float(args[i + 1])
            except ValueError:
                value = 24.0
            hours = value if value > 0 else None
            i += 2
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
    path = log_path or log_path_for(config.source_path, config.request_log)
    entries = read_entries(path)
    summary = summarise_usage(entries, hours=hours)
    totals = summary["totals"]

    worker_tokens = totals["workerTokensIn"] + totals["workerTokensOut"]
    remote_tokens = totals["remoteTokensIn"] + totals["remoteTokensOut"]
    trend = summary["trend"]
    peak = max((point["tokens"] for point in trend), default=0)

    per_provider: list[str] = []
    for name, p in summary["providers"].items():
        failed = f", {p['failed']} failed" if p["failed"] else ""
        tokens = p["tokensIn"] + p["tokensOut"]
        per_provider.append(f"  {name}: {p['calls']} calls, {tokens:,} tokens, ${p['cost']:.4f}{failed}")

    trend_lines: list[str] = []
    for point in trend:
        bar = "█" * max(1, round((point["tokens"] / peak) * 24)) if peak else ""
        trend_lines.append(f"  {point['day']}: {point['tokens']:>9,} tokens {bar}")

    if to_json:
        print(json.dumps({"path": path, **summary}, indent=2))
        return

    window = f"last {hours:g}h" if hours else "all time"
    lines = [
        f"usage log:    {path} ({window}){' (empty or missing)' if not entries else ''}",
        "",
        "TOTALS",
        f"  requests:    {totals['requests']}",
        f"  remote:      {totals['remoteCalls']} calls, ${totals['remoteCost']:.4f}, {remote_tokens:,} tokens",
        f"  worker:      {totals['workerCalls']} calls, {worker_tokens:,} tokens (local, $0)",
        f"  errors:      {totals['errors']}",
        "",
        "PER PROVIDER",
        *(per_provider or ["  no remote usage recorded"]),
        "",
        "TREND (last 14 days)",
        *(trend_lines or ["  no data"]),
        "",
    ]
    print("\n".join(lines))


__all__ = ["main"]
