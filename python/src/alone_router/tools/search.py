"""Port of `src/tools/search.ts` — grep + glob tools over the workspace."""

from __future__ import annotations

import asyncio
import os
import re
from collections.abc import Callable

from .types import Tool, ToolContext, ToolResult
from .util import clamp_path, req_str, truncate

_IMMUTABLE = re.compile(r"[.+^${}()|[\]\\]")


def glob_to_regexp(glob: str) -> re.Pattern[str]:
    parts = glob.split("/")
    pattern = "/".join(_glob_part(p) for p in parts)
    return re.compile(f"^{pattern}$")


def _glob_part(part: str) -> str:
    if part == "**":
        return ".*"
    out = _IMMUTABLE.sub(r"\\\g<0>", part)
    out = out.replace("*", "[^/]*").replace("?", "[^/]")
    return out


async def _walk(
    root: str,
    depth: int,
    max_depth: int,
    on_file: Callable[[str], None],
) -> None:
    if depth > max_depth:
        return
    try:
        names = await asyncio.to_thread(os.listdir, root)
    except OSError:
        return
    for name in sorted(names):
        full = os.path.join(root, name)
        is_dir = await asyncio.to_thread(os.path.isdir, full)
        if name.startswith(".") and is_dir:
            continue
        if is_dir:
            await _walk(full, depth + 1, max_depth, on_file)
        elif await asyncio.to_thread(os.path.isfile, full):
            on_file(full)


def create_search_tools(ctx: ToolContext) -> list[Tool]:
    async def grep(args: dict, _ctx: ToolContext) -> ToolResult:
        pattern = req_str(args, "pattern")
        if not pattern:
            return ToolResult(ok=False, output="search.grep requires a pattern", error="missing pattern")
        try:
            re_ = re.compile(pattern, re.IGNORECASE)
        except re.error:
            return ToolResult(ok=False, output=f"invalid regex: {pattern}", error="invalid regex")
        try:
            root = clamp_path(ctx, req_str(args, "path") or ".")
        except ValueError as err:
            return ToolResult(ok=False, output=str(err), error="path denied")
        glob_arg = req_str(args, "glob")
        glob_re = glob_to_regexp(glob_arg) if glob_arg else None
        try:
            max_results = min(int(args.get("maxResults", 50)), 200)
        except (TypeError, ValueError):
            max_results = 50

        files: list[str] = []
        await _walk(root, 0, 8, files.append)

        matches: list[str] = []
        rel = os.path.relpath
        base = os.path.basename
        for p in files:
            if len(matches) >= max_results:
                break
            if glob_re and not glob_re.search(base(p)) and not glob_re.search(rel(p, root)):
                continue
            try:
                text = await asyncio.to_thread(_read_utf8, p)
            except OSError:
                continue
            for i, line in enumerate(text.split("\n")):
                if len(matches) >= max_results:
                    break
                if re_.search(line):
                    matches.append(f"{p}:{i + 1}:{line[:200]}")
        out = matches[:max_results] if len(matches) > max_results else matches
        if len(matches) > max_results:
            out.append(f"…{len(matches) - max_results} more matches")
        return ToolResult(ok=True, output=truncate(ctx, "\n".join(out) or "(no matches)"))

    async def glob_tool(args: dict, _ctx: ToolContext) -> ToolResult:
        pattern = req_str(args, "pattern")
        if not pattern:
            return ToolResult(ok=False, output="search.glob requires a pattern", error="missing pattern")
        try:
            re_ = glob_to_regexp(pattern)
        except re.error:
            return ToolResult(ok=False, output=f"invalid glob: {pattern}", error="invalid glob")
        try:
            root = clamp_path(ctx, req_str(args, "path") or ".")
        except ValueError as err:
            return ToolResult(ok=False, output=str(err), error="path denied")
        try:
            max_results = min(int(args.get("maxResults", 100)), 500)
        except (TypeError, ValueError):
            max_results = 100

        found: list[str] = []

        def consider(p: str) -> None:
            if len(found) >= max_results:
                return
            r = os.path.relpath(p, root)
            if re_.search(r) or re_.search(os.path.basename(p)):
                found.append(r)

        visited: set[str] = set()
        await _walk_watched(root, 0, 8, consider, visited)
        out = found[:max_results]
        if len(found) > max_results:
            out.append(f"…{len(found) - max_results} more files")
        return ToolResult(ok=True, output=truncate(ctx, "\n".join(out) or "(no files)"))

    return [
        Tool(
            "search.grep",
            "Search file contents with a regex. Args: { pattern, path?, glob?, maxResults? }",
            grep,
        ),
        Tool(
            "search.glob",
            "Find files by glob pattern. Args: { pattern, path?, maxResults? }",
            glob_tool,
        ),
    ]


def _read_utf8(path: str) -> str:
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


async def _walk_watched(
    root: str,
    depth: int,
    max_depth: int,
    on_file: Callable[[str], None],
    visited: set[str],
) -> None:
    if depth > max_depth or root in visited:
        return
    visited.add(root)
    await _walk(root, depth, max_depth, on_file)


__all__ = ["create_search_tools", "glob_to_regexp"]
