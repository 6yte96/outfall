"""Port of `src/tools/git.ts` — status/diff/log tools."""

from __future__ import annotations

import asyncio

from .types import Tool, ToolContext, ToolResult
from .util import clamp_path, req_str, truncate

MAX_BUFFER = 4 * 1024 * 1024
GIT_TIMEOUT_SEC = 30


async def _git(ctx: ToolContext, args: list[str]) -> str:
    proc = await asyncio.create_subprocess_exec(
        "git",
        *args,
        cwd=ctx.cwd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        limit=MAX_BUFFER,
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=GIT_TIMEOUT_SEC)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        raise TimeoutError(f"git timed out after {GIT_TIMEOUT_SEC}s") from None
    if proc.returncode != 0:
        raise RuntimeError(stderr.decode(errors="replace").strip() or f"git exited {proc.returncode}")
    return stdout.decode(errors="replace")


def create_git_tools(ctx: ToolContext) -> list[Tool]:
    async def status(_args: dict, _ctx: ToolContext) -> ToolResult:
        try:
            out = await _git(ctx, ["status", "--short"])
            return ToolResult(ok=True, output=truncate(ctx, out or "(clean working tree)"))
        except Exception as err:
            return ToolResult(ok=False, output=f"git.status failed: {err}", error=str(err))

    async def diff(args: dict, _ctx: ToolContext) -> ToolResult:
        path = req_str(args, "path")
        if path:
            try:
                path = clamp_path(ctx, path)
            except ValueError as err:
                return ToolResult(ok=False, output=str(err), error="path denied")
        cmd = ["diff", "--"] + ([path] if path else [])
        try:
            out = await _git(ctx, cmd)
            return ToolResult(ok=True, output=truncate(ctx, out or "(no changes)"))
        except Exception as err:
            return ToolResult(ok=False, output=f"git.diff failed: {err}", error=str(err))

    async def log(args: dict, _ctx: ToolContext) -> ToolResult:
        try:
            count = min(int(args.get("count", 20)), 100)
        except (TypeError, ValueError):
            count = 20
        try:
            out = await _git(ctx, ["log", f"-{count}", "--oneline"])
            return ToolResult(ok=True, output=truncate(ctx, out or "(no commits)"))
        except Exception as err:
            return ToolResult(ok=False, output=f"git.log failed: {err}", error=str(err))

    return [
        Tool("git.status", "Show git status. Args: {}", status),
        Tool("git.diff", "Show uncommitted changes. Args: { path? }", diff),
        Tool("git.log", "Show recent commits. Args: { count? }", log),
    ]


__all__ = ["create_git_tools"]
