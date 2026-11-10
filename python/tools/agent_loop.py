#!/usr/bin/env python3
"""A minimal harness-owned loop for the "remote plans, worker applies" demo.

Phase 1 is a **prose** turn: no tools, so the local worker may emit `DELEGATE`
and a remote specialist writes the plan. Phase 2 is an **agentic** turn: tools
are offered, Outfall relays them to the local worker, and this process — the
harness — executes the calls and sends the results back. Outfall executes
nothing; the remote never sees a tool.

    python tools/agent_loop.py --task task.txt --workspace /tmp/agent-demo

The same contract works with any harness (pi, OpenAI Agents SDK, LangGraph,
smolagents, an MCP client): it is plain OpenAI `tools` / `tool_calls` against
`/v1/chat/completions`.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx

TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Write a text file inside the workspace.",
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
            "name": "read_file",
            "description": "Read a text file inside the workspace.",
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
            "name": "run_command",
            "description": "Run a command in the workspace (tests, compile checks, ls).",
            "parameters": {
                "type": "object",
                "properties": {"command": {"type": "string"}},
                "required": ["command"],
            },
        },
    },
]

ALLOWED_PREFIXES = ("python ", "python3 ", "pytest", "ls", "cat ")


def call(
    client: httpx.Client,
    base: str,
    key: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
) -> tuple[str, list[dict[str, Any]], dict[str, Any] | None]:
    """One streamed completion; returns text, accumulated tool calls, outfall."""
    payload: dict[str, Any] = {"model": "router", "stream": True, "messages": messages}
    if tools:
        payload["tools"] = tools
    text: list[str] = []
    slots: dict[int, dict[str, Any]] = {}
    outfall = None
    with client.stream(
        "POST",
        f"{base}/v1/chat/completions",
        headers={"authorization": f"Bearer {key}"},
        json=payload,
        timeout=httpx.Timeout(connect=10, read=600, write=60, pool=10),
    ) as res:
        res.raise_for_status()
        for line in res.iter_lines():
            if not line.startswith("data: "):
                continue
            body = line[6:]
            if body == "[DONE]":
                break
            try:
                event = json.loads(body)
            except json.JSONDecodeError:
                continue
            outfall = event.get("outfall") or outfall
            for choice in event.get("choices") or []:
                delta = choice.get("delta") or {}
                if delta.get("content"):
                    text.append(delta["content"])
                for part in delta.get("tool_calls") or []:
                    idx = int(part.get("index", 0))
                    slot = slots.setdefault(idx, {"id": "", "name": "", "arguments": ""})
                    if part.get("id"):
                        slot["id"] = part["id"]
                    fn = part.get("function") or {}
                    if fn.get("name"):
                        slot["name"] += fn["name"]
                    if fn.get("arguments"):
                        slot["arguments"] += fn["arguments"]
    return "".join(text), [slots[i] for i in sorted(slots)], outfall


FENCE = re.compile(r"```[\w.+-]*[ \t]*\n(.*?)```", re.S)
PATH_TOKEN = re.compile(
    r"\*\*`?([\w./-]+\.(?:py|md|txt|json|js|ts|yml|yaml))`?\*\*|"
    r"`([\w./-]+\.(?:py|md|txt|json|js|ts|yml|yaml))`|"
    r"(?:^|\n)\s*([\w./-]+\.(?:py|md|txt|json|js|ts|yml|yaml))\s*:?\s*$",
    re.M,
)
SEGMENT = re.compile(r"^---\s*(\S+)\s*---\s*$", re.M)


def extract_files(plan: str) -> list[tuple[str, str]] | None:
    """Pull the file bodies out of the plan.

    The remote specialist prompt asks for analysis first, so a model usually
    answers with labelled fenced blocks rather than the JSON it was asked for.
    A verbose plan is a context problem for a 4 KB worker, not a correctness
    one: the harness hands it exactly the files it must write.
    """
    out: list[tuple[str, str]] = []

    # ``--- path ---`` sections.
    marks = list(SEGMENT.finditer(plan))
    for i, mark in enumerate(marks):
        end = marks[i + 1].start() if i + 1 < len(marks) else len(plan)
        out.append((mark.group(1), plan[mark.end():end].strip() + "\n"))

    # ```lang ... ``` blocks, paired with the nearest path token before them.
    if not out:
        for match in FENCE.finditer(plan):
            before = plan[max(0, match.start() - 400):match.start()]
            token = None
            for candidate in PATH_TOKEN.finditer(before):
                token = candidate.group(1) or candidate.group(2) or candidate.group(3)
            if token:
                out.append((token, match.group(1)))

    # {"files": [...]} or {path: content}, if a model did return JSON.
    if not out:
        start = plan.find("{")
        if start >= 0:
            try:
                obj, _ = json.JSONDecoder().raw_decode(plan[start:])
            except json.JSONDecodeError:
                obj = None
            if isinstance(obj, dict):
                files = obj.get("files")
                if isinstance(files, list):
                    for item in files:
                        if (
                            isinstance(item, dict)
                            and isinstance(item.get("path"), str)
                            and isinstance(item.get("content"), str)
                        ):
                            out.append((item["path"], item["content"]))
                else:
                    for path, content in obj.items():
                        if isinstance(path, str) and isinstance(content, str) and path.endswith((".py", ".txt", ".md")):
                            out.append((path, content))
    if not out:
        return None
    seen: dict[str, str] = {}
    for path, content in out:
        seen[path] = content
    return list(seen.items())


def safe_path(workspace: Path, raw: str) -> Path:
    raw = str(raw).strip()
    for prefix in ("workspace/", "./", "/"):
        if raw.startswith(prefix):
            raw = raw[len(prefix):]
    target = (workspace / raw).resolve()
    if not target.is_relative_to(workspace.resolve()):
        raise ValueError(f"path escapes the workspace: {raw}")
    return target


def execute(workspace: Path, name: str, args: dict[str, Any]) -> str:
    if name == "write_file":
        target = safe_path(workspace, str(args.get("path", "")))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(str(args.get("content", "")))
        return f"wrote {target.relative_to(workspace.resolve())} ({target.stat().st_size} bytes)"
    if name == "read_file":
        target = safe_path(workspace, str(args.get("path", "")))
        return target.read_text()[:20_000]
    if name == "run_command":
        command = str(args.get("command", "")).strip()
        cwd = workspace
        cd = re.match(r"cd\s+([\w./-]+)\s*&&\s*(.+)", command)
        if cd:
            target = safe_path(workspace, cd.group(1))
            if target.is_dir():
                cwd, command = target, cd.group(2)
        if not command.startswith(ALLOWED_PREFIXES):
            return f"refused: only {', '.join(ALLOWED_PREFIXES)} are allowed"
        if command.startswith(("python ", "python3 ")):
            # The harness's interpreter is the one with pytest installed.
            command = sys.executable + command[command.find(" "):]
        proc = subprocess.run(
            command, shell=True, cwd=cwd, timeout=120, capture_output=True, text=True
        )
        out = (proc.stdout or "") + (proc.stderr or "")
        return f"exit={proc.returncode}\n{out[-4000:]}"
    return f"unknown tool: {name}"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default="http://127.0.0.1:8787")
    parser.add_argument("--api-key", default="demo-token")
    parser.add_argument("--task", required=True, help="file with the demo task")
    parser.add_argument("--workspace", default="/tmp/outfall-agent-demo")
    parser.add_argument("--max-turns", type=int, default=6)
    args = parser.parse_args()

    task = Path(args.task).read_text()
    workspace = Path(args.workspace)
    workspace.mkdir(parents=True, exist_ok=True)
    client = httpx.Client()

    print("== phase 1: prose turn — the worker may delegate ==")
    text, calls, outfall = call(client, args.base_url, args.api_key, [{"role": "user", "content": task}])
    route = (outfall or {}).get("route")
    print(f"route={route} provider={(outfall or {}).get('provider')} crossed={(outfall or {}).get('crossed')}")
    if calls:
        print("unexpected tool calls on a prose turn", file=sys.stderr)
    plan = text.strip()
    if not plan:
        print("the worker returned no plan", file=sys.stderr)
        return 2
    print(f"plan: {len(plan)} chars")
    if route != "remote":
        print("warning: the worker answered itself; the plan is local", file=sys.stderr)

    files = extract_files(plan)
    if files:
        plan = "\n\n".join(f"--- {path} ---\n{content}" for path, content in files)
        print(f"plan normalised to {len(files)} file(s), {len(plan)} chars")

    print("\n== phase 2: agentic turn — the harness owns the loop ==")
    messages: list[dict[str, Any]] = [
        {
            "role": "system",
            "content": (
                "You are implementing an approved plan. The workspace root is your working "
                "directory. For each file, call write_file exactly once with the path and the "
                "content as given: do not add, remove or reword anything, and do not prefix the "
                "path. After the files exist, run the tests with run_command. Do not describe; act."
            ),
        },
        {
            "role": "user",
            "content": (
                "Approved files. Call write_file for each one with this exact content, then run "
                "the tests.\n\n" + plan
            ),
        },
    ]
    for turn in range(1, args.max_turns + 1):
        text, calls, outfall = call(client, args.base_url, args.api_key, messages, TOOLS)
        print(f"\nturn {turn}: route={(outfall or {}).get('route')} tool_calls={len(calls)}")
        if not calls:
            print("worker replied without a tool call:", text[:300])
            break
        messages.append(
            {
                "role": "assistant",
                "content": text or None,
                "tool_calls": [
                    {"id": c["id"] or f"call_{turn}_{i}", "type": "function",
                     "function": {"name": c["name"], "arguments": c["arguments"]}}
                    for i, c in enumerate(calls)
                ],
            }
        )
        for i, c in enumerate(calls):
            call_id = c["id"] or f"call_{turn}_{i}"
            try:
                argv = json.loads(c["arguments"] or "{}")
            except json.JSONDecodeError:
                argv = {}
            print(f"  -> {c['name']}({json.dumps(argv)[:160]})")
            result = execute(workspace, c["name"], argv)
            print(f"  <- {result.splitlines()[0][:160] if result else '(empty)'}")
            messages.append({"role": "tool", "tool_call_id": call_id, "content": result})
    else:
        print("hit max turns")

    print("\n== workspace ==")
    for path in sorted(workspace.rglob("*")):
        if path.is_file():
            print(f"  {path.relative_to(workspace)}  {path.stat().st_size} bytes")

    print("\n== verification (harness runs the tests) ==")
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q"], cwd=workspace, capture_output=True, text=True, timeout=120
    )
    report = (proc.stdout or "") + (proc.stderr or "")
    ok = proc.returncode == 0
    if proc.returncode == 5:
        # The plan may use a module-level assert rather than def test_*().
        print("pytest found no test functions; executing the test modules directly")
        ok = True
        for script in sorted(workspace.rglob("*.py")):
            if "assert" not in script.read_text(errors="replace"):
                continue
            run = subprocess.run([sys.executable, script.name], cwd=script.parent, capture_output=True, text=True)
            report += f"\n{script.name}: exit {run.returncode}\n{(run.stdout or '') + (run.stderr or '')}"
            ok = ok and run.returncode == 0
    print(report[-1500:])
    print("VERIFICATION:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
