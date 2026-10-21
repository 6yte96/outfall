"""Ollama runner driver — the friendliest local model daemon.

Talks to the Ollama HTTP API: version probe, model list, pull with progress,
delete, and (when the `ollama` binary exists) auto-starting the daemon so the
panel can go from zero to a working worker without shell commands.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shutil
import signal
import time
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

DEFAULT_URL = "http://127.0.0.1:11434"

ProgressFn = Callable[[int, str], Awaitable[None]]


async def _serve_pids() -> list[int]:
    """PIDs of running `ollama serve` processes.

    Matched on the full command line rather than the process name: ollama's
    binary doubles as the CLI (`ollama run`, `ollama pull`), and killing a CLI
    call because its name matched would be an unpleasant surprise. `serve` is
    required as a whole word.
    """
    try:
        proc = await asyncio.create_subprocess_exec(
            "pgrep",
            "-f",
            r"(^|/)ollama(\s|$).*\bserve\b",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError:
        return []
    try:
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=5)
    except TimeoutError:
        with contextlib.suppress(ProcessLookupError):
            proc.kill()
        with contextlib.suppress(Exception):
            await proc.wait()
        return []
    if proc.returncode not in (0, 1):
        return []
    pids: list[int] = []
    for line in (stdout or b"").decode(errors="replace").split():
        try:
            pids.append(int(line))
        except ValueError:
            continue
    return pids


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
        log = os.path.join(log_dir or os.path.expanduser("~/.outfall"), "ollama.log")
        os.makedirs(os.path.dirname(log), exist_ok=True)
        with open(log, "a", encoding="utf-8") as f:
            await asyncio.create_subprocess_exec(
                binary,
                "serve",
                stdout=f,
                stderr=asyncio.subprocess.STDOUT,
                start_new_session=True,
            )
        for _ in range(40):
            if await self.is_up(0):
                return True
            await asyncio.sleep(0.5)
        return False

    async def stop_daemon(self, grace_secs: float = 6.0) -> dict[str, Any]:
        """SIGTERM the daemon, then SIGKILL it if it ignores us.

        Ollama is a *shared* daemon: the user may have other clients talking to
        it, and a wedged one (loaded past RAM, thrashing) cannot be fixed any
        other way — this is the only reset. So it escalates rather than hoping,
        and reports what it actually did instead of claiming success.
        """
        binary = self.binary
        if binary is None:
            return {"ok": False, "error": "ollama binary not found"}
        pids = await _serve_pids()
        if not pids:
            # Nothing to kill. Not an error: the daemon is already down.
            return {"ok": True, "stopped": 0, "note": "daemon was not running"}
        for pid in pids:
            # The process may exit between listing and signalling — that is the
            # outcome we wanted, so losing the race is not an error.
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(pid, signal.SIGTERM)
        deadline = time.monotonic() + grace_secs
        while time.monotonic() < deadline:
            if not await _serve_pids():
                return {"ok": True, "stopped": len(pids), "signal": "SIGTERM"}
            await asyncio.sleep(0.25)
        left = await _serve_pids()
        for pid in left:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(pid, signal.SIGKILL)
        await asyncio.sleep(0.5)
        remaining = await _serve_pids()
        self._up, self._up_at = False, 0.0
        if remaining:
            return {"ok": False, "stopped": len(pids) - len(remaining), "error": "daemon survived SIGKILL"}
        return {"ok": True, "stopped": len(pids), "signal": "SIGKILL"}

    async def restart_daemon(self) -> dict[str, Any]:
        """Stop then boot. The fix for a daemon that answers /api/version but
        hangs on inference — the exact failure a memory-starved box produces."""
        stopped = await self.stop_daemon()
        started = await self.start_daemon()
        return {
            "ok": bool(started),
            "stopped": stopped.get("stopped", 0),
            "started": bool(started),
            "error": stopped.get("error") if not started else None,
        }

    async def probe(self) -> dict[str, Any]:
        """Version + round-trip latency.

        `is_up` only proves the socket answers. A daemon can answer /api/version
        in 2ms and then take minutes on /api/chat — which looks identical to
        "up" from the dashboard while every request hangs. Latency is what makes
        that visible.
        """
        started = time.monotonic()
        try:
            r = await self._http.get("/api/version", timeout=5)
        except httpx.HTTPError as exc:
            return {"up": False, "error": type(exc).__name__, "latencyMs": None}
        ms = round((time.monotonic() - started) * 1000, 1)
        if r.status_code != 200:
            return {"up": False, "error": f"HTTP {r.status_code}", "latencyMs": ms}
        return {"up": True, "latencyMs": ms, "version": (r.json() or {}).get("version", "")}

    async def ps(self) -> list[dict[str, Any]]:
        """Models currently resident in RAM, with VRAM and expiry.

        This is the answer to "why is my 7GB box thrashing" — it shows what is
        actually loaded, which /api/tags does not.
        """
        if not await self.is_up():
            return []
        try:
            r = await self._http.get("/api/ps", timeout=5)
        except httpx.HTTPError:
            return []
        if r.status_code != 200:
            return []
        out: list[dict[str, Any]] = []
        for m in r.json().get("models") or []:
            out.append(
                {
                    "id": m.get("name"),
                    "size": m.get("size", 0),
                    "sizeVram": m.get("size_vram", 0),
                    "expiresAt": m.get("expires_at", ""),
                }
            )
        return out

    def tail_log(self, lines: int = 200) -> list[str]:
        """Tail the daemon log we wrote at boot.

        When the daemon is the problem, the log is the only evidence. Reading it
        from the dashboard beats asking the user to run `tail` in a terminal.
        """
        log = os.path.join(os.path.expanduser("~/.outfall"), "ollama.log")
        if not os.path.exists(log):
            return []
        try:
            with open(log, encoding="utf-8", errors="replace") as f:
                return f.read().splitlines()[-max(1, lines) :]
        except OSError:
            return []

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
