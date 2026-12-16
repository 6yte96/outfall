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
import importlib.util
import inspect
import json
import re
import subprocess
import sys
import traceback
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


_PATH_TOKEN = re.compile(
    r"(?<![\w./-])((?:[\w.-]+/)*[\w.-]+\.(?:py|md|txt|json|js|ts|yml|yaml))(?![\w./-])"
)
_FENCE = re.compile(r"```([^\n`]*)\n(.*?)```", re.S)
SEGMENT = re.compile(r"^---\s*(\S+)\s*---\s*$", re.M)
_LANGS: dict[str, set[str]] = {
    ".py": {"python", "py", "python3"},
    ".md": {"markdown", "md"},
    ".txt": {"text", "txt", "plaintext"},
    ".json": {"json", "jsonc"},
    ".js": {"javascript", "js"},
    ".ts": {"typescript", "ts"},
    ".yml": {"yaml", "yml"},
    ".yaml": {"yaml", "yml"},
}
_SHELL_LANGS = {"bash", "sh", "shell", "zsh", "console", "powershell", "cmd", "bat"}


def _dedupe_files(files: list[tuple[str, str]]) -> list[tuple[str, str]]:
    seen: dict[str, str] = {}
    order: list[str] = []
    for path, content in files:
        name = str(path).strip()
        if not name:
            continue
        if name not in seen:
            order.append(name)
        seen[name] = str(content)
    return [(name, seen[name]) for name in order]


def _label_paths(text: str) -> list[str]:
    """File paths on lines that read like a label/heading, in order."""
    out: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or len(stripped) > 160:
            continue
        tokens = [m.group(1) for m in _PATH_TOKEN.finditer(stripped)]
        if not tokens:
            continue
        heading = bool(re.match(r"^#{1,6}\s", stripped))
        bullet = bool(re.match(r"^(?:[-*+]|\d+[.)])\s", stripped))
        rest = _PATH_TOKEN.sub(" ", stripped)
        rest = re.sub(r"[`*_#>\-–—•\d.)(\[\]{}:;,'\"/\\|]+", " ", rest).strip()
        if heading or bullet or len(rest) <= 24 or len(rest.split()) <= 3:
            out.extend(tokens)
    return out


def _unique_in_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _language_matches(path: str, lang: str) -> bool:
    lang = (lang.strip().lower().split() or [""])[0]
    if not lang:
        return True
    if lang in _SHELL_LANGS:
        return False
    allowed = _LANGS.get(Path(path).suffix.lower())
    if allowed is None:
        return True
    return lang in allowed or any(lang.startswith(a) for a in allowed if a != "py")


def _json_files(plan: str) -> list[tuple[str, str]] | None:
    decoder = json.JSONDecoder()
    pos = 0
    while True:
        start = plan.find("{", pos)
        if start < 0:
            return None
        pos = start + 1
        try:
            obj, _ = decoder.raw_decode(plan[start:])
        except json.JSONDecodeError:
            continue
        if not isinstance(obj, dict):
            continue
        files = obj.get("files")
        if isinstance(files, list):
            out = [
                (item["path"], item["content"])
                for item in files
                if isinstance(item, dict)
                and isinstance(item.get("path"), str)
                and isinstance(item.get("content"), str)
            ]
            if out:
                return _dedupe_files(out)
        elif obj and all(
            isinstance(path, str)
            and isinstance(content, str)
            and path.endswith((".py", ".md", ".txt", ".json", ".js", ".ts", ".yml", ".yaml"))
            for path, content in obj.items()
        ):
            return _dedupe_files(list(obj.items()))


def extract_files(plan: str) -> list[tuple[str, str]] | None:
    """Pull the file bodies out of the plan.

    The remote specialist prompt asks for JSON, but models often answer with
    labelled fenced blocks (and prose before them). Both shapes are supported;
    only labelled file-body fences are kept, not command or output blocks.
    """
    # ``--- path ---`` sections.
    marks = list(SEGMENT.finditer(plan))
    if marks:
        sections: list[tuple[str, str]] = []
        for i, mark in enumerate(marks):
            end = marks[i + 1].start() if i + 1 < len(marks) else len(plan)
            sections.append((mark.group(1), plan[mark.end():end].strip() + "\n"))
        if sections:
            return _dedupe_files(sections)

    # {"files": [...]} or {path: content}, including inside a code fence.
    from_json = _json_files(plan)
    if from_json:
        return from_json

    raw_blocks: list[tuple[str | None, str, str]] = []
    prev_end = 0
    for match in _FENCE.finditer(plan):
        gap = plan[prev_end:match.start()]
        prev_end = match.end()
        info = match.group(1).strip()
        lang = info.split()[0] if info else ""
        if lang.strip().lower() in _SHELL_LANGS:
            continue
        content = match.group(2)
        label: str | None = None
        info_paths = [m.group(1) for m in _PATH_TOKEN.finditer(info)]
        if info_paths:
            label = info_paths[-1]
        if label is None:
            labels = _label_paths(gap)
            if labels:
                label = labels[-1]
        if label is None:
            tail = [line.strip().lower() for line in gap.splitlines() if line.strip()][-1:]
            if tail and re.search(r"\b(?:expected output|output|result|example|command|usage|run)\b\s*:?$", tail[0]):
                continue
        if label is not None and not _language_matches(label, lang):
            continue
        raw_blocks.append((label, content, lang))

    if not raw_blocks:
        return None

    labels = [label for label, _, _ in raw_blocks]
    counts: dict[str, int] = {}
    for label in labels:
        if label is not None:
            counts[label] = counts.get(label, 0) + 1
    needs_fix = any(label is None for label in labels) or any(count > 1 for count in counts.values())
    if needs_fix:
        labelish = _unique_in_order(_label_paths(plan))
        all_paths = _unique_in_order([m.group(1) for m in _PATH_TOKEN.finditer(plan)])
        if len(labelish) == len(raw_blocks):
            fixed_blocks = [
                (labelish[i], raw_blocks[i][1], raw_blocks[i][2]) for i in range(len(raw_blocks))
            ]
        else:
            used: set[str] = set()
            fixed_blocks = []
            for label, content, block_lang in raw_blocks:
                if label is None or label in used or not _language_matches(label, block_lang):
                    pool = [
                        p
                        for p in labelish + all_paths
                        if p not in used and _language_matches(p, block_lang)
                    ]
                    if pool:
                        label = pool[0]
                if label is None or label in used or not _language_matches(label, block_lang):
                    continue
                used.add(label)
                fixed_blocks.append((label, content, block_lang))
    else:
        fixed_blocks = [
            (label, content, block_lang)
            for label, content, block_lang in raw_blocks
            if label is not None and _language_matches(label, block_lang)
        ]
    result = _dedupe_files([(label, content) for label, content, _ in fixed_blocks])
    return result or None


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


def _fallback_checks(workspace: Path) -> tuple[bool, str]:
    """Run tests pytest did not collect (misnamed test files or module asserts).

    A PASS is only possible after at least one real test function or top-level
    assert executed; an import failure or a workspace with no checks is a FAIL.
    """
    files: list[tuple[Path, str]] = []
    for script in sorted(workspace.rglob("*.py")):
        rel_parts = script.relative_to(workspace).parts
        if any(part in {".venv", "__pycache__", ".pytest_cache"} for part in rel_parts):
            continue
        source = script.read_text(errors="replace")
        has_test_def = re.search(r"^def\s+test_\w*\s*\(", source, re.M) is not None
        has_test_class = re.search(r"^class\s+Test\w*", source, re.M) is not None
        has_top_assert = any(re.match(r"^assert\b", line) for line in source.splitlines())
        if has_test_def or has_test_class or has_top_assert:
            files.append((script, source))
    if not files:
        return False, "pytest collected no tests, and no test functions or module-level asserts were found"

    lines: list[str] = []
    failures: list[str] = []
    passed = 0
    sys.path.insert(0, str(workspace.resolve()))
    try:
        for index, (script, source) in enumerate(files):
            safe_stem = re.sub(r"\W+", "_", script.stem)
            module_name = f"_outfall_demo_check_{index}_{safe_stem}"
            spec = importlib.util.spec_from_file_location(module_name, script)
            if spec is None or spec.loader is None:
                failures.append(f"{script.name}: could not import")
                continue
            module = importlib.util.module_from_spec(spec)
            try:
                spec.loader.exec_module(module)
            except Exception:
                failures.append(f"{script.name}: import failed\n{traceback.format_exc(limit=2)}")
                continue
            funcs = [
                (name, value)
                for name, value in vars(module).items()
                if name.startswith("test_") and callable(value)
            ]
            if funcs:
                for name, fn in funcs:
                    try:
                        params = inspect.signature(fn).parameters
                    except (TypeError, ValueError):
                        params = {}
                    if params:
                        failures.append(f"{script.name}::{name}: needs fixtures/args pytest could not collect")
                        continue
                    try:
                        fn()
                    except Exception:
                        failures.append(f"{script.name}::{name}: failed\n{traceback.format_exc(limit=2)}")
                    else:
                        passed += 1
                        lines.append(f"{script.name}::{name}: passed")
            elif any(re.match(r"^assert\b", line) for line in source.splitlines()):
                passed += 1
                lines.append(f"{script.name}: module-level assert passed")
            else:
                failures.append(f"{script.name}: no runnable test function or top-level assert")
    finally:
        sys.path.remove(str(workspace.resolve()))
    if failures:
        return False, "\n".join([*lines, *(f"FAIL {failure}" for failure in failures)])
    if passed == 0:
        return False, "pytest collected no tests, and fallback executed no checks"
    return True, "\n".join([*lines, f"fallback executed {passed} check(s) and all passed"])


def verify_workspace(workspace: Path) -> tuple[bool, str]:
    """Run the workspace tests; fall back to uncollected checks with a real count."""
    proc = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", str(workspace)],
        cwd=workspace,
        capture_output=True,
        text=True,
        timeout=120,
    )
    report = (proc.stdout or "") + (proc.stderr or "")
    if proc.returncode == 0:
        return True, report
    if proc.returncode != 5:
        return False, report + f"\npytest exited {proc.returncode}"
    print("pytest found no test functions; checking test functions and top-level asserts directly")
    ok, fallback_report = _fallback_checks(workspace)
    return ok, report + "\n" + fallback_report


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
    ok, report = verify_workspace(workspace)
    print(report[-1500:])
    print("VERIFICATION:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
