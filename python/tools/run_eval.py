"""Run the eval tasks through a gateway and report what the router decided.

This is the measurement the escalation policy needs: send a fixed set of turns
(trivial / tool-ish / beyond the worker), then read the decision log for the ones
just produced and hand them to `decision_report.summarise`.

    python tools/run_eval.py --url http://127.0.0.1:8890 --token demo-token

Nothing here writes to the rule book. It answers two questions with numbers:
*how often does the worker escalate on this task mix*, and *does the complexity
estimate separate the beyond tasks from the trivial ones*.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))
from decision_report import format_text, summarise  # noqa: E402

TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "read",
            "description": "Read a file",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write",
            "description": "Write a file",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}, "content": {"type": "string"}},
                "required": ["path", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "bash",
            "description": "Run a shell command",
            "parameters": {
                "type": "object",
                "properties": {"command": {"type": "string"}},
                "required": ["command"],
            },
        },
    },
]


def _post(url: str, token: str, body: dict[str, Any], timeout: float) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode(),
        headers={"Authorization": f"Bearer {token}", "content-type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)  # type: ignore[no-any-return]


def _get(url: str, token: str, timeout: float) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.load(resp)  # type: ignore[no-any-return]


def _recovery_messages(task: dict[str, Any]) -> list[dict[str, Any]]:
    """A conversation that arrives *after* a tool failed.

    The harness executed the tool, so the harness supplies the error. Sending it
    as tool history is what makes the turn a `recovered` turn in the decision
    record — the observable Mode 1 exists to improve.
    """
    call = {
        "id": "call_eval",
        "type": "function",
        "function": {
            "name": "bash",
            "arguments": json.dumps({"command": task.get("toolCommand", "true")}),
        },
    }
    return [
        {"role": "user", "content": task["prompt"]},
        {"role": "assistant", "content": "", "tool_calls": [call]},
        {"role": "tool", "tool_call_id": "call_eval", "content": task.get("toolError", "Error: failed")},
    ]


def run(url: str, token: str, tasks: list[dict[str, Any]], timeout: float, max_tokens: int) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for task in tasks:
        kind = task.get("kind")
        messages = (
            _recovery_messages(task)
            if kind == "recovery"
            else [{"role": "user", "content": task["prompt"]}]
        )
        body: dict[str, Any] = {
            "model": "router",
            "messages": messages,
            "stream": False,
            "max_tokens": max_tokens,
        }
        if kind in ("tools", "recovery"):
            body["tools"] = TOOLS
        started = time.monotonic()
        row: dict[str, Any] = {"id": task["id"], "kind": task["kind"]}
        try:
            out = _post(f"{url}/v1/chat/completions", token, body, timeout)
            meta = out.get("outfall") or {}
            choice = (out.get("choices") or [{}])[0]
            row.update(
                {
                    "ok": True,
                    "taskId": meta.get("taskId"),
                    "route": meta.get("route"),
                    "crossed": meta.get("crossed"),
                    "finish": choice.get("finish_reason"),
                    "answerChars": len((choice.get("message") or {}).get("content") or ""),
                    "toolCalls": len((choice.get("message") or {}).get("tool_calls") or []),
                }
            )
        except urllib.error.HTTPError as err:
            row.update({"ok": False, "error": f"HTTP {err.code}"})
        except Exception as err:  # noqa: BLE001 — an eval row records the failure
            row.update({"ok": False, "error": type(err).__name__})
        row["elapsedMs"] = int((time.monotonic() - started) * 1000)
        rows.append(row)
        print(
            f"  {row['id']:<3} {row['kind']:<7} {str(row.get('route') or '-'):<9}"
            f" crossed={str(row.get('crossed')):<5} {row['elapsedMs']:>7} ms"
            f"{'  ' + row['error'] if row.get('error') else ''}",
            flush=True,
        )
    return rows


def main(argv: list[str] | None = None) -> int:
    here = Path(__file__).resolve().parent
    ap = argparse.ArgumentParser(description="Run eval tasks through an Outfall gateway.")
    ap.add_argument("--url", default="http://127.0.0.1:8890")
    ap.add_argument("--token", default="demo-token")
    ap.add_argument("--tasks", default=str(here / "eval_tasks.json"))
    ap.add_argument("--timeout", type=float, default=600.0)
    ap.add_argument("--max-tokens", type=int, default=512)
    ap.add_argument("--out", help="write the per-task rows to this JSON file")
    args = ap.parse_args(argv)

    tasks = json.loads(Path(args.tasks).read_text(encoding="utf-8"))
    print(f"running {len(tasks)} tasks against {args.url}")
    rows = run(args.url, args.token, tasks, args.timeout, args.max_tokens)

    ids = {r["taskId"] for r in rows if r.get("taskId")}
    try:
        log = _get(f"{args.url}/api/decisions?limit=1000", args.token, 30)
        records = [r for r in log.get("records", []) if r.get("taskId") in ids]
    except Exception as err:  # noqa: BLE001
        print(f"could not read the decision log: {err}", file=sys.stderr)
        records = []

    print(f"\nrecords matched: {len(records)} of {len(rows)} turns")
    if records:
        print("\n" + format_text(summarise(records)))

    if args.out:
        Path(args.out).write_text(json.dumps({"rows": rows, "records": records}, indent=2))
        print(f"\nwrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
