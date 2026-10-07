"""Port of `src/privacy/audit.ts` — append-only JSONL audit log."""

from __future__ import annotations

import json
import os

from alone_router.core.secure_io import SECRET_FILE_MODE

from .types import AuditEntry


class AuditLogger:
    def __init__(self, path: str | None = None) -> None:
        self._path = path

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
        except Exception:
            pass  # audit logging must never break the request path


__all__ = ["AuditLogger"]
