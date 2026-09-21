"""Ollama runner driver — the friendliest local model daemon.

Talks to the Ollama HTTP API: version probe, model list, pull with progress,
delete, and (when the `ollama` binary exists) auto-starting the daemon so the
panel can go from zero to a working worker without shell commands.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import time
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

DEFAULT_URL = "http://127.0.0.1:11434"

ProgressFn = Callable[[int, str], Awaitable[None]]


class OllamaRunner:
    def __init__(
        self,
        base_url: str | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.base_url = (base_url or DEFAULT_URL).rstrip("/")
        self._http = client or httpx.AsyncClient(base_url=self.base_url, timeout=60)
        self._owns_client = client is None
        self._up_at = 0.0
        self._up = False

    # ------------------------------------------------------------------
    # daemon (health + auto-start)
    # ------------------------------------------------------------------

    @property
    def binary(self) -> str | None:
        return shutil.which("ollama")

    async def is_up(self, cache_secs: float = 3.0) -> bool:
        now = time.monotonic()
        if now - self._up_at < cache_secs:
            return self._up
        self._up_at = now
        try:
            r = await self._http.get("/api/version", timeout=3)
            self._up = r.status_code == 200
        except httpx.HTTPError:
            self._up = False
        return self._up

    async def start_daemon(self, log_dir: str | None = None) -> bool:
        """Spawn `ollama serve` if the binary exists and the server is down."""
        if await self.is_up(0):
            return True
        binary = self.binary
        if not binary:
            return False
        log = os.path.join(log_dir or os.path.expanduser("~/.alone-router"), "ollama.log")
        os.makedirs(os.path.dirname(log), exist_ok=True)
        with open(log, "a", encoding="utf-8") as f:
            subprocess.Popen(
                [binary, "serve"],
                stdout=f,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )
        for _ in range(40):
            if await self.is_up(0):
                return True
            await asyncio.sleep(0.5)
        return False

    # ------------------------------------------------------------------
    # models
    # ------------------------------------------------------------------

    async def list_models(self) -> list[dict[str, Any]]:
        if not await self.is_up():
            return []
        try:
            r = await self._http.get("/api/tags")
        except httpx.HTTPError:
            return []
        if r.status_code != 200:
            return []
        out: list[dict[str, Any]] = []
        for m in r.json().get("models") or []:
            details = m.get("details") or {}
            quant = details.get("quantization_level") or details.get("quantization_level") or ""
            out.append(
                {
                    "id": m.get("name"),
                    "runner": "ollama",
                    "sizeBytes": m.get("size", 0),
                    "quant": quant,
                    "parameterSize": details.get("parameter_size", ""),
                    "modified": m.get("modified_at", ""),
                }
            )
        return out

    async def pull(self, model: str, on_progress: ProgressFn | None = None) -> bool:
        """Streaming pull — reports percent via on_progress → task ledger."""
        if not await self.is_up():
            return False
        try:
            async with self._http.stream("POST", "/api/pull", json={"model": model, "stream": True}) as r:
                if r.status_code != 200:
                    return False
                async for line in r.aiter_lines():
                    if not line:
                        continue
                    try:
                        chunk = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    status = chunk.get("status", "")
                    total = chunk.get("total") or 0
                    done = chunk.get("completed") or 0
                    pct = int(done * 100 / total) if total else (100 if chunk.get("done") else 0)
                    if on_progress:
                        await on_progress(pct, status)
                    if chunk.get("done"):
                        return not chunk.get("error")
            return True
        except httpx.HTTPError:
            return False

    async def delete(self, model: str) -> bool:
        try:
            r = await self._http.request("DELETE", "/api/delete", json={"model": model})
            return r.status_code == 200
        except httpx.HTTPError:
            return False

    async def aclose(self) -> None:
        if self._owns_client:
            await self._http.aclose()


__all__ = ["DEFAULT_URL", "OllamaRunner", "ProgressFn"]
