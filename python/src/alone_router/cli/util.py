"""CLI helpers (port of `src/cli/util.ts`)."""

from __future__ import annotations

import math


def opt_str(v: str | None) -> str | None:
    return v if isinstance(v, str) and v else None


def opt_num(v: str | None, fallback: int) -> int:
    if v is None:
        return fallback
    try:
        n = float(v)
    except ValueError:
        return fallback
    return int(n) if math.isfinite(n) else fallback
