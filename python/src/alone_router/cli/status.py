"""Port of `src/cli/status.ts` — worker/remotes/quota/cost summary."""

from __future__ import annotations

from contextlib import suppress
from datetime import datetime
from typing import Any

from .validate import validate_issues


def status_text(router: Any) -> str:
    s = router.local.stats() if router.local else None
    cost = router.cost_tracker.summary()
    issues = validate_issues(router)

    worker_block: list[str] = [""]
    if s:
        worker_block += [
            f"  model:        {s.model_id} ({s.status})",
            f"  memory:       {s.memory_usage_mb}MB",
            f"  context:      {s.context_used}/{s.context_max}",
            f"  tokens gen:   {s.total_tokens_generated}",
            f"  avg latency:  {s.avg_latency_ms}ms",
        ]
    else:
        worker_block += ["  no worker loaded (local model unavailable)"]

    remotes = router.remotes.list()
    remote_block = [f"  {n}" for n in remotes] if remotes else ["  none configured"]

    tools = router.tools.list() if router.tools else []
    tools_block = [f"  {t}" for t in tools] if tools else ["  no tools enabled"]

    fallback = ", ".join(f"{f.provider}/{f.model}" for f in (router.config.delegation.fallback or [])) or "none"

    quota_block: list[str]
    quotas = router.quota_states()
    if quotas:
        quota_block = []
        for q in quotas:
            resets = q.resets_at
            with suppress(ValueError):
                resets = datetime.fromisoformat(q.resets_at.replace("Z", "+00:00")).strftime("%a %b %d %H:%M")
            quota_block.append(
                f"  {q.provider}: {q.used}/{q.limit} tokens ({q.percent_used}%)"
                + (" EXHAUSTED" if q.exhausted else "")
                + f", resets {resets}"
            )
    else:
        quota_block = ["  no provider quotas configured"]

    c = router.compression_stats()
    saver_block = (
        [f"  tool outputs: {c.calls} calls, {c.saved_chars:,} chars saved"]
        if c.calls > 0
        else ["  no tool outputs compressed yet"]
    )

    ask = router.ask_stats()
    ask_block = (
        [
            f"  remote asks: {ask['remoteAsks']}, knowledge hits: {ask['knowledgeHits']}, "
            f"cache: {ask['cacheHits']}, rejected: {ask['rejected']}"
        ]
        if any(ask.values())
        else ["  no asks yet"]
    )

    privacy = router.config.privacy
    if router.sanitizer and privacy is not None:
        privacy_block = [
            f"  gate: enabled ({privacy.mode})"
            + (f", block critical: {'yes' if privacy.block_on_critical else 'no'}")
            + (f", custom patterns: {len(privacy.patterns)}" if privacy.patterns else "")
            + (f"\n  audit log: {privacy.audit_log_path}" if privacy.audit_log_path else "")
        ]
    else:
        privacy_block = ["  gate: disabled"]

    validation_block = [f"  ! {i}" for i in issues] if issues else ["  ok"]

    lines: list[str] = [
        "WORKER",
        *worker_block,
        "",
        "REMOTES",
        *remote_block,
        "",
        "TOOLS",
        *tools_block,
        "",
        "DELEGATION",
        f"  targets:   {len(router.config.delegation.targets)}",
        f"  fallback:  {fallback}",
        f"  legacy:    {'yes (no privacy gate)' if router.config.legacy_delegation else 'no'}",
        "",
        "QUOTAS",
        *quota_block,
        "",
        "TOKEN SAVER",
        *saver_block,
        "",
        "ASK / TEACHER",
        *ask_block,
        "",
        "PRIVACY",
        *privacy_block,
        "",
        "COST",
        f"  worker:  {cost.worker.calls} calls, ${cost.worker.cost:.6f}, {cost.worker.avg_latency_ms}ms avg",
        f"  remote:  {cost.remote.calls} calls, ${cost.remote.cost:.6f}, {cost.remote.avg_latency_ms}ms avg",
        f"  total:   ${cost.total.cost:.6f} ({cost.total.tokens_in} in / {cost.total.tokens_out} out)",
        f"  session: {cost.session_duration_ms / 1000:.0f}s",
        "",
        "VALIDATION",
        *validation_block,
    ]
    return "\n".join(lines)


async def main(config_path: str | None = None) -> None:
    from alone_router.core.router import AloneRouter

    router = await AloneRouter.init(config_path)
    try:
        print(status_text(router))
    finally:
        await router.stop()
