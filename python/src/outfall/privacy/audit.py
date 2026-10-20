"""Port of `src/privacy/audit.ts` — append-only JSONL audit log."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime

from outfall.core.secure_io import SECRET_FILE_MODE

from .types import AuditEntry

# Rotate by archiving, never by rewriting: the audit trail is evidence, so an
# append-only log that silently trims old lines would defeat its own purpose.
# Past this size the active file is renamed to `<path>.<timestamp>` and a fresh
# one starts; nothing is lost, the active file stays bounded.
AUDIT_ROTATE_BYTES = 8 * 1024 * 1024


class AuditLogger:
    def __init__(self, path: str | None = None, rotate_bytes: int = AUDIT_ROTATE_BYTES) -> None:
        self._path = path
        self._rotate_bytes = rotate_bytes

    @property
    def enabled(self) -> bool:
        return bool(self._path)

    async def record(self, entry: AuditEntry) -> None:
        if not self._path:
            return
        try:
            os.makedirs(os.path.dirname(self._path), exist_ok=True)
            # The audit log records the detector's matches — the raw secret values,
            # as evidence of what was caught. That makes it sensitive in its own
            # right, so create it owner-only and keep it that way. Append-only, so
            # this cannot use the atomic-write helper.
            existed = os.path.exists(self._path)
            fd = os.open(self._path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, SECRET_FILE_MODE)
            with os.fdopen(fd, "a", encoding="utf-8") as f:
                if not existed:
                    os.chmod(self._path, SECRET_FILE_MODE)
                line = json.dumps(
                {
                    "timestamp": entry.timestamp,
                    "taskId": entry.task_id,
                    "targetProvider": entry.target_provider,
                    "targetModel": entry.target_model,
                    "outcome": entry.outcome,
                    "hits": [{"severity": h.severity, "label": h.label, "matches": h.matches} for h in entry.hits],
                    "messagesIn": entry.messages_in,
                    "messagesOut": entry.messages_out,
                    "charsIn": entry.chars_in,
                    "charsOut": entry.chars_out,
                    "kind": entry.kind,
                    "sentKeys": entry.sent_keys,
                }
                )
                f.write(line + "\n")
            self._rotate_if_needed()
        except Exception:
            pass  # audit logging must never break the request path

    def _rotate_if_needed(self) -> None:
        """Archive the active file once it passes `rotate_bytes`.

        Called synchronously right after a write — single event loop, no await
        between the size check and the rename, so no entry can land in the
        archived file's name by accident.
        """
        if not self._path:
            return
        try:
            if os.path.getsize(self._path) <= self._rotate_bytes:
                return
            stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S-%f")
            os.replace(self._path, f"{self._path}.{stamp}")
        except OSError:
            pass  # rotation is housekeeping; never break the request path for it


__all__ = ["AuditLogger"]
