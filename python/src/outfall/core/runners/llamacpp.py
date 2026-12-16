"""llama.cpp runner driver — direct GGUF control.

Scans a models directory for .gguf files, downloads models from HuggingFace
with progress, and manages a `llama-server` subprocess with hardware-derived
flags. The spawned server speaks OpenAI-compatible HTTP on a managed port, and
the router consumes its `/v1/completions` through the `completions` local
provider — not the chat endpoint, which would template the tools block
(docs/WORKER-CONTRACT.md §3).
"""

from __future__ import annotations

import asyncio
import ipaddress
import os
import re
import shutil
import socket
import sys
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlparse

import httpx

from outfall.contracts.types import DEFAULT_WORKER_PORT

DEFAULT_PORT = DEFAULT_WORKER_PORT
_QUANT_RE = re.compile(r"(q\d+_[a-z0-9_]+|iq\d+_[a-z0-9_]+|f16|f32|bf16)", re.IGNORECASE)

# Model downloads are large but not unbounded. 64 GiB is far beyond any real
# GGUF and stops a malicious or misconfigured URL from filling the disk.
MAX_DOWNLOAD_BYTES = 64 * 1024 * 1024 * 1024
MAX_REDIRECTS = 5


def _is_blocked_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """True for addresses that must never be fetched from a user-supplied URL.

    Covers loopback, private and link-local ranges, and the cloud metadata
    endpoint. `is_private`/`is_link_local` catch the RFC1918 and 169.254 ranges;
    the metadata address is listed explicitly because some resolvers classify it
    oddly and because it is the single highest-value SSRF target.
    """
    if ip.is_loopback or ip.is_private or ip.is_link_local or ip.is_reserved or ip.is_multicast:
        return True
    if ip.is_unspecified:
        return True
    return str(ip) in {"169.254.169.254", "fd00:ec2::254"}


def validate_download_url(url: str) -> str | None:
    """Return an error string if `url` is unsafe to fetch, else None.

    A model download is a server-side fetch of a user-supplied URL, reachable
    from `POST /api/models/download-url`. Without checks that is a request
    forgery primitive: the gateway could be pointed at loopback, at anything on
    a private network, or at a cloud metadata endpoint to steal instance
    credentials.

    Only the scheme and a public address are accepted. Redirects are *not*
    followed blindly — each hop is re-checked by the caller, because a public
    URL that 302s to `http://169.254.169.254/` is the standard way around a
    naive host check.
    """
    try:
        parsed = urlparse(url)
    except ValueError:
        return "malformed URL"

    if parsed.scheme not in ("http", "https"):
        return "only http:// and https:// URLs are allowed"
    if not parsed.hostname:
        return "URL has no host"

    host = parsed.hostname.lower().rstrip(".")
    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror:
        return f"cannot resolve host {host!r}"

    for info in infos:
        ip_text = info[4][0]
        try:
            ip = ipaddress.ip_address(ip_text)
        except ValueError:
            return f"unparseable address for {host!r}"
        if _is_blocked_ip(ip):
            return f"{host!r} resolves to {ip_text}, which is loopback/private/link-local/metadata"

    return None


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
        self._proc: asyncio.subprocess.Process | None = None
        self._port: int | None = None
        #: Why the last `start()` failed. `start()` returns a bool because
        #: callers branch on it, but "llama-server failed to start" is not an
        #: answer anyone can act on, so the reason is kept here for them.
        self.last_error: str | None = None
        #: Where the last server wrote its output. Kept after the process is
        #: gone, because the interesting case is a server that died: the
        #: dashboard's log tail has to work *after* `running()` is False.
        self.log_path: str | None = None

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
        env = os.environ.get("OUTFALL_LLAMACPP_BIN")
        if env:
            return env if os.path.isfile(env) else shutil.which(env)
        on_path = shutil.which("llama-server")
        if on_path:
            return on_path
        # Last: a runtime a previous `outfall init` already acquired and proved.
        #
        # Without this, `init` was the only thing in the product that could see
        # its own work. It calls `use_binary()` on its own runner instance, so
        # the knowledge lived in that one process: a gateway started afterwards
        # looked at the env var and PATH, found nothing, and answered a launch
        # with "no llama-server binary — … or run `outfall init` to fetch the
        # pinned build" to a user who had just run exactly that. Measured on a
        # Colab T4, where `init` had cached a working binary two commands
        # earlier.
        #
        # Imported here rather than at module scope: `llama_release` imports
        # httpx, and this runner is constructed in paths that must stay light.
        from outfall.core.runners import llama_release

        cache = llama_release.runtime_dir()
        if os.path.isdir(cache):
            return llama_release.find_server_binary(cache)
        return None

    def use_binary(self, path: str) -> None:
        """Adopt a binary the acquisition layer has already proved.

        A plain setter rather than a constructor argument because acquisition
        happens after the runner exists — `outfall init` and the dashboard both
        hand one over at runtime.
        """
        self._binary_hint = path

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
        """Stream a direct .gguf HTTP(S) URL into the models dir.

        Redirects are followed manually so every hop is re-validated: a public
        URL that 302s to a private or metadata address is the usual way a
        host-only SSRF check gets bypassed. Size is capped so a hostile or
        misconfigured URL cannot fill the disk.
        """
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            err = validate_download_url(current)
            if err:
                print(f"[outfall] download refused: {err}", file=sys.stderr)
                return None
            try:
                async with self._http.stream("GET", current, follow_redirects=False, timeout=300) as r:
                    if r.status_code in (301, 302, 303, 307, 308):
                        location = r.headers.get("location")
                        if not location:
                            return None
                        current = str(httpx.URL(current).join(location))
                        continue
                    if r.status_code != 200:
                        return None
                    declared = int(r.headers.get("content-length") or 0)
                    if declared and declared > MAX_DOWNLOAD_BYTES:
                        print(
                            f"[outfall] download refused: content-length {declared} exceeds cap",
                            file=sys.stderr,
                        )
                        return None
                    # Named from the URL that was *asked for*, not from
                    # wherever the redirects ended. Hugging Face resolves a
                    # `.gguf` link to a CDN path whose basename is the blob's
                    # SHA-256, so `outfall init` saved the worker as
                    # `a76437bf…ffa0.gguf` and the model library showed 64 hex
                    # characters where a name belongs. It is also the safer
                    # rule: a redirect should not get to choose a filename on
                    # this disk.
                    dest = self._dest_for(url)
                    tmp = f"{dest}.part"
                    written = 0
                    try:
                        with open(tmp, "wb") as f:
                            async for chunk in r.aiter_bytes(1024 * 256):
                                written += len(chunk)
                                if written > MAX_DOWNLOAD_BYTES:
                                    print(
                                        "[outfall] download aborted: size cap exceeded",
                                        file=sys.stderr,
                                    )
                                    Path(tmp).unlink(missing_ok=True)
                                    return None
                                f.write(chunk)
                                if on_progress and declared:
                                    on_progress(
                                        int(written * 100 / declared),
                                        f"{written // (1024 * 1024)} MB",
                                    )
                    except BaseException:
                        Path(tmp).unlink(missing_ok=True)
                        raise
                    if declared and written < declared:
                        Path(tmp).unlink(missing_ok=True)
                        return None
                    os.replace(tmp, dest)
                    return dest
            except httpx.HTTPError as err:
                print(f"[outfall] download failed: {err}", file=sys.stderr)
                return None
        print("[outfall] download refused: too many redirects", file=sys.stderr)
        return None

    def _dest_for(self, url: str) -> str:
        """Filesystem destination derived from the requested URL's path.

        Uses only the basename, so a crafted path cannot traverse out of
        `models_dir`, and the *requested* URL rather than the final hop — see
        `download_url`.
        """
        os.makedirs(self.models_dir, exist_ok=True)
        name = os.path.basename(urlparse(url).path.rstrip("/")) or "model.gguf"
        name = name.replace("\x00", "")
        if not name.lower().endswith(".gguf"):
            name += ".gguf"
        return os.path.join(self.models_dir, name)

    # ------------------------------------------------------------------
    # server lifecycle
    # ------------------------------------------------------------------

    def running(self) -> bool:
        return self._proc is not None and self._proc.returncode is None

    def server_url(self) -> str | None:
        return f"http://127.0.0.1:{self._port}" if self._port is not None else None

    def tail_log(self, lines: int = 200) -> list[str]:
        """Tail the log the last `llama-server` wrote.

        When the server is the problem, this is the only evidence — and the
        errors it holds are the ones users cannot otherwise see: a GGUF whose
        rope metadata the build rejects, a model larger than RAM, a port
        already taken. `last_error` names the symptom and already points here
        ("… — see <path>"); reading it from the dashboard beats asking for a
        terminal.
        """
        log = self.log_path
        if not log or not os.path.exists(log):
            return []
        try:
            with open(log, encoding="utf-8", errors="replace") as f:
                return f.read().splitlines()[-max(1, lines) :]
        except OSError:
            return []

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
        self.last_error = None
        binary = self.binary
        if not binary:
            self.last_error = (
                "no llama-server binary: install llama.cpp (brew/winget), set "
                "OUTFALL_LLAMACPP_BIN, or run `outfall init` to fetch the pinned build"
            )
            return False
        if self.running():
            await self.stop()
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
        self.log_path = log
        with open(log, "a", encoding="utf-8") as f:
            try:
                self._proc = await asyncio.create_subprocess_exec(
                    *args,
                    stdout=f,
                    stderr=asyncio.subprocess.STDOUT,
                    start_new_session=True,
                )
            except OSError as err:
                self._proc = None
                self.last_error = f"could not execute {binary}: {err}"
                return False
        self._port = port
        healthy = False
        for _ in range(60):
            if self._proc is None or self._proc.returncode is not None:
                code = self._proc.returncode if self._proc else None
                self.last_error = (
                    f"llama-server exited immediately (code {code}) — see {log}. "
                    "A binary built for a newer CPU dies here with SIGILL (-4)."
                )
                return False
            try:
                r = await self._http.get(f"http://127.0.0.1:{port}/health", timeout=1)
                if r.status_code == 200:
                    healthy = True
                    break
            except httpx.HTTPError:
                pass
            await asyncio.sleep(0.5)
        if not healthy:
            self.last_error = f"llama-server did not answer /health on port {port} within 30s — see {log}"
            return False

        # /health is not evidence that the model generates. A server whose
        # weights failed to load, or whose context was rejected, can answer
        # health and then return nothing for every turn — and the router would
        # adopt it as the worker. One token proves the whole path.
        probe = await self.probe_completion(port)
        if probe is not None:
            self.last_error = f"{probe} — see {log}"
            await self.stop()
            return False
        return True

    async def probe_completion(self, port: int, *, timeout: float = 180.0) -> str | None:
        """Ask the server for one token. Returns an error string, or None if fine.

        Deliberately generous with time: on a CPU-only box the first token can
        take a minute while the model warms, and failing a working server for
        being slow would be worse than not probing at all.
        """
        body = {"prompt": "1", "max_tokens": 1, "temperature": 0.0, "stream": False}
        try:
            r = await self._http.post(
                f"http://127.0.0.1:{port}/v1/completions", json=body, timeout=timeout
            )
        except httpx.HTTPError as err:
            return f"llama-server answered /health but /v1/completions failed: {err}"
        if r.status_code != 200:
            return (
                f"llama-server answered /health but /v1/completions returned "
                f"{r.status_code}: {r.text[:200]}"
            )
        try:
            choices = r.json().get("choices")
        except ValueError:
            return "llama-server returned a non-JSON completion"
        if not isinstance(choices, list) or not choices:
            return "llama-server returned a completion with no choices — the model is not generating"
        return None

    async def stop(self) -> None:
        proc = self._proc
        self._proc = None
        self._port = None
        if proc is None or proc.returncode is not None:
            return
        proc.terminate()
        try:
            await asyncio.wait_for(proc.wait(), timeout=8)
        except TimeoutError:
            proc.kill()
            await asyncio.wait_for(proc.wait(), timeout=3)

    async def aclose(self) -> None:
        await self.stop()
        if self._owns_http:
            await self._http.aclose()


__all__ = ["DEFAULT_PORT", "LlamaCppRunner"]
