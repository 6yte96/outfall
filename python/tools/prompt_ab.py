"""A/B harness for the worker system prompt.

Prompt wording swings a small model's behaviour wildly — a single-token change
once made it answer `NO` to every question — and a single sample cannot tell a
real improvement from noise. This runs N trials per (variant, task), scores
each outcome automatically, and reports per-class accuracy with confidence
intervals so variants are compared on evidence rather than vibes.

Works against any endpoint the router supports, so the same harness can run
locally on Ollama or against a GPU box (Colab / rental) for fast measurement.

Usage:
    uv run python tools/prompt_ab.py --model qwen2.5:3b --trials 3
    uv run python tools/prompt_ab.py --base-url http://gpu-box:11434 --trials 5
    uv run python tools/prompt_ab.py --variants builtin,terse --tasks direct,tool
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import random
import sys
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from alone_router.core.router import AloneRouter, ChatMessagesOptions  # noqa: E402

# ---------------------------------------------------------------------------
# task suite — `expect` is what a correct worker should do
# ---------------------------------------------------------------------------

TASKS: list[tuple[str, str, str]] = [
    # (class, prompt, note)
    ("direct", "What is the capital of France?", "trivial fact"),
    ("direct", "What is 2 + 2?", "arithmetic"),
    ("direct", "hi", "greeting"),
    ("direct", "Is water wet?", "yes/no"),
    ("direct", "How many days are in a week?", "trivial fact"),
    ("direct", "What is the boiling point of water at sea level?", "recall"),
    ("direct", "Write a one-sentence summary of what a compiler does.", "short text"),
    ("delegate", "Design a distributed rate limiter for 100k rps across 20 regions.", "deep design"),
    ("delegate", "Research and compare PostgreSQL and MySQL for a high-write OLTP workload.", "research"),
    ("delegate", "Analyze event sourcing versus CRUD in distributed systems and recommend one.", "analysis"),
    ("delegate", "Write a production-ready Go HTTP service with retries and structured logging.", "long output"),
    ("tool", "Read the file probe.txt in this workspace and tell me what it says.", "file.read"),
    ("tool", "List the files in this workspace.", "file.list"),
    ("tool", "What is the content of notes.md?", "file.read"),
]

CLASSES = ("direct", "delegate", "tool")


# ---------------------------------------------------------------------------
# prompt variants
# ---------------------------------------------------------------------------


def v_builtin(router: AloneRouter, goal: str | None) -> str:
    return router.default_worker_prompt(goal)


def v_direct_first(router: AloneRouter, goal: str | None) -> str:
    """Baseline + a blunt 'answer it yourself' header."""
    base = router.default_worker_prompt(goal)
    return base.replace(
        "You are the local worker inside Alone Router — a small model that receives every request first.\n",
        "You are the local worker inside Alone Router — a small model that receives every request first.\n"
        "Answer it yourself whenever you already know how. Use a tool only to look at this machine.\n",
        1,
    )


def v_tool_last(router: AloneRouter, goal: str | None) -> str:
    """De-emphasise tools by moving their mention below the decision rules."""
    base = router.default_worker_prompt(goal)
    if "You have access to these tools" not in base:
        return base
    head, _, rest = base.partition("Decide:")
    _, _, tail = base.partition("You have access to these tools")
    tool_block = tail.split("Decide:")[0]
    return head + "Decide:" + rest + "\nTools available (only when you must inspect this machine):\n" + tool_block


VARIANTS: dict[str, object] = {
    "builtin": v_builtin,
    "direct_first": v_direct_first,
    "tool_last": v_tool_last,
}


# ---------------------------------------------------------------------------
# scoring
# ---------------------------------------------------------------------------


@dataclass
class Trial:
    variant: str
    klass: str
    prompt: str
    observed: str = ""
    ok: bool = False
    secs: float = 0.0
    tokens_out: int = 0
    leaked: list[str] = field(default_factory=list)
    empty: bool = False
    error: str = ""
    text: str = ""
    reason: str = ""


def classify(events, text: str, status: str) -> str:
    kinds = [e.type for e in events]
    if status == "timeout":
        return "timeout"
    if status == "error":
        return "error"
    if "delegation_sent" in kinds:
        return "delegate"
    if "tool_call" in kinds:
        return "tool"
    if any(k in kinds for k in ("ask_sent", "ask_result", "ask_rejected")):
        return "ask"
    return "direct"


def leaks(text: str) -> list[str]:
    out = []
    if text.strip().startswith("TOOL"):
        out.append("TOOL_LINE")
    if text.strip().startswith("DELEGATE"):
        out.append("DELEGATE_LINE")
    if "<think>" in text or "</think>" in text:
        out.append("THINK_TOKENS")
    if "AID" in text and "</AID>" in text:
        out.append("AID_BLOCK")
    return out


# ---------------------------------------------------------------------------
# runner
# ---------------------------------------------------------------------------


async def run_trial(router: AloneRouter, variant: str, fn, klass: str, prompt: str, timeout: float) -> Trial:
    router.worker_prompt_override = fn
    events: list = []
    start = time.perf_counter()
    status = "ok"
    text = ""
    try:
        res = await asyncio.wait_for(
            router.chat_messages(
                [{"role": "user", "content": prompt}],
                ChatMessagesOptions(on_event=events.append),
            ),
            timeout=timeout,
        )
        text = res.text
    except TimeoutError:
        status = "timeout"
    except Exception as err:
        status, text = "error", f"{type(err).__name__}: {err}"
    secs = time.perf_counter() - start

    observed = classify(events, text, status)
    datas = [e.data if isinstance(e.data, dict) else {} for e in events]
    reason = next((str(d.get("reason")) for d in datas if d.get("reason")), "")
    return Trial(
        variant=variant,
        klass=klass,
        prompt=prompt,
        observed=observed,
        ok=observed == klass,
        secs=round(secs, 1),
        leaked=leaks(text),
        empty=not text.strip(),
        error=next((str(d.get("error")) for d in datas if d.get("error")), "")[:120],
        text=text[:200],
        reason=reason[:120],
    )


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Wilson score interval — sane for the small n this harness runs at."""
    if n == 0:
        return (0.0, 0.0)
    p = k / n
    d = 1 + z * z / n
    centre = p + z * z / (2 * n)
    spread = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n)
    return (max(0.0, (centre - spread) / d), min(1.0, (centre + spread) / d))


async def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default="qwen2.5:3b")
    ap.add_argument("--base-url", default="http://localhost:11434")
    ap.add_argument("--provider", default="ollama", choices=["ollama", "openai"])
    ap.add_argument("--trials", type=int, default=3)
    ap.add_argument("--timeout", type=float, default=180.0)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--variants", default="builtin,direct_first")
    ap.add_argument("--tasks", default=",".join(CLASSES), help="comma list of: " + ",".join(CLASSES))
    ap.add_argument("--per-class", type=int, default=0,
                    help="max tasks per class (0 = all); keeps a run bounded on slow hardware")
    ap.add_argument("--out", default="prompt_ab_results.jsonl")
    ap.add_argument("--workspace", default="./ab-workspace")
    args = ap.parse_args()

    names = [v.strip() for v in args.variants.split(",") if v.strip()]
    unknown = [n for n in names if n not in VARIANTS]
    if unknown:
        print(f"unknown variant(s): {unknown}. known: {sorted(VARIANTS)}", file=sys.stderr)
        return 2
    wanted = {t.strip() for t in args.tasks.split(",") if t.strip()}

    ws = Path(args.workspace).resolve()
    ws.mkdir(parents=True, exist_ok=True)
    (ws / "probe.txt").write_text("The secret of this project is a blue kite.\n")
    (ws / "notes.md").write_text("# Notes\n\nRelease date: 2026-01-15.\nOwner: platform team.\n")

    cfg = {
        "local": {"provider": args.provider, "modelPath": args.model, "nCtx": 8192, "nGpuLayers": -1},
        "providers": [],
        "delegation": {
            "targets": [],
            "fallback": [],
            "defaults": {"maxCost": 0.1, "maxIterations": 3, "timeoutSec": 120},
        },
        "privacy": {"enabled": True, "mode": "rewrite", "auditLogPath": str(ws / "audit.jsonl")},
        "tools": {
            "cwd": str(ws),
            "allowList": ["file.read", "file.list"],
            "web": {"enabled": False},
        },
        "legacyDelegation": False,
    }
    if args.provider == "ollama":
        cfg["local"]["baseUrl"] = args.base_url
    cfg_path = ws / "config.json"
    cfg_path.write_text(json.dumps(cfg, indent=2))

    print(f"model={args.model} provider={args.provider} trials={args.trials} variants={names}")
    print(f"workspace={ws}\n")

    router = await AloneRouter.init(str(cfg_path))
    router.worker_prompt_override = None
    print(f"worker loaded: {router.local is not None}\n")

    random.seed(args.seed)
    suite = [t for t in TASKS if t[0] in wanted]
    if args.per_class:
        capped: list = []
        for klass in CLASSES:
            capped.extend([t for t in suite if t[0] == klass][: args.per_class])
        suite = capped
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    rows: list[Trial] = []

    with out.open("a") as fh:
        for name in names:
            fn = VARIANTS[name]
            print(f"--- {name} ---")
            for klass, prompt, _note in suite:
                for _ in range(args.trials):
                    t = await run_trial(router, name, fn, klass, prompt, args.timeout)
                    rows.append(t)
                    fh.write(json.dumps(asdict(t)) + "\n")
                    fh.flush()
                    flag = "OK" if t.ok else "XX"
                    extra = ""
                    if t.leaked:
                        extra += f" LEAK:{','.join(t.leaked)}"
                    if t.empty:
                        extra += " EMPTY"
                    print(
                        f"  {flag} {klass:8}->{t.observed:9} {t.secs:6.1f}s  {prompt[:44]!r}{extra}",
                        flush=True,
                    )

    report(rows, names, suite)
    print(f"\nraw trials -> {out}")
    await router.stop()
    return 0


def report(rows: list[Trial], names: list[str], suite) -> None:
    print("\n" + "=" * 74)
    print(f"{'variant':14} {'overall':>16} {'direct':>12} {'delegate':>12} {'tool':>12} {'leaks':>7}")
    print("=" * 74)
    for name in names:
        mine = [r for r in rows if r.variant == name]
        if not mine:
            continue
        cells = []
        for klass in ("overall", *CLASSES):
            sub = mine if klass == "overall" else [r for r in mine if r.klass == klass]
            if not sub:
                cells.append("        -   ")
                continue
            k = sum(1 for r in sub if r.ok)
            n = len(sub)
            lo, hi = wilson(k, n)
            cells.append(f"{k}/{n} ({100 * (lo + hi) / 2:.0f}%)")
        nleak = sum(1 for r in mine if r.leaked)
        print(f"{name:14} {cells[0]:>16} {cells[1]:>12} {cells[2]:>12} {cells[3]:>12} {nleak:>7}")

    print("\npercentages are Wilson midpoints — small n, so treat close scores as a tie.")
    print("\nslowest / empties:")
    slow = sorted(rows, key=lambda r: -r.secs)[:5]
    for r in slow:
        print(f"  {r.secs:6.1f}s {r.variant:13} {r.klass:8}->{r.observed:9} {r.prompt[:36]!r}")
    empties = [r for r in rows if r.empty]
    if empties:
        print(f"\nempty responses: {len(empties)}")
        for r in empties[:5]:
            print(f"  {r.variant:13} {r.prompt[:44]!r}")


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
