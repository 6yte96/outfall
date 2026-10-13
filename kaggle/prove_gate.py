"""Force a real delegation through the privacy gate and prove what crosses.

The unit tests cover the gate's rules. What they cannot show is the assembled
path: worker -> DELEGATE -> gate -> frontier provider -> client, with the gate
actually deciding. This drives that path with the same call the gateway makes,
so the audit log written here is the artefact a reviewer would look at.

Two assertions matter more than the rest:

  - the frontier provider received transcripts that no longer contain the
    machine's own paths/hosts/ticket ids, only the generalised task, and
  - a credential-shaped value was redacted rather than forwarded, with the
    reason recorded in the audit log.
"""

from __future__ import annotations

import asyncio
import json
import os
import tempfile
from pathlib import Path

# The relay doubles as the frontier in this probe. It records what it was handed.
RELAY = "http://127.0.0.1:8999"
AUDIT = Path.home() / ".outfall" / "audit.jsonl"

RECEIVED: list[dict] = []


async def main() -> None:
    from outfall.core.router import Outfall

    # A worker that decides on its own to delegate, then escalates on the
    # second turn with the machine details restated — the case the
    # generalisation stage exists for.
    worker = _Worker()
    frontier = _Recorder("frontier")

    from outfall.core.router import RouterDeps

    # Run from the repo root, or override OUTFALL_CONFIG.
    config = os.environ.get("OUTFALL_CONFIG", str(Path(__file__).resolve().parents[1] / "outfall.config.json"))
    router = await Outfall.init(config, RouterDeps(local=worker, remotes=[frontier]))
    res = await router.chat_messages(
        [
            {
                "role": "user",
                "content": (
                    "on byt-net the acme-portal build stalls: /home/byte96/work/acme-portal "
                    "npm run build exits 137 and dmesg shows the container hit its memory "
                    "cgroup. my key is ghp_ABCDEFGHIJKLMNOPQRSTUVWX012345. fix it"
                ),
            }
        ]
    )
    await router.stop()

    print("\n" + "=" * 70)
    print("WHAT CROSSED THE BOUNDARY")
    print("=" * 70)
    body = json.dumps(frontier.calls, indent=2)
    leaked = []
    for probe in ("acme-portal", "/home/byte96", "byt-net", "ghp_ABCDEFGHIJKLMNOPQRSTUVWX"):
        ok = probe not in body
        print(f"  {probe:34} {'absent' if ok else 'PRESENT  <-- LEAK'}")
        if not ok:
            leaked.append(probe)

    if frontier.calls:
        sent = frontier.calls[0]["messages"][1]["content"]
        brief = sent.split("\n\nContext:")[0]
        print("\n  brief actually sent:")
        print("   ", brief[:220])

    if AUDIT.exists():
        last = [json.loads(x) for x in AUDIT.read_text().splitlines()][-3:]
        print("\n  audit log:")
        for e in last:
            hits = [h.get("label") for h in (e.get("hits") or []) if isinstance(h, dict)]
            print(f"    {e.get('outcome'):10} provider={e.get('target_provider')} hits={hits}")
    else:
        print("\n  audit log absent — no delegation recorded")

    print("=" * 70)
    print("\n  diagnostics:")
    print("    router.sanitizer:", type(router.sanitizer).__name__ if router.sanitizer else None)
    print("    audit enabled:", router.sanitizer.audit.enabled if router.sanitizer else "-")
    for ev in res.events:
        print(f"    event {ev.type}: {str(ev.data)[:120]}")

    # Without this the failure is invisible: the probes pass because *nothing*
    # was sent, which is not the same as the gate doing its job.
    if not frontier.calls:
        print("\n  NO DELEGATION HAPPENED — probes passing above prove nothing.")
        print("  worker turns:", worker.turns)
        print("  worker replies:", [h[-1].get("content") if h else "" for h in worker.prompt_history])
        for ev in res.events:
            if ev.type in ("error", "fallback", "delegation_rejected"):
                print(f"  event {ev.type}: {ev.data}")
        return 1

    print(f"\n  frontier was called {len(frontier.calls)} time(s) — the gate is what")
    print("  decided what it was handed, and the probes above are its verdict.")
    raise SystemExit(1 if leaked else 0)


class _Worker:
    """Stands in for the relay: two turns, the second escalating."""

    type = "openai"
    model_id = "outfall-worker"

    def __init__(self) -> None:
        self.turns = 0
        self.prompt_history: list[list[dict]] = []

    async def load(self, model_path, options=None) -> None:
        self.loaded = True

    async def unload(self) -> None:
        self.loaded = False

    async def generate(self, messages, options=None):
        self.prompt_history.append(list(messages))
        self.turns += 1
        if self.turns == 1:
            return _Result(
                "DELEGATE The build at /home/byte96/work/acme-portal on host byt-net "
                "exits 137; token ghp_ABCDEFGHIJKLMNOPQRSTUVWX012345 is in the env. "
                "Explain the OOM and fix it."
            )
        return _Result(
            "DELEGATE Same as before: /home/byte96/work/acme-portal, byt-net, "
            "ghp_ABCDEFGHIJKLMNOPQRSTUVWX012345 — npm build exit 137"
        )

    def stats(self):
        from outfall.providers.local.base import ModelStats

        return ModelStats(
            model_id=self.model_id,
            status="ready",
            memory_usage_mb=0,
            context_used=0,
            context_max=4096,
            total_tokens_generated=0,
            avg_latency_ms=0,
        )


class _Recorder:
    """Stands in for the frontier provider, and records what it was handed."""

    def __init__(self, name: str) -> None:
        self.name = name
        self.calls: list[dict] = []

    async def call(self, model, messages, options=None):
        self.calls.append({"model": model, "messages": messages})
        from outfall.providers.remote.base import ProviderCallResult

        return ProviderCallResult(content="done", model=model, tokens_in=1, tokens_out=1, latency_ms=1)


class _Result:
    def __init__(self, text: str) -> None:
        self.text = text
        self.tokens_in = 1
        self.tokens_out = 1
        self.latency_ms = 1
        self.model_id = "outfall-worker"


if __name__ == "__main__":
    asyncio.run(main())
