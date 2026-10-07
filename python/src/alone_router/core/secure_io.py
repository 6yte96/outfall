"""Owner-only atomic file writes for state that can contain secrets.

The config holds provider API keys in plaintext, and the quota and audit files
sit beside it and describe what was sent. `Path.write_text` and a plain
`open(..., "w")` both inherit the process umask, which is typically 022 and
yields mode 0644 — world-readable to every local account. For a product whose
differentiator is a privacy gate, that is a contradiction.

These helpers write to a temp file created with 0600 and then rename it, so:

- the destination is never briefly world-readable;
- a reader never observes a half-written file;
- the mode is set explicitly, so overwriting a pre-existing 0644 file does not
  leave it readable.
"""

from __future__ import annotations

import os
from pathlib import Path

SECRET_FILE_MODE = 0o600


def write_private(path: str | Path, data: str) -> Path:
    """Atomically write `data` to `path`, readable only by the owner."""
    p = Path(os.path.expanduser(str(path)))
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f"{p.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, SECRET_FILE_MODE)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(data)
        os.chmod(tmp, SECRET_FILE_MODE)
        os.replace(tmp, p)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    # os.replace carries the temp file's mode across, but set it explicitly so
    # the guarantee survives a pre-existing 0644 file being overwritten.
    os.chmod(p, SECRET_FILE_MODE)
    return p


__all__ = ["SECRET_FILE_MODE", "write_private"]
