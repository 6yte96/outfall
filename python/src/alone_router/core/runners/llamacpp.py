"""llama.cpp runner driver — direct GGUF control.

Scans a models directory for .gguf files, downloads models from HuggingFace
with progress, and manages a `llama-server` subprocess with hardware-derived
flags. The spawned server speaks OpenAI-compatible HTTP on a managed port,
which is exactly what the router's `openai` local provider consumes.
"""

from __future__ import annotations

import asyncio
import os
import re
import shutil
import socket
import subprocess
from collections.abc import Callable

import httpx

DEFAULT_PORT = 8899
_QUANT_RE = re.compile(r"(q\d+_[a-z0-9_]+|iq\d+_[a-z0-9_]+|f16|f32|bf16)", re.IGNORECASE)


class LlamaCppRunner:
    def __init__(
        self,
        models_dir: str,
        binary_hint: str | None = None,
        http: httpx.AsyncClient | None = None,
    ) -> None:
        self.models_dir = os.path.expanduser(models_dir)
        self._binary_hint = binary_hint
        self._http = http or httpx.AsyncClient(timeout=60)
        self._owns_http = http is None
        self._proc: subprocess.Popen | None = None
        self._port: int | None = None

    # ------------------------------------------------------------------
    # binary + models
    # ------------------------------------------------------------------

    @property
    def binary(self) -> str | None:
        if self._binary_hint and os.path.isfile(self._binary_hint):
            return self._binary_hint
        if self._binary_hint:
            found = shutil.which(self._binary_hint)
            if found:
                return found
        env = os.environ.get("ALONE_ROUTER_LLAMACPP_BIN")
        if env:
            return env if os.path.isfile(env) else shutil.which(env)
        return shutil.which("llama-server")

    def list_models(self) -> list[dict]:
        out: list[dict] = []
        try:
            files = sorted(os.listdir(self.models_dir))
        except OSError:
            return out
        for f in files:
            if not f.lower().endswith(".gguf"):
                continue
            path = os.path.join(self.models_dir, f)
            m = _QUANT_RE.search(f)
            out.append(
                {
                    "id": f,
                    "runner": "llama.cpp",
                    "sizeBytes": os.path.getsize(path) if os.path.isfile(path) else 0,
                    "quant": m.group(1) if m else "",
                    "path": path,
                }
            )
        return out

    def find_model(self, name: str) -> dict | None:
        for m in self.list_models():
            if m["id"] == name or name in str(m["id"]):
                return m
        return None

    # ------------------------------------------------------------------
    # HuggingFace download
    # ------------------------------------------------------------------

    async def download(
        self,
        repo: str,
        file: str,
        on_progress: Callable[[int, str], None] | None = None,
    ) -> str | None:
        """Stream a GGUF from HuggingFace into the models dir. Returns the
        local path or None on failure."""
        url = f"https://huggingface.co/{repo.strip('/')}/resolve/main/{file.strip('/')}"
        return await self.download_url(url, on_progress=on_progress)

    async def download_url(
        self,
        url: str,
        on_progress: Callable[[int, str], None] | None = None,
    ) -> str | None:
        """Stream any direct .gguf HTTP(S) URL into the models dir."""
        if not url.lower().startswith(("http://", "https://")):
            return None
        dest = os.path.join(self.models_dir, os.path.basename(url.split("?")[0].rstrip("/")))
        os.makedirs(self.models_dir, exist_ok=True)
        if not dest.lower().endswith(".gguf"):
            dest += ".gguf"
        tmp = f"{dest}.part"
        try:
            async with self._http.stream("GET", url, follow_redirects=True, timeout=300) as r:
                if r.status_code != 200:
                    return None
                total = int(r.headers.get("content-length") or 0)
                written = 0
                with open(tmp, "wb") as f:
                    async for chunk in r.aiter_bytes(1024 * 256):
                        f.write(chunk)
                        written += len(chunk)
                        if on_progress and total:
                            on_progress(int(written * 100 / total), f"{written // (1024 * 1024)} MB")
                if total and written < total:
                    return None
        except httpx.HTTPError:
            return None
        os.replace(tmp, dest)
        return dest

    # ------------------------------------------------------------------
    # server lifecycle
    # ------------------------------------------------------------------

    def running(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def server_url(self) -> str | None:
        return f"http://127.0.0.1:{self._port}" if self._port is not None else None

    @staticmethod
    def free_port() -> int:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            return int(s.getsockname()[1])

    async def start(
        self,
        model_path: str,
        port: int | None = None,
        n_ctx: int = 8192,
        n_gpu_layers: int = -1,
    ) -> bool:
        binary = self.binary
        if not binary:
            return False
        if self.running():
            return True
        port = port or DEFAULT_PORT
        args = [
            binary,
            "-m",
            model_path,
            "--port",
            str(port),
            "--ctx-size",
            str(n_ctx),
            "-ngl",
            str(n_gpu_layers),
        ]
        log_dir = os.path.dirname(model_path)
        log = os.path.join(log_dir, f"llama-server-{port}.log")
        with open(log, "a", encoding="utf-8") as f:
            try:
                self._proc = subprocess.Popen(
                    args,
                    stdout=f,
                    stderr=subprocess.STDOUT,
                    start_new_session=True,
                )
            except OSError:
                self._proc = None
                return False
        self._port = port
        for _ in range(60):
            if self._proc.poll() is not None:
                return False
            try:
                r = await self._http.get(f"http://127.0.0.1:{port}/health", timeout=1)
                if r.status_code == 200:
                    return True
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.5)
        return False

    async def stop(self) -> None:
        proc = self._proc
        self._proc = None
        self._port = None
        if proc is None or proc.poll() is not None:
            return
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=3)

    async def aclose(self) -> None:
        await self.stop()
        if self._owns_http:
            await self._http.aclose()


__all__ = ["DEFAULT_PORT", "LlamaCppRunner"]
