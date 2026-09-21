"""Port of `src/tools/util.ts` — arg helpers, truncation, path clamping."""

from __future__ import annotations

import os

from .types import ToolContext


def req_str(args: dict, key: str) -> str | None:
    v = args.get(key)
    return v if isinstance(v, str) and len(v) > 0 else None


def opt_str(args: dict, key: str, fallback: str = "") -> str:
    v = args.get(key)
    return v if isinstance(v, str) else fallback


def opt_num(args: dict, key: str, fallback: int = 0) -> int:
    v = args.get(key)
    return int(v) if isinstance(v, (int, float)) and v == v else fallback


def truncate(ctx: ToolContext, text: str) -> str:
    if len(text) > ctx.max_output_chars:
        return f"{text[: ctx.max_output_chars]}…[truncated]"
    return text


def _is_within(root: str, path: str) -> bool:
    try:
        return os.path.commonpath([root, path]) == root
    except ValueError:
        return False


def clamp_path(ctx: ToolContext, p: str) -> str:
    """Resolve `p` and require it to stay inside `ctx.cwd`.

    Absolute paths, `~`, `..`, and symlink escapes are rejected.
    """
    if not p or not p.strip():
        raise ValueError("empty path")
    cwd = os.path.realpath(ctx.cwd)
    raw = os.path.expanduser(p)
    candidate = raw if os.path.isabs(raw) else os.path.join(cwd, raw)
    real = os.path.realpath(candidate)
    if real != cwd and not _is_within(cwd, real):
        raise ValueError(f"path escapes workspace: {p}")
    return real


__all__ = ["clamp_path", "opt_num", "opt_str", "req_str", "truncate"]
