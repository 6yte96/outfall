"""Port of `src/tools/types.ts` — tool interfaces."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class ToolContext:
    cwd: str
    max_output_chars: int = 8000
    log: Callable[[str], None] = field(default=lambda msg: None)


@dataclass
class ToolResult:
    ok: bool
    output: str
    error: str | None = None


@dataclass
class Tool:
    name: str
    description: str
    execute: Callable[[dict, ToolContext], Awaitable[ToolResult]]
    requires_approval: bool = False


class ToolRegistry(Protocol):
    def has(self, name: str) -> bool: ...

    def list(self) -> list[str]: ...

    def get(self, name: str) -> Tool | None: ...

    async def execute(self, name: str, args: dict, ctx: ToolContext | None = None) -> ToolResult: ...


__all__ = ["Tool", "ToolContext", "ToolRegistry", "ToolResult"]
