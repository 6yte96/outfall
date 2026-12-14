"""The escalation eval runner: needed-help, precision/recall, n/a, exit 2.

Hermetic by construction: the harness is a tiny shell stub in ``tmp_path`` that
records the mode it was called with and appends request-log and crossing-ledger
rows, so no network, no pi, and no GPU are involved. The two fake tasks decide
solved with their own ``check``: one always passes, one passes only when the
frontier ran.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import escalation_eval  # noqa: E402

STUB = """#!/bin/sh
model=""
while [ $# -gt 0 ]; do
  case "$1" in
    --model) model="$2"; shift 2 ;;
    *) shift ;;
  esac
done
case "$model" in
  local) mode=worker ;;
  guide) mode=frontier ;;
  router) mode=escalated ;;
  *) mode="$model" ;;
esac
echo "$mode" > mode.txt
kind=worker
outcome=worker
if [ "$mode" != worker ]; then kind=remote; outcome=delegated; fi
printf '{"ts":"2026-12-14T00:00:00Z","kind":"%s","provider":"outfall",' \
  "$kind" >> "__REQUEST_LOG__"
printf '"model":"%s","tokensIn":10,"tokensOut":5,"cost":0.5,"ok":true,"outcome":"%s"}\\n' \
  "$model" "$outcome" >> "__REQUEST_LOG__"
if [ "$mode" = escalated ]; then
  printf '{"event":"prepared","taskId":"%s","kind":"delegation","attempt":1,"provider":"p","model":"m"}\\n' \
    "$(basename "$PWD")" >> "__CROSSINGS__"
  printf '{"event":"result","taskId":"%s","kind":"delegation","attempt":1,"provider":"p","model":"m","ok":true}\\n' \
    "$(basename "$PWD")" >> "__CROSSINGS__"
fi
case "$mode" in
  worker) exit 1 ;;
  *) exit 0 ;;
esac
"""


def _stub(root: Path, request_log: Path, crossings: Path) -> Path:
    script = root / "pi-stub.sh"
    script.write_text(
        STUB.replace("__REQUEST_LOG__", str(request_log)).replace("__CROSSINGS__", str(crossings)),
        encoding="utf-8",
    )
    script.chmod(0o755)
    return script


def _manifest(tasks_root: Path, checks: dict[str, str]) -> Path:
    entries = []
    for name, check in checks.items():
        task_dir = tasks_root / name
        task_dir.mkdir(parents=True, exist_ok=True)
        entries.append({"name": name, "dir": str(task_dir), "prompt": f"do {name}", "check": check})
    manifest = tasks_root / "tasks.json"
    manifest.write_text(json.dumps(entries), encoding="utf-8")
    return manifest


def _args(
    root: Path,
    manifest: Path,
    stub: Path,
    *,
    modes: str = "worker,frontier,escalated",
    request_log: Path | None = None,
    crossings: Path | None = None,
    out: Path | None = None,
    md: Path | None = None,
) -> list[str]:
    args = [
        "--tasks",
        str(manifest),
        "--pi-cmd",
        str(stub),
        "--pi-agent-dir",
        str(root / "pi-agent"),
        "--worker-model",
        "worker-x",
        "--frontier-model",
        "frontier-x",
        "--modes",
        modes,
    ]
    if request_log is not None:
        args += ["--request-log", str(request_log)]
    if crossings is not None:
        args += ["--crossings", str(crossings)]
    if out is not None:
        args += ["--out", str(out)]
    if md is not None:
        args += ["--md", str(md)]
    return args


def test_report_counts_needed_help_precision_and_recall(tmp_path: Path) -> None:
    request_log = tmp_path / "requests.jsonl"
    crossings = tmp_path / "crossings.jsonl"
    stub = _stub(tmp_path, request_log, crossings)
    tasks_root = tmp_path / "tasks"
    # easy always solves; hard solves only when the frontier ran.
    manifest = _manifest(tasks_root, {"easy": "true", "hard": 'test "$(cat mode.txt)" = frontier'})
    out = tmp_path / "report.json"
    md = tmp_path / "report.md"

    code = escalation_eval.main(
        _args(
            tmp_path,
            manifest,
            stub,
            request_log=request_log,
            crossings=crossings,
            out=out,
            md=md,
        )
    )

    assert code == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["runtime"]["modes"] == ["worker", "frontier", "escalated"]
    assert report["modes"]["worker"]["n"] == 2
    assert report["modes"]["worker"]["solved"] == 1
    assert report["modes"]["frontier"]["solved"] == 2
    assert report["modes"]["escalated"]["solved"] == 1
    # The stub logs one call row per run: 2 runs x (10 in + 5 out).
    assert report["modes"]["worker"]["tokens"] == 30
    assert report["modes"]["worker"]["cost"] == 1.0

    assert report["needed_help"]["tasks"] == ["hard"]
    assert report["needed_help"]["n"] == 1
    # Both escalated runs crossed, only `hard` needed help.
    precision = report["escalation"]["precision"]
    assert (precision["numerator"], precision["denominator"]) == (1, 2)
    assert precision["value"] == 0.5
    recall = report["escalation"]["recall"]
    assert (recall["numerator"], recall["denominator"]) == (1, 1)
    assert recall["value"] == 1.0
    conversion = report["escalation"]["conversion"]
    assert conversion["trigger_to_crossing"]["value"] == 1.0
    # Both crossed, only `easy` solved after crossing.
    assert conversion["crossing_to_solved"]["value"] == 0.5

    markdown = md.read_text(encoding="utf-8")
    assert markdown.splitlines()[0].startswith("Runtime: ")
    assert "50.0% (1/2)" in markdown


def test_a_zero_denominator_is_na_never_zero_percent(tmp_path: Path) -> None:
    request_log = tmp_path / "requests.jsonl"
    crossings = tmp_path / "crossings.jsonl"
    stub = _stub(tmp_path, request_log, crossings)
    tasks_root = tmp_path / "tasks"
    manifest = _manifest(tasks_root, {"easy": "true", "also-easy": "true"})
    out = tmp_path / "report.json"
    md = tmp_path / "report.md"

    # No escalated mode: nothing crossed, and nothing needed help.
    code = escalation_eval.main(
        _args(
            tmp_path,
            manifest,
            stub,
            modes="worker,frontier",
            request_log=request_log,
            crossings=crossings,
            out=out,
            md=md,
        )
    )

    assert code == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["needed_help"]["n"] == 0
    for ratio in (
        report["escalation"]["precision"],
        report["escalation"]["recall"],
        report["escalation"]["conversion"]["trigger_to_crossing"],
        report["escalation"]["conversion"]["crossing_to_solved"],
    ):
        assert ratio["denominator"] == 0
        assert ratio["value"] is None
        assert ratio["display"] == "n/a"
    assert "n/a" in md.read_text(encoding="utf-8")


def test_a_missing_manifest_exits_2(tmp_path: Path) -> None:
    code = escalation_eval.main(
        [
            "--tasks",
            str(tmp_path / "nowhere"),
            "--worker-model",
            "worker-x",
            "--frontier-model",
            "frontier-x",
        ]
    )
    assert code == 2


def test_a_task_without_a_check_exits_2(tmp_path: Path) -> None:
    tasks_root = tmp_path / "tasks"
    task_dir = tasks_root / "broken"
    task_dir.mkdir(parents=True)
    manifest = tasks_root / "tasks.json"
    manifest.write_text(
        json.dumps([{"name": "broken", "dir": str(task_dir), "prompt": "do it"}]),
        encoding="utf-8",
    )
    code = escalation_eval.main(
        [
            "--tasks",
            str(manifest),
            "--worker-model",
            "worker-x",
            "--frontier-model",
            "frontier-x",
        ]
    )
    assert code == 2


def test_an_empty_mode_exits_2(tmp_path: Path) -> None:
    manifest = _manifest(tmp_path / "tasks", {"easy": "true"})
    code = escalation_eval.main(
        [
            "--tasks",
            str(manifest),
            "--worker-model",
            "worker-x",
            "--frontier-model",
            "frontier-x",
            "--modes",
            "worker,,frontier",
        ]
    )
    assert code == 2
