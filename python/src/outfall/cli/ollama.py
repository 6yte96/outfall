"""Ollama host helpers shared by `outfall` and `outfall init`.

A model listed by Ollama's `/api/tags` is not necessarily on this machine.
Cloud models (`glm-5:cloud`, `gpt-oss:120b-cloud`) sit in the same list as local
ones and are answered by ollama.com, so selecting one as the "local worker"
would send the requests this product promises to keep local to a remote host —
silently, because the host is still `127.0.0.1`. The tag entry reports the truth
in two independent places: the `:cloud` / `-cloud` name suffix, and a non-empty
`remote_host` / `remote_model`. Both are checked: a naming convention alone is
not a guarantee, and the metadata is what the runtime actually says.

Everything here is about *detection*. An explicitly configured cloud model is
the user's choice and is left alone — `outfall` prints a warning instead.
"""

from __future__ import annotations

from typing import Any

import httpx

DEFAULT_BASE = "http://127.0.0.1:11434"
DEFAULT_TIMEOUT = 3.0

_CLOUD_SUFFIXES = (":cloud", "-cloud")


def is_cloud(entry: dict[str, Any]) -> bool:
    """True when this tag entry is answered by Ollama's cloud, not this machine."""
    name = str(entry.get("name") or entry.get("model") or "").strip().lower()
    if name.endswith(_CLOUD_SUFFIXES):
        return True
    return bool(str(entry.get("remote_host") or "").strip() or str(entry.get("remote_model") or "").strip())


def is_cloud_name(name: str) -> bool:
    """The name-only check, for a model id that did not come from `/api/tags`."""
    return name.strip().lower().endswith(_CLOUD_SUFFIXES)


async def fetch(base_url: str = DEFAULT_BASE, *, timeout: float = DEFAULT_TIMEOUT) -> list[dict[str, Any]] | None:
    """Ollama's tag entries, or None when the host is not answering."""
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            res = await client.get(f"{base_url.rstrip('/')}/api/tags")
            res.raise_for_status()
            data = res.json()
    except Exception:  # noqa: BLE001 - "not answering" is the answer
        return None
    models = data.get("models")
    if not isinstance(models, list):
        return []
    return [m for m in models if isinstance(m, dict)]


def names(entries: list[dict[str, Any]]) -> list[str]:
    return [str(m.get("name")) for m in entries if m.get("name")]


def local_entries(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Only the models that run on this machine."""
    return [m for m in entries if not is_cloud(m)]


__all__ = ["DEFAULT_BASE", "DEFAULT_TIMEOUT", "fetch", "is_cloud", "is_cloud_name", "local_entries", "names"]
