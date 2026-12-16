"""vLLM runner driver — the primary GPU worker engine.

Manages a `vllm serve` subprocess. vLLM exposes the OpenAI-compatible chat
endpoint and returns native tool calls, so the worker config it produces uses
`local.provider: "openai"` (docs/ARCHITECTURE-LENS.md D5; ADR-001).

This runner does not install vLLM. It detects a `vllm` executable through
`OUTFALL_VLLM_BIN` or PATH and owns the process, log and readiness proof. One
probe completion is generated before a server is adopted: an engine that
answers `/v1/models` but cannot generate a token is not a worker host.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import re
import shutil
import signal
import socket

import httpx

DEFAULT_STARTUP_TIMEOUT = 900.0
#: Qwen3-Coder's parser in vLLM. Other worker models can pass their own
#: `toolParser`, or an empty string to omit the tool-call flags.
DEFAULT_TOOL_PARSER = "qwen3_xml"

_OPTION_RE = re.compile(r"^[A-Za-z0-9_]+$")
_CONTROL_CHARS = ("\x00", "\n", "\r")


def launch_arg_error(
    model: str,
    tool_parser: str | None,
    kv_dtype: str | None,
    tensor_parallel: int | None,
) -> str | None:
    """Return an actionable error for a vLLM launch argument, or None."""
    if not model.strip():
        return "model is required"
    if model != model.strip():
        return "model must not have leading or trailing whitespace"
    if model.startswith("-"):
        return "model must not start with '-'"
    if any(ch in model for ch in _CONTROL_CHARS):
        return "model must not contain control characters"
    if tool_parser is not None and tool_parser != "" and not _OPTION_RE.fullmatch(tool_parser):
        return "toolParser may contain only letters, digits and underscore"
    if kv_dtype is not None and kv_dtype != "" and not _OPTION_RE.fullmatch(kv_dtype):
        return "kvDtype may contain only letters, digits and underscore"
    if tensor_parallel is not None and (
        isinstance(tensor_parallel, bool) or not isinstance(tensor_parallel, int) or tensor_parallel < 1
    ):
        return "tensorParallel must be a positive integer"
    return None


def serve_command(
    binary: str,
    model: str,
    *,
    port: int,
    n_ctx: int,
    tool_parser: str | None,
    kv_dtype: str | None,
    tensor_parallel: int | None,
) -> list[str]:
    """The exact `vllm serve` argv for one worker launch."""
    args = [
        binary,
        "serve",
        model,
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--served-model-name",
        model,
        "--max-model-len",
        str(n_ctx),
    ]
    if tool_parser:
        args += ["--enable-auto-tool-choice", "--tool-call-parser", tool_parser]
    if kv_dtype:
        args += ["--kv-cache-dtype", kv_dtype]
    if tensor_parallel is not None and tensor_parallel > 1:
        args += ["--tensor-parallel-size", str(tensor_parallel)]
    return args


class VllmRunner:
    def __init__(
        self,
        binary_hint: str | None = None,
        log_dir: str | None = None,
        http: httpx.AsyncClient | None = None,
        startup_timeout: float = DEFAULT_STARTUP_TIMEOUT,
    ) -> None:
        self._binary_hint = binary_hint
        self.log_dir = os.path.expanduser(
            log_dir or os.environ.get("OUTFALL_VLLM_LOG_DIR") or "~/.outfall/logs"
        )
        self._http = http or httpx.AsyncClient(timeout=60)
        self._owns_http = http is None
        self._proc: asyncio.subprocess.Process | None = None
        self._port: int | None = None
        self.startup_timeout = startup_timeout
        #: Why the last `start()` failed.
        self.last_error: str | None = None
        #: Where the last server wrote its output. Kept after it stops: a
        #: server that died is exactly when the log is wanted.
        self.log_path: str | None = None

    # ------------------------------------------------------------------
    # binary
    # ------------------------------------------------------------------

    @property
    def binary(self) -> str | None:
        if self._binary_hint and os.path.isfile(self._binary_hint):
            return self._binary_hint
        if self._binary_hint:
            found = shutil.which(self._binary_hint)
            if found:
                return found
        env = os.environ.get("OUTFALL_VLLM_BIN")
        if env:
            return env if os.path.isfile(env) else shutil.which(env)
        return shutil.which("vllm")

    def use_binary(self, path: str) -> None:
        self._binary_hint = path

    # ------------------------------------------------------------------
    # server lifecycle
    # ------------------------------------------------------------------

    def running(self) -> bool:
        return self._proc is not None and self._proc.returncode is None

    def server_url(self) -> str | None:
        return f"http://127.0.0.1:{self._port}" if self._port is not None else None

    def tail_log(self, lines: int = 200) -> list[str]:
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
        model: str,
        *,
        port: int | None = None,
        n_ctx: int = 32768,
        tool_parser: str | None = DEFAULT_TOOL_PARSER,
        kv_dtype: str | None = None,
        tensor_parallel: int | None = None,
        startup_timeout: float | None = None,
    ) -> bool:
        self.last_error = None
        err = launch_arg_error(model, tool_parser, kv_dtype, tensor_parallel)
        if err:
            self.last_error = err
            return False
        if isinstance(n_ctx, bool) or not isinstance(n_ctx, int) or n_ctx < 1:
            self.last_error = "nCtx must be a positive integer"
            return False
        binary = self.binary
        if not binary:
            self.last_error = (
                "no vllm binary — install vLLM (`pip install vllm`), set "
                "OUTFALL_VLLM_BIN=/path/to/vllm, or connect an existing vLLM "
                "server as an OpenAI-compatible host"
            )
            return False
        if self.running():
            await self.stop()
        port = port or self.free_port()
        args = serve_command(
            binary,
            model,
            port=port,
            n_ctx=n_ctx,
            tool_parser=tool_parser,
            kv_dtype=kv_dtype,
            tensor_parallel=tensor_parallel,
        )
        log = os.path.join(self.log_dir, f"vllm-{port}.log")
        self.log_path = log
        self._port = port
        try:
            os.makedirs(self.log_dir, exist_ok=True)
            with open(log, "a", encoding="utf-8") as f:
                try:
                    self._proc = await asyncio.create_subprocess_exec(
                        *args,
                        stdout=f,
                        stderr=asyncio.subprocess.STDOUT,
                        start_new_session=True,
                    )
                except OSError as exc:
                    self._proc = None
                    self._port = None
                    self.last_error = f"could not execute {binary}: {exc}"
                    return False
        except OSError as exc:
            self._proc = None
            self._port = None
            self.last_error = f"could not open the vLLM log {log}: {exc}"
            return False

        timeout = self.startup_timeout if startup_timeout is None else startup_timeout
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        ready = False
        while loop.time() < deadline:
            if self._proc.returncode is not None:
                code = self._proc.returncode
                self.last_error = f"vllm exited before it was ready (code {code}) — see {log}"
                self._port = None
                return False
            try:
                r = await self._http.get(f"http://127.0.0.1:{port}/v1/models", timeout=2)
                if r.status_code == 200:
                    ready = True
                    break
            except httpx.HTTPError:
                pass
            await asyncio.sleep(1.0)
        if not ready:
            self.last_error = f"vllm did not answer /v1/models on port {port} within {int(timeout)}s — see {log}"
            await self.stop()
            return False

        probe = await self.probe_completion(port)
        if probe is not None:
            self.last_error = f"{probe} — see {log}"
            await self.stop()
            return False
        return True

    async def probe_completion(self, port: int, *, timeout: float = 180.0) -> str | None:
        """Ask the server for one token; returns an error string, or None if fine."""
        body = {"prompt": "1", "max_tokens": 1, "temperature": 0.0, "stream": False}
        try:
            r = await self._http.post(f"http://127.0.0.1:{port}/v1/completions", json=body, timeout=timeout)
        except httpx.HTTPError as exc:
            return f"vllm answered /v1/models but /v1/completions failed: {exc}"
        if r.status_code != 200:
            return f"vllm answered /v1/models but /v1/completions returned {r.status_code}: {r.text[:200]}"
        try:
            choices = r.json().get("choices")
        except ValueError:
            return "vllm returned a non-JSON completion"
        if not isinstance(choices, list) or not choices:
            return "vllm returned a completion with no choices — the model is not generating"
        return None

    @staticmethod
    def _signal(proc: asyncio.subprocess.Process, sig: signal.Signals) -> None:
        """Signal the whole process group, so vLLM's engine workers stop too."""
        try:
            os.killpg(os.getpgid(proc.pid), sig)
        except OSError:
            try:
                if sig == signal.SIGTERM:
                    proc.terminate()
                else:
                    proc.kill()
            except ProcessLookupError:
                pass

    async def stop(self) -> None:
        proc = self._proc
        self._proc = None
        self._port = None
        if proc is None or proc.returncode is not None:
            return
        self._signal(proc, signal.SIGTERM)
        try:
            await asyncio.wait_for(proc.wait(), timeout=12)
        except TimeoutError:
            self._signal(proc, signal.SIGKILL)
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(proc.wait(), timeout=3)

    async def aclose(self) -> None:
        await self.stop()
        if self._owns_http:
            await self._http.aclose()


__all__ = ["DEFAULT_STARTUP_TIMEOUT", "DEFAULT_TOOL_PARSER", "VllmRunner", "launch_arg_error", "serve_command"]
