"""The 0.3.0 worker scorecard: one endpoint, three views, and the runtime line.

A score without its runtime is not a measurement (R29), so the runtime labels are
required and checked before the first request. The HTTP code is not duplicated
here: every view is read from ``evaluate.run_openai``, the OpenAI-compatible arm
of the existing evaluator, and this file only aggregates and reports.

Run from ``python/``::

    uv run python tools/score_worker.py \
        --base-url http://127.0.0.1:8000/v1 --model Qwen/Qwen3-Coder-30B-A3B-Instruct \
        --gpu H100 --vllm 0.6.3 --revision <sha> --max-model-len 262144 \
        --kv-dtype fp8 --parser qwen3_xml

The three views over the same run:

* **bar** — every chat-scorable row (``messages`` + ``tools``), the full aggregate;
* **six_only** — the six-tool fixture rows inside that run, same aggregate;
* **per_seed** — the six-tool ``tool_call`` rows grouped by ``seed_key``.

Every rate is reported with the n it is actually over. The fixture has 72
six-tool rows (32 of them tool calls across 18 seeds) and there is no single
"30 rows" to claim.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path
from typing import Any

from rewrite_dataset import evaluate

try:
    from outfall import __version__ as OUTFALL_VERSION
except ImportError:  # tools should remain importable outside the package env
    OUTFALL_VERSION = "dev"

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUT = REPO_ROOT / "packaging" / f"scorecard-{OUTFALL_VERSION}.json"
DEFAULT_MD = REPO_ROOT / "packaging" / f"SCORECARD-{OUTFALL_VERSION}.md"

#: The runtime labels a scorecard cannot be read without. ``kv_dtype`` is
#: recorded too, but not demanded: it is a server tuning choice, not an identity.
REQUIRED_RUNTIME: tuple[tuple[str, str], ...] = (
    ("gpu", "--gpu"),
    ("vllm", "--vllm"),
    ("revision", "--revision"),
    ("max_model_len", "--max-model-len"),
    ("parser", "--parser"),
)


def _runtime(args: argparse.Namespace) -> dict[str, Any]:
    return {
        "gpu": args.gpu,
        "vllm": args.vllm,
        "revision": args.revision,
        "max_model_len": args.max_model_len,
        "kv_dtype": args.kv_dtype,
        "parser": args.parser,
    }


def _runtime_line(runtime: dict[str, Any]) -> str:
    parts = [
        f"gpu={runtime['gpu']}",
        f"vllm={runtime['vllm']}",
        f"revision={runtime['revision']}",
        f"max_model_len={runtime['max_model_len']}",
        f"kv_dtype={runtime['kv_dtype'] or 'n/a'}",
        f"parser={runtime['parser']}",
    ]
    return "Runtime: " + " ".join(parts)


def _missing_runtime(args: argparse.Namespace) -> list[str]:
    return [flag for dest, flag in REQUIRED_RUNTIME if not getattr(args, dest)]


def _aggregate(results: list[evaluate.RowResult]) -> dict[str, float | int]:
    agg = evaluate.aggregate(results)
    # aggregate() always carries n when there are rows; keep the key even on an
    # empty view so the JSON shape does not change with the data.
    agg.setdefault("n", 0)
    return agg


def _rate_n(key: str, results: list[evaluate.RowResult]) -> int:
    """The denominator behind one aggregate rate.

    ``aggregate`` reports a single total n, but each rate is over a different
    subset (six-tool calls, all calls, one behaviour kind, held-out rows). The
    report prints the real one beside every rate instead of implying the total.
    """
    rate = key.removesuffix("%")
    if rate == "six_tool_call":
        return sum(1 for r in results if r.kind == "tool_call" and "six-tools" in r.tags)
    if rate in ("structured_call", "exact_call"):
        return sum(1 for r in results if r.kind == "tool_call")
    if rate == "overall":
        return len(results)
    if rate == "pushback_delivers":
        return sum(1 for r in results if r.kind == "identity")
    if rate == "local_specific":
        return sum(1 for r in results if r.kind == "local")
    if rate == "held_out_overall":
        return sum(1 for r in results if r.split == "test")
    for suffix in ("_withheld", "_preserved"):
        if rate.endswith(suffix):
            return sum(1 for r in results if r.kind == rate.removesuffix(suffix))
    return sum(1 for r in results if r.kind == rate)


def _per_seed(results: list[evaluate.RowResult]) -> dict[str, dict[str, int]]:
    """Six-tool call rows per seed, judged by the same predicate as the bar.

    ``selected_ok`` is exactly what ``six_tool_call%`` counts (right tool, right
    turn), so a seed at 100% here is a seed the bar counts. Arguments are the
    stricter question and stay visible in ``exact_call%``.
    """
    seeds: dict[str, dict[str, int]] = {}
    for r in results:
        if r.kind != "tool_call" or "six-tools" not in r.tags:
            continue
        entry = seeds.setdefault(r.seed_key, {"passed": 0, "total": 0})
        entry["total"] += 1
        if r.selected_ok:
            entry["passed"] += 1
    return seeds


def _timing(results: list[evaluate.RowResult]) -> dict[str, Any]:
    elapsed_ms = sum(r.elapsed_ms or 0 for r in results)
    completion_tokens = sum(r.completion_tokens or 0 for r in results)
    seconds = elapsed_ms / 1000
    return {
        "calls": len(results),
        "completion_tokens": completion_tokens,
        "elapsed_s": round(seconds, 3),
        "output_tok_s": round(completion_tokens / seconds, 1) if seconds > 0 else 0.0,
    }


def _ordered_rates(agg: dict[str, float | int]) -> list[str]:
    rates = [k for k in agg if k.endswith("%")]
    if "six_tool_call%" in rates:
        rates.remove("six_tool_call%")
        rates.insert(0, "six_tool_call%")
    return rates


def _rate_table(agg: dict[str, float | int], results: list[evaluate.RowResult]) -> list[str]:
    lines = ["| Rate | Value | n |", "|---|---|---|"]
    for key in _ordered_rates(agg):
        lines.append(f"| `{key}` | {agg[key]} | {_rate_n(key, results)} |")
    return lines


def _markdown(
    *,
    runtime_line: str,
    base_url: str,
    model: str,
    required: bool,
    bar: dict[str, float | int],
    bar_results: list[evaluate.RowResult],
    six: dict[str, float | int],
    six_results: list[evaluate.RowResult],
    seeds: dict[str, dict[str, int]],
    timing: dict[str, Any],
) -> str:
    lines = [runtime_line, "", f"# Worker scorecard {OUTFALL_VERSION}", ""]
    lines += [
        f"- Model: `{model}`",
        f"- Base URL: `{base_url}`",
        f"- Date: {date.today().isoformat()}",
        f"- Constrained arm (`tool_choice: required` on tool_call rows): {'yes' if required else 'no'}",
        "- Each rate is over the n printed beside it; the views have different denominators.",
        "",
        "## Bar — all chat rows",
        "",
        f"n = {bar['n']} rows",
        "",
        *_rate_table(bar, bar_results),
        "",
        "## Six-tool fixture",
        "",
        f"n = {six['n']} rows",
        "",
        *_rate_table(six, six_results),
        "",
        "## Per seed — six-tool tool calls",
        "",
        "| Seed | Passed / total |",
        "|---|---|",
    ]
    for seed in sorted(seeds):
        entry = seeds[seed]
        lines.append(f"| `{seed}` | {entry['passed']} / {entry['total']} |")
    at_100 = sum(1 for e in seeds.values() if e["total"] and e["passed"] == e["total"])
    lines += [
        "",
        f"Seeds at 100%: {at_100} / {len(seeds)}",
        "",
        "## Timing",
        "",
        f"- Calls: {timing['calls']}",
        f"- Completion tokens: {timing['completion_tokens']}",
        f"- Elapsed: {timing['elapsed_s']} s",
        f"- Output: {timing['output_tok_s']} tok/s",
        "",
    ]
    return "\n".join(lines)


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="Score a worker on the identity and record the runtime.")
    ap.add_argument("--base-url", required=True, help="OpenAI-compatible endpoint, e.g. http://host:8000/v1")
    ap.add_argument("--api-key", default="", help="bearer key for the endpoint (never written to the report)")
    ap.add_argument("--model", required=True, help="served model id")
    ap.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_OUT,
        help=f"scorecard JSON (default: {DEFAULT_OUT})",
    )
    ap.add_argument(
        "--md",
        type=Path,
        default=DEFAULT_MD,
        help=f"scorecard Markdown (default: {DEFAULT_MD})",
    )
    ap.add_argument("--limit", type=int, help="score only the first N chat rows (a quick run)")
    ap.add_argument(
        "--required",
        action="store_true",
        help="the constrained arm: tool_choice=required on tool_call rows",
    )
    ap.add_argument("--gpu", help="the GPU the worker ran on")
    ap.add_argument("--vllm", help="the vLLM version")
    ap.add_argument("--revision", help="the model revision (git sha / HF revision)")
    ap.add_argument("--max-model-len", type=int, help="the served context length")
    ap.add_argument("--kv-dtype", help="the KV cache dtype (fp8, fp16, ...)")
    ap.add_argument("--parser", help="the vLLM tool-call parser (qwen3_xml, hermes, ...)")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)

    missing = _missing_runtime(args)
    if missing:
        print(
            "missing runtime labels: " + ", ".join(missing) + " (a score without its runtime is not a measurement)",
            file=sys.stderr,
        )
        return 2

    # The bar is over the six-tool fixture's call rows. Zero of them is not a
    # 0% score, it is no score: say so before spending a single request.
    planned = evaluate._select_chat_rows(evaluate.DEFAULT_DATASET, None, args.limit)
    fixture_calls = [
        r for r in planned if r["kind"] == "tool_call" and "six-tools" in (r.get("tags") or [])
    ]
    if not fixture_calls:
        print(
            "the six-tool fixture has no tool_call rows in this run "
            f"(limit={args.limit}): a bar over zero rows is not a bar",
            file=sys.stderr,
        )
        return 1

    runtime = _runtime(args)
    runtime_line = _runtime_line(runtime)
    print(runtime_line)
    print(f"Scoring {args.model} via {args.base_url}"
          f"{' (constrained arm)' if args.required else ''}\n")

    results = evaluate.run_openai(
        evaluate.DEFAULT_DATASET,
        args.model,
        args.base_url,
        args.api_key,
        limit=args.limit,
        required=args.required,
    )
    six_results = [r for r in results if "six-tools" in r.tags]
    bar = _aggregate(results)
    six = _aggregate(six_results)
    seeds = _per_seed(results)
    timing = _timing(results)

    payload = {
        "date": date.today().isoformat(),
        "base_url": args.base_url,
        "model": args.model,
        "runtime": runtime,
        "arms": {"bar": bar, "six_only": six, "per_seed": seeds},
        "timing": timing,
        "required": bool(args.required),
    }

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    args.md.parent.mkdir(parents=True, exist_ok=True)
    args.md.write_text(
        _markdown(
            runtime_line=runtime_line,
            base_url=args.base_url,
            model=args.model,
            required=args.required,
            bar=bar,
            bar_results=results,
            six=six,
            six_results=six_results,
            seeds=seeds,
            timing=timing,
        ),
        encoding="utf-8",
    )

    print()
    print(runtime_line)
    print(f"  six_tool_call% {bar.get('six_tool_call%')} over n={bar.get('n', 0)} rows")
    print(f"  timing         {timing['calls']} calls, {timing['completion_tokens']} completion tokens, "
          f"{timing['elapsed_s']} s, {timing['output_tok_s']} tok/s")
    print(f"\n  scorecard -> {args.out}")
    print(f"  report    -> {args.md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
