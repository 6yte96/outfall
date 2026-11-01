"""Report what the router actually decided, from the shadow decision log.

The decision record (`contracts/decision_record.py`) is written on every turn and
read by nothing — that was deliberate while the schema settled. This is the first
reader: it turns the log into the numbers the escalation policy has to be set
from, instead of taste.

    python tools/decision_report.py --path ~/.outfall/config.decisions.jsonl
    python tools/decision_report.py --path ... --json > report.json

Pure functions over parsed records, so the report shape is testable without a
gateway.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

#: Complexity buckets the report groups turns into. The upper bound is exclusive;
#: the last one is nudged past 1.0 so a clamped score still lands somewhere.
BUCKETS: list[tuple[float, float]] = [(0.0, 0.25), (0.25, 0.5), (0.5, 0.75), (0.75, 1.01)]

MODES = ("answer", "help", "delegate")


def load(path: str | Path) -> list[dict[str, Any]]:
    """Read a decision log. A missing or partly-written file yields what parses."""
    p = Path(path).expanduser()
    try:
        text = p.read_text(encoding="utf-8")
    except OSError:
        return []
    out: list[dict[str, Any]] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(rec, dict):
            out.append(rec)
    return out


def _mode(rec: dict[str, Any]) -> str:
    return str((rec.get("decision") or {}).get("mode") or "?")


def _outcome(rec: dict[str, Any]) -> str:
    return str((rec.get("outcome") or {}).get("kind") or "?")


def _score(rec: dict[str, Any]) -> float:
    raw = ((rec.get("selfAssessment") or {}).get("inferred") or {}).get("score")
    try:
        return float(raw)
    except (TypeError, ValueError):
        return 0.0


def _recovered(rec: dict[str, Any]) -> bool:
    return bool((rec.get("outcome") or {}).get("recovered"))


def _latency(rec: dict[str, Any]) -> int | None:
    raw = (rec.get("outcome") or {}).get("latencyMs")
    return int(raw) if isinstance(raw, (int, float)) else None


def _tokens(rec: dict[str, Any]) -> tuple[int, int]:
    out = rec.get("outcome") or {}
    return int(out.get("tokensIn") or 0), int(out.get("tokensOut") or 0)


def _pct(values: list[int], q: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round(q * (len(ordered) - 1)))))
    return ordered[idx]


def summarise(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Distribution, escalation and recovery rates, and complexity buckets."""
    total = len(records)
    by_mode = {m: 0 for m in MODES}
    by_outcome: dict[str, int] = {}
    latencies: dict[str, list[int]] = {m: [] for m in MODES}
    tokens_in = tokens_out = recovered = declared = 0

    for rec in records:
        mode = _mode(rec)
        by_mode[mode] = by_mode.get(mode, 0) + 1
        outcome = _outcome(rec)
        by_outcome[outcome] = by_outcome.get(outcome, 0) + 1
        lat = _latency(rec)
        if lat is not None:
            latencies.setdefault(mode, []).append(lat)
        tin, tout = _tokens(rec)
        tokens_in += tin
        tokens_out += tout
        if _recovered(rec):
            recovered += 1
        if (rec.get("selfAssessment") or {}).get("declared"):
            declared += 1

    # A turn that was refused before the runtime, or stayed because it was
    # private, never had the option to escalate; counting it would understate the
    # escalation rate.
    considered = sum(
        n
        for outcome, n in by_outcome.items()
        if outcome not in ("refused", "stayed", "cancelled")
    )
    escalated = by_mode.get("delegate", 0)

    buckets: list[dict[str, Any]] = []
    for lo, hi in BUCKETS:
        members = [r for r in records if lo <= _score(r) < hi]
        buckets.append(
            {
                "lo": lo,
                "hi": round(min(hi, 1.0), 2),
                "count": len(members),
                "escalated": sum(1 for r in members if _mode(r) == "delegate"),
                "recovered": sum(1 for r in members if _recovered(r)),
                "avgLatencyMs": (
                    round(sum(_latency(r) or 0 for r in members) / len(members)) if members else None
                ),
            }
        )

    # Does the estimate discriminate? The spread of escalation rate across the
    # non-empty complexity buckets. Zero means the score is flat and is not what
    # drives escalation — which is a finding, not a failure of the report.
    rates = [
        b["escalated"] / b["count"] for b in buckets if b["count"] > 0
    ]
    separation = round(max(rates) - min(rates), 4) if len(rates) > 1 else 0.0

    return {
        "total": total,
        "byMode": by_mode,
        "byOutcome": by_outcome,
        "considered": considered,
        "escalated": escalated,
        "escalationRate": round(escalated / considered, 4) if considered else 0.0,
        "recovered": recovered,
        "recoveryRate": round(recovered / total, 4) if total else 0.0,
        "declared": declared,
        "declaredRate": round(declared / total, 4) if total else 0.0,
        "tokensIn": tokens_in,
        "tokensOut": tokens_out,
        "latency": {
            mode: {
                "count": len(vals),
                "p50": _pct(vals, 0.5),
                "p95": _pct(vals, 0.95),
            }
            for mode, vals in latencies.items()
        },
        "buckets": buckets,
        "estimateSeparation": separation,
        "estimateDiscriminates": separation >= 0.25,
    }


def format_text(rep: dict[str, Any]) -> str:
    """A report a person can read in a terminal — no tables library."""
    lines: list[str] = []
    add = lines.append
    add(f"turns            {rep['total']}")
    add(
        "modes            "
        + "  ".join(f"{m} {n}" for m, n in sorted(rep["byMode"].items()))
        + f"   escalating {rep['escalated']}/{rep['considered']} ({rep['escalationRate'] * 100:.1f}%)"
    )
    if rep["byOutcome"]:
        add("outcomes         " + "  ".join(f"{k} {v}" for k, v in sorted(rep["byOutcome"].items())))
    add(
        f"after a failure  {rep['recovered']} ({rep['recoveryRate'] * 100:.1f}%)"
        f"   declared    {rep['declared']} ({rep['declaredRate'] * 100:.1f}%)"
    )
    add(f"tokens           {rep['tokensIn']} in / {rep['tokensOut']} out")
    add("")
    verdict = (
        f"{rep['estimateSeparation']:.2f} — the estimate separates escalated from answered turns"
        if rep.get("estimateDiscriminates")
        else f"{rep['estimateSeparation']:.2f} — flat; escalation is not being driven by this estimate"
    )
    add(f"estimate separation  {verdict}")
    add("")
    add("complexity   turns  escalated  recovered  p50 latency")
    for b in rep["buckets"]:
        add(
            f"  {b['lo']:.2f}-{b['hi']:.2f}   {b['count']:5d}  {b['escalated']:9d}"
            f"  {b['recovered']:9d}  {b['avgLatencyMs'] if b['avgLatencyMs'] is not None else '-'}"
        )
    add("")
    add("mode       turns  p50 ms  p95 ms")
    for mode in sorted(rep["latency"]):
        lat = rep["latency"].get(mode) or {}
        add(
            f"  {mode:<8} {lat.get('count', 0):5d}  {lat.get('p50') if lat.get('p50') is not None else '-':>6}"
            f"  {lat.get('p95') if lat.get('p95') is not None else '-':>6}"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Report the gateway's decision log.")
    ap.add_argument("--path", required=True, help="decisions JSONL (config path + .decisions.jsonl)")
    ap.add_argument("--json", action="store_true", help="emit the raw report as JSON")
    args = ap.parse_args(argv)

    records = load(args.path)
    if not records:
        print(f"no decision records at {args.path}", file=sys.stderr)
        print("the log is on by default; set decisionLog.path if it lives elsewhere", file=sys.stderr)
        return 1
    rep = summarise(records)
    print(json.dumps(rep, indent=2) if args.json else format_text(rep))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
