"""Port of `src/privacy/audit.ts` — append-only JSONL audit log."""

from __future__ import annotations

import json
import os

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
            with open(self._path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass  # audit logging must never break the request path


__all__ = ["AuditLogger"]
