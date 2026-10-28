"""Port of `src/privacy/audit.ts` — append-only JSONL privacy audit log.

The log records *that* the gate caught something, not the secret itself. A
plaintext `sk-proj-…` in `~/.outfall/privacy-audit.jsonl` makes the audit trail
the most sensitive file on the machine, and `/api/audit` would serve it to any
`read` key. A fingerprint (label, length, first/last four, salted hash) still
answers "same key as last time?" without keeping the value.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from outfall.core.secure_io import SECRET_FILE_MODE

from .types import AuditEntry

# Rotate by archiving, never by rewriting: the audit trail is evidence, so an
# append-only log that silently trims old lines would defeat its own purpose.
# Past this size the active file is renamed to `<path>.<timestamp>` and a fresh
# one starts; nothing is lost, the active file stays bounded.
AUDIT_ROTATE_BYTES = 8 * 1024 * 1024

_SALT_SUFFIX = ".salt"


class AuditWriteError(RuntimeError):
    """A configured audit log could not be written.

    On the outbound path this is fail-closed: the sanitizer raises, the router
    refuses the crossing, and the user is told nothing left. An unrecorded
    crossing is not a lesser crossing.
    """


def audit_salt(path: str | None) -> str:
    """The per-install audit salt, created owner-only beside the log.

    Stable across restarts so "same key as last time?" survives one. Without a
    path there is nothing to persist, and a process-local random salt is still
    enough to stop the fingerprint being a plain prefix/suffix lookup.
    """
    if not path:
        return secrets.token_hex(16)
    salt_path = path + _SALT_SUFFIX
    try:
        existing = Path(salt_path).read_text(encoding="utf-8").strip()
        if existing:
            return existing
    except OSError:
        pass
    salt = secrets.token_hex(16)
    try:
        os.makedirs(os.path.dirname(salt_path), exist_ok=True)
        fd = os.open(salt_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, SECRET_FILE_MODE)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(salt + "\n")
        os.chmod(salt_path, SECRET_FILE_MODE)
    except OSError:
        pass
    return salt


def fingerprint(value: str, salt: str) -> str:
    """A masked, searchable stand-in for one secret value."""
    raw = str(value)
    digest = hashlib.sha256((salt + raw).encode("utf-8")).hexdigest()[:12]
    if len(raw) <= 8:
        return f"[len {len(raw)} · sha {digest}]"
    return f"{raw[:4]}…{raw[-4:]} (len {len(raw)}, sha {digest})"


def mask_hits(hits: list[dict[str, Any]], salt: str) -> list[dict[str, Any]]:
    """Return a copy of audit hits with every `matches` value fingerprinted.

    Applied on write *and* on read, so an older file that still contains raw
    values is never served over HTTP by `/api/audit`.
    """
    out: list[dict[str, Any]] = []
    for hit in hits:
        if not isinstance(hit, dict):
            continue
        item = dict(hit)
        if item.get("fingerprinted"):
            out.append(item)
            continue
        matches = hit.get("matches")
        if isinstance(matches, list):
            item["matches"] = [
                fingerprint(m, salt) if isinstance(m, str) else m for m in matches
            ]
        item["fingerprinted"] = True
        out.append(item)
    return out


class AuditLogger:
    def __init__(
        self,
        path: str | None = None,
        rotate_bytes: int = AUDIT_ROTATE_BYTES,
        *,
        raw_matches: bool = False,
    ) -> None:
        self._path = path
        self._rotate_bytes = rotate_bytes
        # Opt-in evidence mode. Even then the API masks on read: full values
        # exist only on disk, owner-only, for a human who explicitly asked.
        self._raw_matches = raw_matches
        self._salt = audit_salt(path)

    @property
    def enabled(self) -> bool:
        return bool(self._path)

    def set_raw_matches(self, raw: bool) -> None:
        self._raw_matches = raw

    @property
    def salt(self) -> str:
        return self._salt

    def _recorded_hits(self, entry: AuditEntry) -> list[dict[str, Any]]:
        hits = [
            {"severity": h.severity, "label": h.label, "matches": list(h.matches)}
            for h in entry.hits
        ]
        if self._raw_matches:
            return hits
        return [{**hit, "fingerprinted": True} for hit in mask_hits(hits, self._salt)]

    async def record(self, entry: AuditEntry, *, strict: bool = False) -> bool:
        """Append one audit entry. Returns False when logging is disabled.

        `strict=True` is for the outbound path: when an audit log is configured
        and cannot be written, raise `AuditWriteError` so the caller can refuse
        the crossing. The default remains forgiving for local, non-outbound
        callers — a broken audit file must not take down a worker answer.
        """
        if not self._path:
            return False
        try:
            os.makedirs(os.path.dirname(self._path), exist_ok=True)
            # Owner-only, append-only. Append-only means this cannot use the
            # atomic-write helper.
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
                        "hits": self._recorded_hits(entry),
                        "messagesIn": entry.messages_in,
                        "messagesOut": entry.messages_out,
                        "charsIn": entry.chars_in,
                        "charsOut": entry.chars_out,
                        "definitions": entry.definitions,
                        "kind": entry.kind,
                        "sentKeys": entry.sent_keys,
                    }
                )
                f.write(line + "\n")
            self._rotate_if_needed()
            return True
        except Exception as err:  # noqa: BLE001 — strict mode must catch every write failure
            if strict:
                raise AuditWriteError(f"audit log write failed at {self._path}: {err}") from err
            return False  # audit logging must never break a local request path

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


__all__ = [
    "AUDIT_ROTATE_BYTES",
    "AuditLogger",
    "AuditWriteError",
    "audit_salt",
    "fingerprint",
    "mask_hits",
]
