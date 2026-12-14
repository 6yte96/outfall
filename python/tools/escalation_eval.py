"""Outcome-based escalation evaluation: worker, frontier and escalated on one suite.

Runs every task in a manifest three ways -- worker only, frontier only, and the
escalated policy -- and reports what the measurement plan asks for: pass rate
per mode, the oracle-defined needed-help set, escalation precision and recall,
and the two conversion rates (``docs/team/research/reliable-frontier-escalation.md``
§ "Measurement: define needed help with an oracle, then count").

Definitions, because they are the experiment and not an implementation detail:

* **needed help** -- the worker run fails the task's check and the frontier run
  passes it. That is the oracle set: the task is one the worker cannot do and
  the frontier can.
* **crossed** -- the escalated run added at least one ``prepared`` record to the
  crossing ledger. ``privacy/crossing.py`` writes that record *before* the
  provider call, so it is the router committing to cross; ``ok: true`` result
  records are counted separately and the report says both.
* **triggered** -- the escalated turn asked for the frontier: a request-log
  turn row with outcome ``delegated``/``helped``, a remote call row, or a
  prepared crossing.
* **precision** -- crossed escalated runs that needed help / crossed escalated
  runs. **recall** -- crossed escalated runs that needed help / needed-help
  tasks. A zero denominator is ``n/a``, never ``0%``: nothing was measured.
* **conversion** -- trigger -> crossing, and crossing -> solved.

Artifacts are attributed to a run by byte window: the request log
(``core/request_log.py``: ``kind``, ``tokensIn``, ``tokensOut``, ``cost``,
``outcome``) and the crossing ledger (``privacy/crossing.py``: ``event``,
``taskId``, ``ok``) are read from the offset they had before the run to the
offset they have after it. No timestamp is trusted for attribution.

The mode is the report's name; the model field sent to the harness is Outfall's
(``gateway/resolve.py``): ``worker`` -> ``local``, ``frontier`` -> ``guide``,
``escalated`` -> ``router``. Each task runs once per mode, in the task dir, as::

    <pi-cmd> --provider outfall --model <model> --print <prompt> \
        --tools read,bash,edit,write

then the manifest's ``check`` shell command decides solved (exit 0).

Run from ``python/``::

    uv run python tools/escalation_eval.py --tasks tools/tasks/prod-seed.json \
        --worker-model Qwen3-Coder-30B --frontier-model subq-savant-1.4 \
        --pi-agent-dir ~/.pi --request-log /tmp/t/requests.jsonl \
        --crossings /tmp/t/crossings.jsonl --out /tmp/t/eval.json --md /tmp/t/eval.md

``--tasks`` takes a directory holding ``tasks.json`` or a manifest file
directly. The harness is any command that accepts the pi flags: a stub script
is enough, which is how ``tests/escalation_eval_test.py`` stays hermetic.
"""

from __future__ import annotations

import argparse
import json
import os
import shlex
import statistics
import subprocess
import sys
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]

MODES: tuple[str, ...] = ("worker", "frontier", "escalated")

#: The Outfall model field each mode sends (``gateway/resolve.py``).
MODE_MODEL: dict[str, str] = {"worker": "local", "frontier": "guide", "escalated": "router"}

DEFAULT_TOOLS = "read,bash,edit,write"
DEFAULT_MODES = ",".join(MODES)

#: Lines of check output kept per run. Enough to see the failing assertion,
#: short enough that the JSON report stays readable.
TAIL_LINES = 20

#: Seconds a single harness or check command may take before it is killed.
DEFAULT_TIMEOUT = 1800.0


class UsageError(Exception):
    """The run cannot start: bad manifest, mode, or runtime labels."""


# ---------------------------------------------------------------------------
# Ratios: a rate always travels with the n it is over.


@dataclass(frozen=True)
class Ratio:
    numerator: int
    denominator: int

    @property
    def value(self) -> float | None:
        return None if self.denominator == 0 else self.numerator / self.denominator

    def display(self) -> str:
        value = self.value
        return "n/a" if value is None else f"{value * 100:.1f}%"

    def n(self) -> str:
        return f"{self.numerator}/{self.denominator}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "value": self.value,
            "numerator": self.numerator,
            "denominator": self.denominator,
            "display": self.display(),
            "n": self.n(),
        }


# ---------------------------------------------------------------------------
# Manifest


@dataclass
class TaskSpec:
    name: str
    dir: Path
    prompt: str
    check: str
    setup: str | None = None
    tools: str | None = None
    external: bool = False


def _require_text(entry: dict[str, Any], key: str, where: str) -> str:
    value = entry.get(key)
    if not isinstance(value, str) or not value.strip():
        raise UsageError(f"{where}: `{key}` must be a non-empty string")
    return value


def load_manifest(path: Path) -> tuple[list[TaskSpec], str | None]:
    """Tasks from ``<dir>/tasks.json`` or from a manifest file, plus its note.

    The file is either a bare list of tasks or an object with ``tasks`` and an
    optional ``note``/``seed`` marker (the seed manifest uses that shape so a
    run can say out loud that its task dirs live outside this repository).
    Relative task dirs resolve against the manifest's own directory.
    """
    manifest = path / "tasks.json" if path.is_dir() else path
    if not manifest.is_file():
        raise UsageError(f"no task manifest at {manifest}")
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as err:
        raise UsageError(f"cannot read task manifest {manifest}: {err}") from err

    note: str | None = None
    if isinstance(data, dict):
        raw_note = data.get("note")
        note = raw_note if isinstance(raw_note, str) and raw_note.strip() else None
        entries = data.get("tasks")
    else:
        entries = data
    if not isinstance(entries, list) or not entries:
        raise UsageError(f"{manifest}: the manifest has no tasks")

    tasks: list[TaskSpec] = []
    seen: set[str] = set()
    for index, entry in enumerate(entries):
        where = f"{manifest}: task #{index + 1}"
        if not isinstance(entry, dict):
            raise UsageError(f"{where} is not an object")
        name = _require_text(entry, "name", where)
        if name in seen:
            raise UsageError(f"{where}: duplicate task name `{name}`")
        seen.add(name)
        raw_dir = Path(_require_text(entry, "dir", where)).expanduser()
        task_dir = raw_dir if raw_dir.is_absolute() else (manifest.parent / raw_dir)
        task_dir = task_dir.resolve()
        prompt = _require_text(entry, "prompt", where)
        check = _require_text(entry, "check", where)
        setup = entry.get("setup")
        if setup is not None and (not isinstance(setup, str) or not setup.strip()):
            raise UsageError(f"{where}: `setup` must be a non-empty string when present")
        tools = entry.get("tools")
        if tools is not None and (not isinstance(tools, str) or not tools.strip()):
            raise UsageError(f"{where}: `tools` must be a non-empty string when present")
        tasks.append(
            TaskSpec(
                name=name,
                dir=task_dir,
                prompt=prompt,
                check=check,
                setup=setup,
                tools=tools,
                external=not task_dir.is_relative_to(REPO_ROOT),
            )
        )
    return tasks, note


def parse_modes(raw: str) -> list[str]:
    """The modes to run, in the order given. Empty or unknown is a usage error."""
    parts = [part.strip() for part in raw.split(",")]
    if not raw.strip() or any(not part for part in parts):
        raise UsageError(f"empty mode in --modes {raw!r}: expected a comma list of {', '.join(MODES)}")
    unknown = [part for part in parts if part not in MODES]
    if unknown:
        raise UsageError(f"unknown mode(s) {', '.join(unknown)}: expected {', '.join(MODES)}")
    ordered: list[str] = []
    for part in parts:
        if part not in ordered:
            ordered.append(part)
    return ordered


# ---------------------------------------------------------------------------
# Running one task in one mode


@dataclass
class RunResult:
    task: str
    mode: str
    model: str
    solved: bool = False
    harness_exit: int | None = None
    check_exit: int | None = None
    setup_exit: int | None = None
    duration_s: float = 0.0
    harness_s: float = 0.0
    check_s: float = 0.0
    timed_out: bool = False
    check_tail: str = ""
    error: str | None = None
    tokens_in: int = 0
    tokens_out: int = 0
    cost: float = 0.0
    crossings: int = 0
    crossing_ok: int = 0
    triggered: bool = False

    @property
    def tokens(self) -> int:
        return self.tokens_in + self.tokens_out

    @property
    def crossed(self) -> bool:
        return self.crossings > 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "task": self.task,
            "mode": self.mode,
            "model": self.model,
            "solved": self.solved,
            "harness_exit": self.harness_exit,
            "check_exit": self.check_exit,
            "setup_exit": self.setup_exit,
            "duration_s": round(self.duration_s, 3),
            "harness_s": round(self.harness_s, 3),
            "check_s": round(self.check_s, 3),
            "timed_out": self.timed_out,
            "check_tail": self.check_tail,
            "error": self.error,
            "tokens_in": self.tokens_in,
            "tokens_out": self.tokens_out,
            "tokens": self.tokens,
            "cost": round(self.cost, 8),
            "crossings": self.crossings,
            "crossing_ok": self.crossing_ok,
            "crossed": self.crossed,
            "triggered": self.triggered,
        }


@dataclass
class Options:
    tasks: list[TaskSpec]
    modes: list[str]
    pi_cmd: list[str]
    pi_agent_dir: str | None
    tools: str
    worker_model: str
    frontier_model: str
    request_log: Path | None
    crossings: Path | None
    timeout: float


def _tail(text: str, lines: int = TAIL_LINES) -> str:
    kept = text.rstrip().splitlines()[-lines:]
    return "\n".join(kept)


def _run(
    cmd: list[str] | str,
    cwd: Path,
    env: dict[str, str] | None,
    timeout: float,
    *,
    shell: bool = False,
) -> tuple[int | None, str, float, bool, str | None]:
    """(exit code, combined output, seconds, timed out, error)."""
    start = time.monotonic()
    try:
        proc = subprocess.run(  # noqa: S602 -- the check is a shell command by manifest design
            cmd,
            cwd=cwd,
            env=env,
            shell=shell,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as err:
        elapsed = time.monotonic() - start
        out = err.stdout if isinstance(err.stdout, str) else ""
        err_out = err.stderr if isinstance(err.stderr, str) else ""
        return None, out + err_out, elapsed, True, None
    except OSError as err:
        return None, "", time.monotonic() - start, False, str(err)
    elapsed = time.monotonic() - start
    return proc.returncode, (proc.stdout or "") + (proc.stderr or ""), elapsed, False, None


def _file_size(path: Path | None) -> int:
    if path is None:
        return 0
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _read_since(path: Path | None, offset: int) -> tuple[list[dict[str, Any]], int]:
    """JSONL records appended after ``offset``; a torn last line is left for next time."""
    if path is None:
        return [], offset
    try:
        with path.open("rb") as handle:
            handle.seek(offset)
            data = handle.read()
    except OSError:
        return [], offset
    cut = data.rfind(b"\n")
    if cut < 0:
        return [], offset
    records: list[dict[str, Any]] = []
    for line in data[: cut + 1].decode("utf-8", "replace").splitlines():
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(record, dict):
            records.append(record)
    return records, offset + cut + 1


def _run_one(task: TaskSpec, mode: str, opts: Options) -> RunResult:
    result = RunResult(task=task.name, mode=mode, model=MODE_MODEL[mode])
    if not task.dir.is_dir():
        result.error = f"task dir does not exist: {task.dir}"
        return result

    request_offset = _file_size(opts.request_log)
    crossing_offset = _file_size(opts.crossings)

    if task.setup:
        result.setup_exit, _, _, _, _ = _run(task.setup, task.dir, None, opts.timeout, shell=True)

    env = dict(os.environ)
    if opts.pi_agent_dir:
        env["PI_CODING_AGENT_DIR"] = opts.pi_agent_dir
    cmd = [
        *opts.pi_cmd,
        "--provider",
        "outfall",
        "--model",
        result.model,
        "--print",
        task.prompt,
        "--tools",
        task.tools or opts.tools,
    ]
    harness_exit, _, result.harness_s, harness_timeout, harness_error = _run(
        cmd, task.dir, env, opts.timeout
    )
    result.harness_exit = harness_exit
    result.error = harness_error

    check_exit, check_out, result.check_s, check_timeout, check_error = _run(
        task.check, task.dir, None, opts.timeout, shell=True
    )
    result.check_exit = check_exit
    result.check_tail = _tail(check_out)
    result.solved = check_exit == 0
    result.timed_out = harness_timeout or check_timeout
    result.error = result.error or check_error
    result.duration_s = result.harness_s + result.check_s

    request_rows, _ = _read_since(opts.request_log, request_offset)
    crossing_rows, _ = _read_since(opts.crossings, crossing_offset)

    for row in request_rows:
        if row.get("kind") not in ("worker", "remote"):
            continue
        result.tokens_in += int(row.get("tokensIn") or 0)
        result.tokens_out += int(row.get("tokensOut") or 0)
        result.cost += float(row.get("cost") or 0.0)
    prepared = [row for row in crossing_rows if row.get("event") == "prepared"]
    result.crossings = len(prepared)
    result.crossing_ok = sum(
        1 for row in crossing_rows if row.get("event") == "result" and row.get("ok") is True
    )
    escalated_turn = any(
        row.get("kind") == "request" and row.get("outcome") in ("delegated", "helped")
        for row in request_rows
    )
    remote_call = any(row.get("kind") == "remote" for row in request_rows)
    result.triggered = escalated_turn or remote_call or result.crossed
    return result


# ---------------------------------------------------------------------------
# Aggregation


def _mode_summary(runs: list[RunResult]) -> dict[str, Any]:
    n = len(runs)
    solved = sum(1 for run in runs if run.solved)
    durations = [run.duration_s for run in runs]
    return {
        "n": n,
        "solved": solved,
        "pass_rate": Ratio(solved, n).to_dict(),
        "median_duration_s": round(statistics.median(durations), 3) if durations else None,
        "tokens": sum(run.tokens for run in runs),
        "tokens_in": sum(run.tokens_in for run in runs),
        "tokens_out": sum(run.tokens_out for run in runs),
        "cost": round(sum(run.cost for run in runs), 8),
        "crossings": sum(run.crossings for run in runs),
    }


def _needed_help(
    tasks: list[TaskSpec], results: dict[str, dict[str, RunResult]]
) -> list[str]:
    needed: list[str] = []
    for task in tasks:
        runs = results.get(task.name, {})
        worker = runs.get("worker")
        frontier = runs.get("frontier")
        if worker is not None and frontier is not None and not worker.solved and frontier.solved:
            needed.append(task.name)
    return needed


def _escalation(
    needed: list[str], escalated: list[RunResult]
) -> dict[str, Any]:
    needed_set = set(needed)
    crossed = [run for run in escalated if run.crossed]
    helped = [run for run in crossed if run.task in needed_set]
    triggered = [run for run in escalated if run.triggered]
    solved_after_crossing = [run for run in crossed if run.solved]
    return {
        "crossed_runs": len(crossed),
        "precision": Ratio(len(helped), len(crossed)).to_dict(),
        "recall": Ratio(len(helped), len(needed_set)).to_dict(),
        "conversion": {
            "trigger_to_crossing": Ratio(len(crossed), len(triggered)).to_dict(),
            "crossing_to_solved": Ratio(len(solved_after_crossing), len(crossed)).to_dict(),
        },
    }


# ---------------------------------------------------------------------------
# Report


def _runtime_line(runtime: dict[str, Any]) -> str:
    return "Runtime: " + " ".join(
        [
            f"date={runtime['date']}",
            f"worker={runtime['worker_model']}",
            f"frontier={runtime['frontier_model']}",
            f"harness={runtime['harness']}",
            f"modes={','.join(runtime['modes'])}",
        ]
    )


def _markdown(report: dict[str, Any]) -> str:
    runtime = report["runtime"]
    lines = [_runtime_line(runtime), "", "# Escalation evaluation", ""]
    if report.get("seed_note"):
        lines += [f"> {report['seed_note']}", ""]
    external = [task["dir"] for task in report["tasks"] if task["external"]]
    if external:
        lines += [
            f"Task dirs outside the repository ({len(external)}): "
            + ", ".join(f"`{path}`" for path in external),
            "",
        ]

    lines += [
        "## Per mode",
        "",
        "| Mode | Model field | Solved / n | Pass rate | Median duration (s) | Tokens | Cost |",
        "|---|---|---|---|---|---|---|",
    ]
    for mode, summary in report["modes"].items():
        rate = summary["pass_rate"]
        tokens = f"{summary['tokens']} (in {summary['tokens_in']}, out {summary['tokens_out']})"
        median = "n/a" if summary["median_duration_s"] is None else f"{summary['median_duration_s']:.3f}"
        lines.append(
            f"| `{mode}` | `{MODE_MODEL[mode]}` | {summary['solved']} / {summary['n']} | "
            f"{rate['display']} ({rate['n']}) | {median} | {tokens} | ${summary['cost']:.6f} |"
        )

    needed = report["needed_help"]
    lines += [
        "",
        "## Needed help (worker fails, frontier succeeds)",
        "",
        f"n = {needed['n']}",
        "",
    ]
    lines += [f"- `{name}`" for name in needed["tasks"]] or ["- none"]

    escalation = report["escalation"]
    lines += [
        "",
        "## Escalation (escalated mode)",
        "",
        "| Metric | Value | n |",
        "|---|---|---|",
    ]
    for label, ratio in (
        ("Precision", escalation["precision"]),
        ("Recall", escalation["recall"]),
        ("Trigger -> crossing", escalation["conversion"]["trigger_to_crossing"]),
        ("Crossing -> solved", escalation["conversion"]["crossing_to_solved"]),
    ):
        lines.append(f"| {label} | {ratio['display']} | {ratio['n']} |")
    lines += [
        "",
        "A prepared crossing record is written before the provider call, so "
        "precision and recall count committed crossings; the per-task table has "
        "the successful ones.",
        "",
        "## Per task",
        "",
        "| Task | Mode | Solved | Harness exit | Check exit | Duration (s) | Tokens | Cost | Crossed |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for task in report["tasks"]:
        for mode, run in task["runs"].items():
            crossed = "yes" if run["crossed"] else "no"
            lines.append(
                f"| `{task['name']}` | `{mode}` | {'yes' if run['solved'] else 'no'} | "
                f"{run['harness_exit']} | {run['check_exit']} | {run['duration_s']:.3f} | "
                f"{run['tokens']} | ${run['cost']:.6f} | {crossed} |"
            )
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# CLI


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run a task suite as worker, frontier and escalated, and report the escalation metrics."
    )
    parser.add_argument(
        "--tasks",
        required=True,
        type=Path,
        help="a directory holding tasks.json, or a manifest file (e.g. tools/tasks/prod-seed.json)",
    )
    parser.add_argument("--pi-cmd", default="pi", help="harness command (default: pi)")
    parser.add_argument("--pi-agent-dir", help="PI_CODING_AGENT_DIR for the harness")
    parser.add_argument(
        "--tools",
        default=DEFAULT_TOOLS,
        help=f"tools passed to the harness (default: {DEFAULT_TOOLS})",
    )
    parser.add_argument("--modes", default=DEFAULT_MODES, help=f"comma list of {', '.join(MODES)}")
    parser.add_argument("--worker-model", help="runtime label: the local worker model")
    parser.add_argument("--frontier-model", help="runtime label: the frontier model")
    parser.add_argument("--request-log", type=Path, help="Outfall request log (JSONL) for tokens and cost")
    parser.add_argument("--crossings", type=Path, help="Outfall crossing ledger (JSONL) for crossings")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, help="seconds per harness or check command")
    parser.add_argument("--out", type=Path, help="write the JSON report here")
    parser.add_argument("--md", type=Path, help="write the Markdown report here")
    return parser


def _options(args: argparse.Namespace) -> Options:
    missing = [
        flag
        for flag, value in (("--worker-model", args.worker_model), ("--frontier-model", args.frontier_model))
        if not str(value or "").strip()
    ]
    if missing:
        raise UsageError(
            "missing runtime labels: "
            + ", ".join(missing)
            + " (a report without its runtime is not a measurement)"
        )
    modes = parse_modes(args.modes)
    tasks, note = load_manifest(Path(args.tasks))
    if note:
        print(f"note: {note}", file=sys.stderr)
    external = [task.dir for task in tasks if task.external]
    if external:
        print(
            f"note: {len(external)} task dir(s) are outside this repository: "
            + ", ".join(str(path) for path in external),
            file=sys.stderr,
        )
    return Options(
        tasks=tasks,
        modes=modes,
        pi_cmd=shlex.split(args.pi_cmd),
        pi_agent_dir=args.pi_agent_dir,
        tools=args.tools,
        worker_model=args.worker_model,
        frontier_model=args.frontier_model,
        request_log=args.request_log,
        crossings=args.crossings,
        timeout=args.timeout,
    )


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        opts = _options(args)
    except UsageError as err:
        print(str(err), file=sys.stderr)
        return 2
    if not opts.pi_cmd:
        print("empty harness command: --pi-cmd needs a program", file=sys.stderr)
        return 2

    runtime = {
        "date": date.today().isoformat(),
        "worker_model": opts.worker_model,
        "frontier_model": opts.frontier_model,
        "harness": args.pi_cmd,
        "modes": opts.modes,
    }
    runtime_line = _runtime_line(runtime)
    print(runtime_line)
    print(f"Running {len(opts.tasks)} task(s) x {len(opts.modes)} mode(s)\n")

    results: dict[str, dict[str, RunResult]] = {}
    for task in opts.tasks:
        results[task.name] = {}
        for mode in opts.modes:
            print(f"[{mode}] {task.name}", flush=True)
            run = _run_one(task, mode, opts)
            results[task.name][mode] = run
            if run.error:
                print(f"  error: {run.error}", flush=True)
            print(
                f"  solved={run.solved} harness_exit={run.harness_exit} "
                f"check_exit={run.check_exit} {run.duration_s:.2f}s",
                flush=True,
            )

    needed = _needed_help(opts.tasks, results)
    escalated = [results[task.name]["escalated"] for task in opts.tasks if "escalated" in results[task.name]]
    report: dict[str, Any] = {
        "runtime": runtime,
        "tasks": [
            {
                "name": task.name,
                "dir": str(task.dir),
                "external": task.external,
                "runs": {mode: run.to_dict() for mode, run in results[task.name].items()},
            }
            for task in opts.tasks
        ],
        "modes": {
            mode: _mode_summary([results[task.name][mode] for task in opts.tasks if mode in results[task.name]])
            for mode in opts.modes
        },
        "needed_help": {"tasks": needed, "n": len(needed)},
        "escalation": _escalation(needed, escalated),
    }

    markdown = _markdown(report)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    if args.md:
        args.md.parent.mkdir(parents=True, exist_ok=True)
        args.md.write_text(markdown, encoding="utf-8")

    print()
    print(runtime_line)
    for mode, summary in report["modes"].items():
        rate = summary["pass_rate"]
        print(f"  {mode:<10} {summary['solved']}/{summary['n']} solved ({rate['display']})")
    escalation = report["escalation"]
    print(
        f"  needed help {len(needed)}/{len(opts.tasks)}; "
        f"precision {escalation['precision']['display']} ({escalation['precision']['n']}); "
        f"recall {escalation['recall']['display']} ({escalation['recall']['n']})"
    )
    if args.out:
        print(f"\n  report -> {args.out}")
    if args.md:
        print(f"  markdown -> {args.md}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
