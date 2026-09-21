"""Port of `src/tools/shell.ts` — allow-listed shell tool + env listing."""

from __future__ import annotations

import asyncio
import os
import re
from dataclasses import dataclass

from .types import Tool, ToolContext, ToolResult
from .util import req_str, truncate

MAX_BUFFER = 4 * 1024 * 1024
DEFAULT_TIMEOUT_MS = 30_000
MAX_TIMEOUT_MS = 120_000
_SECRET_RE = re.compile(r"(key|secret|token|password|auth|credential)", re.IGNORECASE)
_CMD_SAFE = re.compile(r"^[A-Za-z0-9._/-]+$")


@dataclass
class ShellConfig:
    allow_commands: list[str]
    allow_all: bool = False


def _timeout_ms(raw: object) -> int:
    if isinstance(raw, (int, float)) and raw == raw:
        return max(1, min(int(raw), MAX_TIMEOUT_MS))
    return DEFAULT_TIMEOUT_MS


async def _run_exec(cmd: str, args: list[str], cwd: str, timeout_ms: int) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        cmd,
        *args,
        cwd=cwd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        limit=MAX_BUFFER,
    )
    try:
        stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=timeout_ms / 1000)
    except TimeoutError:
        proc.kill()
        await proc.wait()
        raise
    return proc.returncode or 0, stdout.decode(errors="replace"), stderr.decode(errors="replace")


def create_shell_tools(ctx: ToolContext, cfg: ShellConfig) -> list[Tool]:
    async def run(args: dict, _ctx: ToolContext) -> ToolResult:
        cmd = req_str(args, "command")
        if not cmd:
            return ToolResult(ok=False, output="shell.run requires a command", error="missing command")
        if not _CMD_SAFE.match(cmd):
            return ToolResult(
                ok=False,
                output="shell.run denied: command must be a simple executable path (no shell metacharacters)",
                error="command not allowed",
            )
        if not cfg.allow_all and cmd not in cfg.allow_commands:
            return ToolResult(
                ok=False,
                output=f'shell.run denied: "{cmd}" is not in the allow-list',
                error="command not allowed",
            )
        raw = [a for a in (args.get("args") or []) if isinstance(a, str)]
        timeout_ms = _timeout_ms(args.get("timeoutMs"))
        try:
            code, stdout, stderr = await _run_exec(cmd, raw, ctx.cwd, timeout_ms)
            out = "\n".join(x for x in (stdout, stderr) if x).strip()
            if code != 0:
                return ToolResult(
                    ok=False,
                    output=truncate(ctx, out or f"exit code {code}"),
                    error=f"exit code {code}",
                )
            return ToolResult(ok=True, output=truncate(ctx, out or "(no output)"))
        except TimeoutError:
            return ToolResult(ok=False, output=f"shell.run timed out after {timeout_ms}ms", error="timeout")
        except Exception as err:
            return ToolResult(ok=False, output=truncate(ctx, str(err)), error=str(err))

    async def env(_args: dict, _ctx: ToolContext) -> ToolResult:
        keys = sorted(k for k in os.environ if not _SECRET_RE.search(k))
        return ToolResult(ok=True, output="\n".join(keys))

    return [
        Tool(
            "shell.run",
            "Run a shell command. Args: { command, args?, timeoutMs? }",
            run,
            requires_approval=True,
        ),
        Tool("shell.env", "List non-secret environment variable names. Args: {}", env),
    ]


__all__ = ["ShellConfig", "create_shell_tools"]
