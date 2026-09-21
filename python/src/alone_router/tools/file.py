"""Port of `src/tools/file.ts` — read/write/list/delete tools."""

from __future__ import annotations

import asyncio
import os

from .types import Tool, ToolContext, ToolResult
from .util import clamp_path, req_str, truncate


def _read_text(path: str) -> str:
    with open(path, encoding="utf-8", errors="replace") as f:
        return f.read()


def _write_text(path: str, content: str) -> None:
    parent = os.path.dirname(path)
    if parent:
        os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(content)


async def _list_walk(ctx: ToolContext, root: str, depth: int, max_depth: int, out: list[str]) -> None:
    if depth > max_depth:
        return
    try:
        names = sorted(await asyncio.to_thread(os.listdir, root))
    except OSError:
        return
    for name in names:
        full = os.path.join(root, name)
        is_dir = await asyncio.to_thread(os.path.isdir, full)
        if name.startswith(".") and is_dir:
            continue
        if is_dir:
            await _list_walk(ctx, full, depth + 1, max_depth, out)
        else:
            out.append(full)


def create_file_tools(ctx: ToolContext) -> list[Tool]:
    async def read(args: dict, _ctx: ToolContext) -> ToolResult:
        path = req_str(args, "path")
        if not path:
            return ToolResult(ok=False, output="file.read requires a path", error="missing path")
        try:
            text = await asyncio.to_thread(_read_text, clamp_path(ctx, path))
            return ToolResult(ok=True, output=truncate(ctx, text))
        except Exception as err:
            return ToolResult(ok=False, output=f"file.read failed: {err}", error=str(err))

    async def write(args: dict, _ctx: ToolContext) -> ToolResult:
        path = req_str(args, "path")
        content = req_str(args, "content")
        if not path or content is None:
            return ToolResult(ok=False, output="file.write requires path and content", error="missing args")
        try:
            full = clamp_path(ctx, path)
            await asyncio.to_thread(_write_text, full, content)
            return ToolResult(ok=True, output=f"wrote {path} ({len(content)} chars)")
        except Exception as err:
            return ToolResult(ok=False, output=f"file.write failed: {err}", error=str(err))

    async def list_files(args: dict, _ctx: ToolContext) -> ToolResult:
        path = req_str(args, "path") or "."
        try:
            depth = min(int(args.get("depth", 2)), 4)
        except (TypeError, ValueError):
            depth = 2
        try:
            out: list[str] = []
            await _list_walk(ctx, clamp_path(ctx, path), 0, depth, out)
            return ToolResult(ok=True, output=truncate(ctx, "\n".join(out)))
        except Exception as err:
            return ToolResult(ok=False, output=f"file.list failed: {err}", error=str(err))

    async def delete(args: dict, _ctx: ToolContext) -> ToolResult:
        path = req_str(args, "path")
        if not path:
            return ToolResult(ok=False, output="file.delete requires a path", error="missing path")
        try:
            await asyncio.to_thread(os.unlink, clamp_path(ctx, path))
            return ToolResult(ok=True, output=f"deleted {path}")
        except Exception as err:
            return ToolResult(ok=False, output=f"file.delete failed: {err}", error=str(err))

    return [
        Tool("file.read", "Read a file from the workspace. Args: { path }", read),
        Tool(
            "file.write",
            "Create or overwrite a file. Args: { path, content }",
            write,
            requires_approval=True,
        ),
        Tool("file.list", "List files in a directory. Args: { path, depth? }", list_files),
        Tool("file.delete", "Delete a file. Args: { path }", delete, requires_approval=True),
    ]


__all__ = ["create_file_tools"]
