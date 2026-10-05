"""Port of `src/tools/registry.ts` — allow-listed tool registry."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from .file import create_file_tools
from .git import create_git_tools
from .search import create_search_tools
from .shell import ShellConfig, create_shell_tools
from .types import Tool, ToolContext, ToolResult
from .web import WebOptions, create_web_tools


@dataclass
class ToolRegistryOptions:
    cwd: str
    allow_list: list[str]
    max_output_chars: int | None = None
    shell: ShellConfig | None = None
    web: WebOptions | None = None
    auto_approve: bool = True


class StandardToolRegistry:
    def __init__(self, opts: ToolRegistryOptions) -> None:
        self._ctx = ToolContext(
            cwd=opts.cwd,
            max_output_chars=opts.max_output_chars or 8000,
            log=lambda msg: print(f"[alone-router] tool: {msg}"),
        )
        self._auto_approve = opts.auto_approve
        self._tools: dict[str, Tool] = {}
        allowed = set(opts.allow_list)

        def add(tool: Tool) -> None:
            if tool.name in allowed:
                self._tools[tool.name] = tool

        for t in create_file_tools(self._ctx):
            add(t)
        for t in create_search_tools(self._ctx):
            add(t)
        for t in create_shell_tools(self._ctx, opts.shell or ShellConfig(allow_commands=[])):
            add(t)
        for t in create_git_tools(self._ctx):
            add(t)
        for t in create_web_tools(self._ctx, opts.web):
            add(t)

    def has(self, name: str) -> bool:
        return name in self._tools

    def list(self) -> list[str]:
        return list(self._tools.keys())

    def descriptions(self) -> Sequence[tuple[str, str]]:
        """`(name, description)` pairs for every enabled tool.

        The description carries the argument schema (e.g. `Args: { path }`).
        The worker prompt must include these — a small model cannot guess the
        argument names, and guessing wrong makes it give up and delegate.
        """
        return [(name, tool.description) for name, tool in sorted(self._tools.items())]

    def get(self, name: str) -> Tool | None:
        return self._tools.get(name)

    async def execute(self, name: str, args: dict, ctx: ToolContext | None = None) -> ToolResult:
        tool = self._tools.get(name)
        if not tool:
            return ToolResult(ok=False, output=f"Unknown tool: {name}", error=f"Unknown tool: {name}")
        if tool.requires_approval and not self._auto_approve:
            return ToolResult(
                ok=False,
                output=f"{name} requires approval (set tools.autoApprove true to allow)",
                error="approval required",
            )
        return await tool.execute(args, ctx or self._ctx)


__all__ = ["StandardToolRegistry", "ToolRegistryOptions"]
