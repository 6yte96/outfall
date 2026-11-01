"""Append-only decision log — the shadow half of the agentic rewrite (P4).

One JSON line per routed turn: what the worker was asked to do, how complex it
looked, which mode was chosen and why, what came back, what crossed, and whether
the turn is a lesson candidate.

Two rules this file exists to enforce:

* **Shadow.** Writing a record must never change routing. `record()` is
  synchronous, best-effort, and reports a failure instead of raising one; no code
  path reads the log back to decide anything.
* **No task text.** The record is assembled from counts and enum-shaped reasons
  (`contracts/decision_record.py`), so the log cannot become a second copy of the
  conversation the privacy gate protects.

Owner-only (0600) for the same reason as the audit and quota files: it describes
what this machine was asked to do.
"""

from __future__ import annotations

import contextlib
import json
import os
from pathlib import Path
from typing import Any

from outfall.contracts.decision_record import DecisionRecord, summarise
from outfall.core.secure_io import SECRET_FILE_MODE


class DecisionLog:
    """Append-only JSONL of routed turns. Never raises on write."""

    def __init__(self, path: str | None) -> None:
        self._path = path

    @property
    def path(self) -> str | None:
        return self._path

    @property
    def enabled(self) -> bool:
        return bool(self._path)

    def record(self, rec: DecisionRecord) -> None:
        """Append one record. A failure is reported, never raised."""
        if not self._path:
            return
        try:
            path = Path(os.path.expanduser(self._path))
            path.parent.mkdir(parents=True, exist_ok=True)
            line = json.dumps(rec.model_dump(by_alias=True), separators=(",", ":"), default=str)
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, SECRET_FILE_MODE)
            try:
                with os.fdopen(fd, "a", encoding="utf-8") as f:
                    f.write(line + "\n")
            finally:
                # An existing file keeps its mode through O_APPEND; set it so a
                # log created by an older build cannot stay world-readable.
                with contextlib.suppress(OSError):
                    os.chmod(path, SECRET_FILE_MODE)
        except Exception as err:  # noqa: BLE001 — shadow telemetry must not break a turn
            print(f"[outfall] decision log write failed: {err}")

    def read(self, limit: int = 200) -> list[dict[str, Any]]:
        """The last `limit` records, oldest first. Unreadable log means none."""
        if not self._path:
            return []
        try:
            text = Path(os.path.expanduser(self._path)).read_text(encoding="utf-8")
        except OSError:
            return []
        out: list[dict[str, Any]] = []
        for line in text.splitlines():
            if not line.strip():
                continue
            try:
                parsed = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                out.append(parsed)
        return out[-max(1, limit) :]

    def summary(self, limit: int = 2000) -> dict[str, Any]:
        return summarise(self.read(limit))


__all__ = ["DecisionLog"]
