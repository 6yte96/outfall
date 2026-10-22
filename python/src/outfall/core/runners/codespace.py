"""GitHub Codespaces as a worker host — a llama.cpp server you rent by the hour.

Any machine with an authenticated `gh` can put the worker model somewhere else:
create (or reuse) a codespace, install llama.cpp and the GGUF there, start the
server, and forward its port back to a free local port. The router then talks to
`http://127.0.0.1:<local>/v1` and never knows the model is in a datacenter.

Measured on a 2-core `basicLinux32gb` (2026-10-19): an 86-token prompt and 22
tokens out in 7.2 s — about 2.5× this box's CPU, and `$HOME` persists across
stop/start so the 2.4 GB model is downloaded once.

Four `gh` behaviours shaped this module. Each is commented where it bites:

* `gh cs ssh` does **not** propagate exit codes, so a script that fails looks
  like a success. Scripts are piped on stdin (`bash -s`) and report their own
  status with an `OF:EXIT:<code>` marker.
* Passing a command inline makes `gh cs ssh` swallow the first line of output
  (a pty artefact). stdin scripts avoid it — hence the marker protocol rather
  than parsing `/bin/bash -lc`.
* `gh cs ssh` to a **stopped** codespace hangs forever — it neither fails nor
  starts it. Waking one is a REST call: `POST /user/codespaces/{name}/start`.
* `gh cs delete` prompts for confirmation, and a gateway has no terminal.
  Deletion goes through the REST API instead.

Nothing here is Codespaces-specific beyond that: the remote side is plain `bash`
plus `curl`, which is why the same bootstrap works on any host `gh` can reach.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import re
import shlex
import shutil
import socket
import time
from collections.abc import Callable
from typing import Any

import httpx

from outfall.core.runners.llama_release import (
    DEFAULT_WORKER_MODEL_ID,
    DEFAULT_WORKER_MODEL_URL,
    PINNED_BUILD,
)

ProgressFn = Callable[[int, str], None]

#: Public template repo — a codespace from it is a bare Ubuntu with a shell, which
#: is all the bootstrap needs. Any repo the user can open a codespace in works.

DEFAULT_REPO = "github/codespaces-blank"
#: `gh cs create` cannot pick a machine on a machine without a terminal: it errors
#: with "no terminal" unless `-m` is passed. 2 cores / 32 GB is the smallest
#: x86 box and the one measured (7.2 s/turn).
DEFAULT_MACHINE = "basicLinux32gb"
DEFAULT_DISPLAY_NAME = "outfall-worker"
#: Billing guard: a forgotten worker costs 2 core-hours per hour. Free tier is
#: 120 core-hours/month.
DEFAULT_IDLE_TIMEOUT = "30m"
DEFAULT_REMOTE_PORT = 8080
#: llama.cpp is fetched from a pinned release so a rebuild of the codespace does
#: not silently change the runtime under the model. The pin is shared with the
#: local runtime (`llama_release.PINNED_BUILD`): the rope-factor cliff that
#: turns tool calls into prose is a property of a particular build, so a score
#: taken on one host only transfers to the other while both run the same one.
DEFAULT_LLAMA_BUILD = PINNED_BUILD
DEFAULT_LLAMA_TARBALL = (
    "https://github.com/ggml-org/llama.cpp/releases/download/{build}/llama-{build}-bin-ubuntu-x64.tar.gz"
)
#: Shared with the local runtime, so a codespace worker and a local one serve
#: the same model file.
DEFAULT_MODEL_URL = DEFAULT_WORKER_MODEL_URL
DEFAULT_MODEL_ID = DEFAULT_WORKER_MODEL_ID
#: phi4-mini's original window (the GGUF's `rope.scaling.original_context_length`).
#: Above it llama.cpp stops using Phi's short-rope factors and picks the long-rope
#: ones — a different positional encoding, chosen per load in
#: `llama_model::get_rope_factors` ("choose long/short freq factors based on the
#: context size"). Measured on the pinned build and model, same prompt bytes:
#: n_ctx 4096 → the canonical call 15/15, 4097 → prose 0/3, 8192 → prose 0/20.
#: A worker host is only useful if its calls survive, so the default is the window.
PHI4_MINI_WINDOW = 4096
DEFAULT_N_CTX = PHI4_MINI_WINDOW
#: `gh cs list --json` needs 2.20+, `--idle-timeout` 2.28+. Below that the create
#: path fails with an "unknown flag" that reads like a network problem.
MIN_GH = (2, 20, 0)

CREATE_TIMEOUT_SEC = 15 * 60
BOOTSTRAP_TIMEOUT_SEC = 45 * 60
SSH_TIMEOUT_SEC = 120
API_TIMEOUT_SEC = 60
FORWARD_READY_TIMEOUT_SEC = 90
START_TIMEOUT_SEC = 5 * 60
#: A codespace takes ~10 s to wake on a warm host and minutes on a cold one, so
#: the poll interval is deliberately unhurried (and patchable in tests).
WAKE_POLL_SEC = 5.0

_EXIT_RE = re.compile(r"^OF:EXIT:(-?\d+)\s*$", re.MULTILINE)
_STEP_RE = re.compile(r"^OF:STEP:(\d+):(.*)$", re.MULTILINE)
_VERSION_RE = re.compile(r"gh version (\d+)\.(\d+)\.(\d+)")

# ---------------------------------------------------------------------------
# The remote bootstrap. Rendered with @@TOKEN@@ placeholders (never str.format:
# bash is full of braces) and piped to `bash -s` over ssh.
# ---------------------------------------------------------------------------

_BOOTSTRAP = """\
set -euo pipefail
trap 'rc=$?; echo "OF:EXIT:$rc"; exit $rc' EXIT
echo OF:BEGIN

step() { echo "OF:STEP:$1:$2"; }

WORK=@@WORK_DIR@@
BUILD=@@LLAMA_BUILD@@
TARBALL=@@LLAMA_TARBALL@@
MODEL_URL=@@MODEL_URL@@
MODEL="$WORK/models/@@MODEL_ID@@"
PORT=@@REMOTE_PORT@@
CTX=@@N_CTX@@

step 5 "preparing $WORK"
mkdir -p "$WORK/llama.cpp" "$WORK/models"

SERVER_BIN="$(find "$WORK/llama.cpp" -maxdepth 3 -name llama-server -type f 2>/dev/null | head -1 || true)"
if [ -z "$SERVER_BIN" ]; then
  step 12 "fetching llama.cpp $BUILD"
  curl -fsSL -o "$WORK/llama.tar.gz" "$TARBALL"
  tar -xzf "$WORK/llama.tar.gz" -C "$WORK/llama.cpp"
  SERVER_BIN="$(find "$WORK/llama.cpp" -maxdepth 3 -name llama-server -type f | head -1)"
fi
if [ -z "$SERVER_BIN" ]; then
  echo "llama-server is not in the archive fetched from $TARBALL"
  exit 1
fi
SERVER_DIR="$(cd "$(dirname "$SERVER_BIN")" && pwd)"
step 30 "runtime ready: $SERVER_BIN"

if [ ! -f "$MODEL" ]; then
  step 34 "fetching the model (~2.4 GB, one time)"
  curl -fSL -o "$MODEL.part" "$MODEL_URL"
  mv "$MODEL.part" "$MODEL"
fi
step 80 "model ready: $(du -h "$MODEL" | cut -f1)"

cat > "$WORK/run-worker.sh" <<SH
#!/usr/bin/env bash
exec env LD_LIBRARY_PATH="$SERVER_DIR" "$SERVER_BIN" -m "$MODEL" --host 127.0.0.1 --port $PORT -c $CTX --jinja "\\$@"
SH
chmod +x "$WORK/run-worker.sh"

# A live server with the wrong context is worse than no server: the router's
# context guard would pass turns the server then silently truncates. The same
# goes for a live server with the wrong *model*: `up` with a new modelUrl would
# download the new GGUF, find the old server healthy, and report the new model
# while the old one answered every turn — a measurement that lies. Read both
# back and restart when either does not match what was asked for.
RUNNING_CTX=""
RUNNING_MODEL=""
if curl -sf "http://127.0.0.1:$PORT/health" > /dev/null 2>&1; then
  PROPS="$(curl -sf "http://127.0.0.1:$PORT/props" 2>/dev/null || true)"
  RUNNING_CTX="$(printf '%s' "$PROPS" | tr -d ' \\n' \\
    | grep -o '"n_ctx":[0-9]*' | head -1 | cut -d: -f2 || true)"
  RUNNING_MODEL="$(printf '%s' "$PROPS" | tr -d ' \\n' \\
    | grep -o '"model_path":"[^"]*"' | head -1 | cut -d'"' -f4 || true)"
fi

restart_worker() {
  if [ -f "$WORK/llama-server.pid" ]; then
    kill "$(cat "$WORK/llama-server.pid")" 2>/dev/null || true
  fi
  pkill -f "llama-server.*--port $PORT" 2>/dev/null || true
  sleep 2
}

if curl -sf "http://127.0.0.1:$PORT/health" > /dev/null 2>&1; then
  if [ -z "$RUNNING_CTX" ] || [ -z "$RUNNING_MODEL" ]; then
    step 85 "restarting the worker: the server on $PORT reported neither its context nor its model"
    restart_worker
  elif [ "$RUNNING_CTX" != "$CTX" ]; then
    step 85 "restarting the worker: context $RUNNING_CTX -> $CTX"
    restart_worker
  elif [ "$RUNNING_MODEL" != "$MODEL" ]; then
    step 85 "restarting the worker: model $(basename "$RUNNING_MODEL") -> $(basename "$MODEL")"
    restart_worker
  fi
fi

if curl -sf "http://127.0.0.1:$PORT/health" > /dev/null 2>&1; then
  step 92 "worker already running on $PORT"
else
  step 88 "starting llama-server on $PORT with context $CTX"
  nohup "$WORK/run-worker.sh" > "$WORK/llama-server.log" 2>&1 &
  echo $! > "$WORK/llama-server.pid"
fi

# A cold start mmaps a 2.4 GB GGUF off the codespace's disk: measured at 200 s
# on a 2-core box, so the wait is minutes and the loop says so while it waits.
WAITED=0
while [ "$WAITED" -lt 600 ]; do
  if curl -sf "http://127.0.0.1:$PORT/health" > /dev/null 2>&1; then
    step 100 "worker host healthy on $PORT"
    exit 0
  fi
  sleep 2
  WAITED=$((WAITED + 2))
  if [ $((WAITED % 30)) -eq 0 ]; then
    step 92 "loading the model — ${WAITED}s of 600s (a cold load is minutes)"
  fi
done

echo "llama-server did not answer on 127.0.0.1:$PORT within 600s; last log lines:"
tail -20 "$WORK/llama-server.log" 2>/dev/null || true
exit 1
"""


def _render(template: str, **values: Any) -> str:
    """Fill @@TOKEN@@ placeholders. Values are shell-quoted; `raw=True` skips it.

    ``shlex.quote`` on purpose: a model URL or a work dir with a space, a quote
    or a `$` must not be able to change what the remote shell runs.
    """
    out = template
    for key, value in values.items():
        raw = value if isinstance(value, _Raw) else shlex.quote(str(value))
        out = out.replace(f"@@{key}@@", str(raw))
    return out


class _Raw(str):
    """A substitution that is already shell-safe (e.g. ``"$HOME"``)."""


def _tail(text: str, lines: int = 12) -> str:
    rows = [row for row in (text or "").strip().splitlines() if row.strip()]
    return "\n".join(rows[-lines:])


def strip_markers(text: str) -> str:
    """Drop the runner's own protocol lines (`OF:BEGIN` / `OF:STEP:` / `OF:EXIT:`).

    They are the transport, not the message: a human reading an error, or the
    dashboard showing a log tail, should see what the remote shell printed, not
    the envelope it arrived in.
    """
    return "\n".join(line for line in (text or "").splitlines() if not line.startswith("OF:"))


def _free_port() -> int:
    """Same trick as the llama.cpp runner: ask the OS for an unused port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def ctx_warning(
    n_ctx: int, *, model_url: str = DEFAULT_MODEL_URL, model_id: str = DEFAULT_MODEL_ID
) -> str | None:
    """Say the measured cliff out loud when it is about to be walked off.

    Only for the model it was measured on: another GGUF (or a fine-tune that
    knows the format from its weights) may be perfectly happy above the window,
    and warning about that would be superstition rather than measurement.
    """
    if n_ctx <= PHI4_MINI_WINDOW:
        return None
    if model_url != DEFAULT_MODEL_URL or model_id != DEFAULT_MODEL_ID:
        return None
    return (
        f"warning: n_ctx {n_ctx} is above phi-4-mini's original window "
        f"({PHI4_MINI_WINDOW}): llama.cpp switches the model to its long-rope factors there "
        "and the stock model answers in prose instead of emitting tool calls "
        "(measured: 4096 → calls, 4097 → prose)"
    )


class CodespaceRunner:
    """Rent a llama.cpp worker host in a GitHub Codespace, driven by `gh`."""

    def __init__(
        self,
        gh_bin: str | None = None,
        display_name: str | None = None,
        remote_work_dir: str | None = None,
        http: httpx.AsyncClient | None = None,
    ) -> None:
        self.gh_hint = gh_bin or os.environ.get("OUTFALL_GH_BIN")
        self.display_name = display_name or os.environ.get("OUTFALL_CODESPACE_NAME") or DEFAULT_DISPLAY_NAME
        #: None → the remote script uses `$HOME` (expanded remotely, so it is the
        #: codespace user's home). A path here is used verbatim.
        self.remote_work_dir = remote_work_dir or os.environ.get("OUTFALL_CODESPACE_HOME")
        self._http = http or httpx.AsyncClient(timeout=10)
        self._owns_http = http is None
        self.log_lines: list[str] = []
        self._forward: asyncio.subprocess.Process | None = None
        self._forward_drain: asyncio.Task[None] | None = None
        self.local_port: int | None = None
        #: The codespace the live forward points at, so `down` does not have to
        #: ask GitHub which one it meant.
        self.codespace_name: str | None = None
        self._status_cache: tuple[float, dict] | None = None

    # ------------------------------------------------------------------
    # detection
    # ------------------------------------------------------------------

    @property
    def gh(self) -> str | None:
        if self.gh_hint and os.path.isfile(self.gh_hint):
            return self.gh_hint
        if self.gh_hint:
            found = shutil.which(self.gh_hint)
            if found:
                return found
        return shutil.which("gh")

    async def _exec(
        self,
        *args: str,
        timeout: float | None = None,
        stdin: bytes | None = None,
        on_line: Callable[[str], None] | None = None,
    ) -> tuple[int, str]:
        """Run `gh ...`, merged output, never raising for a non-zero exit.

        Timeouts kill the child and return -1 with whatever was printed — a hung
        `gh cs ssh` to a stopped codespace (see module docstring) is the case
        this exists for.

        `on_line` streams stdout as it arrives instead of buffering it. A
        bootstrap runs for minutes (a cold 2.4 GB model load was measured at
        200 s on a 2-core box) and what the user watches is the task ledger,
        which would otherwise sit at 1% until the whole thing finished.
        """
        binary = self.gh
        if binary is None:
            return -1, "gh CLI not found on PATH (install it, or set OUTFALL_GH_BIN)"
        proc = await asyncio.create_subprocess_exec(
            binary,
            *args,
            stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        if on_line is None:
            try:
                raw, _ = await asyncio.wait_for(proc.communicate(stdin), timeout=timeout)
                return proc.returncode or 0, raw.decode("utf-8", "replace")
            except TimeoutError:
                proc.kill()
                after = await proc.communicate()
                partial = after[0].decode("utf-8", "replace") if after and after[0] else ""
                return -1, f"timed out after {timeout}s\n{partial}"
        if stdin is not None and proc.stdin is not None:
            with contextlib.suppress(BrokenPipeError, ConnectionResetError):
                proc.stdin.write(stdin)
                await proc.stdin.drain()
                proc.stdin.close()
        assert proc.stdout is not None
        lines: list[str] = []
        deadline = None if timeout is None else time.monotonic() + timeout
        timed_out = False
        while True:
            remaining = None if deadline is None else deadline - time.monotonic()
            if remaining is not None and remaining <= 0:
                timed_out = True
                break
            try:
                chunk = await asyncio.wait_for(proc.stdout.readline(), timeout=remaining)
            except TimeoutError:
                timed_out = True
                break
            if not chunk:
                break  # EOF: gh closed its stdout
            line = chunk.decode("utf-8", "replace").rstrip("\n")
            lines.append(line)
            # progress must not be able to break the command it reports on
            with contextlib.suppress(Exception):
                on_line(line)
        if timed_out:
            proc.kill()
        rc = await proc.wait()
        out = "\n".join(lines) + ("\n" if lines else "")
        if timed_out:
            return -1, f"timed out after {timeout}s\n{out}"
        return rc or 0, out

    async def version(self) -> str | None:
        rc, out = await self._exec("--version", timeout=20)
        return out.strip().splitlines()[0] if rc == 0 and out.strip() else None

    async def detect(self) -> dict:
        """Is `gh` usable, and who is it? Cheap enough for a status panel."""
        binary = self.gh
        if binary is None:
            return {
                "available": False,
                "path": None,
                "version": None,
                "authenticated": False,
                "login": None,
                "reason": "gh CLI not found — install it (https://cli.github.com) or set OUTFALL_GH_BIN",
            }
        rc, out = await self._exec("--version", timeout=20)
        version = out.strip().splitlines()[0] if rc == 0 and out.strip() else None
        match = _VERSION_RE.search(out)
        if match is not None:
            parsed = tuple(int(part) for part in match.groups())
            if parsed < MIN_GH:
                return {
                    "available": False,
                    "path": binary,
                    "version": version,
                    "authenticated": False,
                    "login": None,
                    "reason": (
                        f"gh {'.'.join(str(p) for p in parsed)} is too old — codespace control needs "
                        f"{'.'.join(str(p) for p in MIN_GH)} or newer (gh cs list --json, --idle-timeout)"
                    ),
                }
        auth_rc, auth_out = await self._exec("auth", "status", timeout=30)
        if auth_rc != 0:
            return {
                "available": True,
                "path": binary,
                "version": version,
                "authenticated": False,
                "login": None,
                "reason": "gh is not authenticated — run `gh auth login`",
            }
        login = None
        api_rc, api_out = await self._exec("api", "user", "--jq", ".login", timeout=30)
        if api_rc == 0 and api_out.strip():
            login = api_out.strip().splitlines()[0]
        return {
            "available": True,
            "path": binary,
            "version": version,
            "authenticated": True,
            "login": login,
            "reason": None,
        }

    # ------------------------------------------------------------------
    # codespace inventory
    # ------------------------------------------------------------------

    async def list_codespaces(self) -> list[dict]:
        rc, out = await self._exec(
            "cs",
            "list",
            "--json",
            "name,displayName,repository,state,machineName,lastUsedAt",
            "--limit",
            "100",
            timeout=API_TIMEOUT_SEC,
        )
        if rc != 0:
            self._note(f"gh cs list failed: {_tail(out, 3)}")
            return []
        try:
            data = self._json(out)
        except ValueError as err:
            self._note(f"gh cs list returned unparseable JSON: {err}")
            return []
        return [item for item in data if isinstance(item, dict)] if isinstance(data, list) else []

    @staticmethod
    def _json(text: str) -> Any:
        return json.loads(text)

    def pick(self, codespaces: list[dict], name: str | None = None) -> dict | None:
        """Choose the codespace to use: an explicit name, else our display name.

        `gh cs list` carries the codespace's own `name` (what `-c` wants) and the
        human `displayName` we set at create time.
        """
        if name:
            return next((cs for cs in codespaces if cs.get("name") == name), None)
        ours = [
            cs
            for cs in codespaces
            if str(cs.get("displayName") or "").strip().lower() == self.display_name.strip().lower()
        ]
        if not ours:
            return None
        ours.sort(key=lambda cs: (cs.get("state") == "Available", str(cs.get("lastUsedAt") or "")), reverse=True)
        return ours[0]

    async def find(self, name: str | None = None) -> dict | None:
        return self.pick(await self.list_codespaces(), name)

    # ------------------------------------------------------------------
    # remote execution
    # ------------------------------------------------------------------

    async def remote(
        self,
        codespace: str,
        script: str,
        on_step: ProgressFn | None = None,
        timeout: float = SSH_TIMEOUT_SEC,
    ) -> dict:
        """Run a bash script inside the codespace. Returns {ok, exitCode, output}.

        The script goes in on **stdin** (`bash -s`): an inline command makes
        `gh cs ssh` swallow the first output line, and gh's own exit code is
        always 0 — see the module docstring. The status comes from the
        `OF:EXIT:<code>` marker the script prints from an `EXIT` trap.
        """
        def on_line(line: str) -> None:
            self._note(line)
            if on_step is None:
                return
            match = _STEP_RE.match(line.strip())
            if match is not None:
                on_step(int(match.group(1)), match.group(2).strip())

        rc, out = await self._exec(
            "cs",
            "ssh",
            "-c",
            codespace,
            "--",
            "bash",
            "-s",
            stdin=script.encode(),
            timeout=timeout,
            on_line=on_line,
        )
        codes = _EXIT_RE.findall(out)  # the last marker wins
        marker = codes[-1] if codes else None
        if marker is None:
            # No marker means the shell never reached its EXIT trap: ssh failed,
            # the codespace is stopped, or the connection dropped. gh's own exit
            # code is useless here — it reports 0 for a remote failure — but it
            # is worth reporting when even gh did not exit cleanly (timeout).
            note = "" if rc == 0 else f" (gh exited {rc})"
            return {
                "ok": False,
                "exitCode": None,
                "output": out,
                "error": f"the codespace did not report a status — ssh failed or the shell died{note}",
            }
        exit_code = int(marker)
        return {
            "ok": exit_code == 0,
            "exitCode": exit_code,
            "output": out,
            "error": None if exit_code == 0 else f"the remote script exited {exit_code}",
        }

    async def bootstrap(
        self,
        codespace: str,
        *,
        model_url: str = DEFAULT_MODEL_URL,
        model_id: str = DEFAULT_MODEL_ID,
        llama_build: str = DEFAULT_LLAMA_BUILD,
        llama_tarball: str | None = None,
        remote_port: int = DEFAULT_REMOTE_PORT,
        n_ctx: int = DEFAULT_N_CTX,
        on_step: ProgressFn | None = None,
    ) -> dict:
        """Install llama.cpp + the model inside the codespace and start it."""
        if not model_url.startswith(("http://", "https://")):
            return {"ok": False, "error": "model URL must be http:// or https://"}
        tarball = llama_tarball or DEFAULT_LLAMA_TARBALL.format(build=llama_build)
        if not tarball.startswith(("http://", "https://")):
            return {"ok": False, "error": "llama.cpp tarball URL must be http:// or https://"}
        script = _render(
            _BOOTSTRAP,
            WORK_DIR=_Raw(self._work_expr()),
            LLAMA_BUILD=llama_build,
            LLAMA_TARBALL=tarball,
            MODEL_URL=model_url,
            MODEL_ID=os.path.basename(model_id),
            REMOTE_PORT=remote_port,
            N_CTX=n_ctx,
        )
        return await self.remote(codespace, script, on_step=on_step, timeout=BOOTSTRAP_TIMEOUT_SEC)

    # ------------------------------------------------------------------
    # REST for what the CLI does not expose
    # ------------------------------------------------------------------

    async def api(self, path: str, method: str = "GET") -> tuple[int, Any]:
        """`gh api <path>` → (status, json). The CLI has no start and prompts on delete."""
        rc, out = await self._exec("api", "--method", method, path, timeout=API_TIMEOUT_SEC)
        if rc != 0:
            return 1, _tail(out, 5)
        try:
            return 0, self._json(out)
        except ValueError:
            return 0, out.strip()

    async def state_of(self, codespace: str) -> str | None:
        rc, data = await self.api(f"/user/codespaces/{codespace}")
        if rc != 0 or not isinstance(data, dict):
            return None
        state = data.get("state")
        return str(state) if state else None

    async def wake(self, codespace: str, on_step: ProgressFn | None = None) -> dict:
        """Start a stopped codespace over the REST API and wait for `Available`.

        `gh cs ssh` to a stopped codespace hangs for as long as you let it
        (measured: 3 minutes, no output, no error). The API returns immediately
        and the state is pollable, so that is the path used here.
        """
        state = await self.state_of(codespace)
        if state == "Available":
            return {"ok": True, "state": state, "woke": False}
        if on_step is not None:
            on_step(8, f"starting the codespace ({state or 'unknown'})")
        rc, data = await self.api(f"/user/codespaces/{codespace}/start", method="POST")
        if rc != 0:
            return {"ok": False, "error": f"could not start the codespace: {data}"}
        deadline = time.monotonic() + START_TIMEOUT_SEC
        while time.monotonic() < deadline:
            await asyncio.sleep(WAKE_POLL_SEC)
            state = await self.state_of(codespace)
            if state == "Available":
                return {"ok": True, "state": state, "woke": True}
            if on_step is not None:
                on_step(10, f"codespace {state or 'starting'}")
        return {"ok": False, "error": f"codespace did not become available within {START_TIMEOUT_SEC}s"}

    # ------------------------------------------------------------------
    # port forward
    # ------------------------------------------------------------------

    @property
    def endpoint(self) -> str | None:
        return f"http://127.0.0.1:{self.local_port}/v1" if self.local_port else None

    def forward_running(self) -> bool:
        return self._forward is not None and self._forward.returncode is None

    async def served_model(self, port: int | None = None) -> str:
        """The model the server behind the forward is actually serving, or "".

        `up` reports the model it was *asked* for; this is the one on the far end
        of the tunnel. The two differ when a restart silently failed, and that is
        worth reporting: a worker serving the wrong weights answers every turn
        plausibly, and only a benchmark would notice.
        """
        target = self.local_port if port is None else port
        if target is None or not self.forward_running():
            return ""
        try:
            r = await self._http.get(f"http://127.0.0.1:{target}/props", timeout=5)
            r.raise_for_status()
            path = str((r.json() or {}).get("model_path") or "")
        except Exception:
            return ""
        return os.path.basename(path)

    async def start_forward(
        self,
        codespace: str,
        *,
        remote_port: int = DEFAULT_REMOTE_PORT,
        local_port: int | None = None,
    ) -> dict:
        """Tunnel the codespace's llama.cpp port to a free local port.

        `gh cs ports forward <remote>:<local>` — remote first, which is the
        opposite of `ssh -L` and the one ordering mistake worth a comment.
        """
        binary = self.gh
        if binary is None:
            return {"ok": False, "error": "gh CLI not found"}
        await self.stop_forward()
        port = local_port or _free_port()
        proc = await asyncio.create_subprocess_exec(
            binary,
            "cs",
            "ports",
            "forward",
            f"{remote_port}:{port}",
            "-c",
            codespace,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        self._forward = proc
        self.local_port = port
        self.codespace_name = codespace
        self._forward_drain = asyncio.create_task(self._drain(proc))
        ready = await self._wait_forward(port)
        if not ready:
            await self.stop_forward()
            return {
                "ok": False,
                "error": f"the forwarded port never answered on 127.0.0.1:{port}",
            }
        return {"ok": True, "localPort": port, "remotePort": remote_port, "url": f"http://127.0.0.1:{port}/v1"}

    async def _drain(self, proc: asyncio.subprocess.Process) -> None:
        """Keep reading so the child never blocks on a full pipe; keep the log."""
        stream = proc.stdout
        if stream is None:
            return
        try:
            async for raw in stream:
                line = raw.decode("utf-8", "replace").rstrip("\n")
                if line:
                    self._note(f"[forward] {line}")
        except (asyncio.CancelledError, ValueError):
            pass

    async def _wait_forward(self, port: int) -> bool:
        deadline = time.monotonic() + FORWARD_READY_TIMEOUT_SEC
        while time.monotonic() < deadline:
            if not self.forward_running():
                return False
            try:
                r = await self._http.get(f"http://127.0.0.1:{port}/v1/models", timeout=3)
                if r.status_code < 500:
                    return True
            except httpx.HTTPError:
                pass
            await asyncio.sleep(1)
        return False

    async def stop_forward(self) -> None:
        proc, self._forward = self._forward, None
        self.local_port = None
        if proc is not None and proc.returncode is None:
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), timeout=8)
            except TimeoutError:
                proc.kill()
        drain, self._forward_drain = self._forward_drain, None
        if drain is not None:
            drain.cancel()

    # ------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------

    async def ensure(
        self,
        *,
        codespace: str | None = None,
        repo: str = DEFAULT_REPO,
        machine: str = DEFAULT_MACHINE,
        idle_timeout: str = DEFAULT_IDLE_TIMEOUT,
        create: bool = True,
        on_step: ProgressFn | None = None,
    ) -> dict:
        """Return a codespace to use: the named one, ours, or a fresh one.

        Reuse first — `$HOME` persists across stop/start, so the model and the
        runtime are already there and bringing it back costs one API call.
        """
        detected = await self.detect()
        if not detected.get("available") or not detected.get("authenticated"):
            return {"ok": False, "error": detected.get("reason") or "gh is not usable"}
        inventory = await self.list_codespaces()
        found = self.pick(inventory, codespace)
        if found is None and codespace:
            return {"ok": False, "error": f"codespace '{codespace}' was not found in `gh cs list`"}
        if found is None:
            if not create:
                return {"ok": False, "error": "no codespace for this worker — create one first"}
            if on_step is not None:
                on_step(3, f"creating a codespace ({machine}, idle {idle_timeout})")
            rc, out = await self._exec(
                "cs",
                "create",
                "-R",
                repo,
                "-m",
                machine,
                "-d",
                self.display_name,
                "--idle-timeout",
                idle_timeout,
                timeout=CREATE_TIMEOUT_SEC,
            )
            if rc != 0:
                return {"ok": False, "error": f"gh cs create failed: {_tail(out, 6)}"}
            found = self.pick(await self.list_codespaces(), codespace)
            if found is None:
                return {
                    "ok": False,
                    "error": "the codespace was created but did not appear in `gh cs list` yet — retry",
                }
        state = found.get("state")
        if state != "Available":
            woke = await self.wake(str(found.get("name") or ""), on_step=on_step)
            if not woke.get("ok"):
                return {"ok": False, "error": woke.get("error") or "the codespace could not be started"}
            found = {**found, "state": "Available"}
        return {"ok": True, "codespace": found, "created": False}

    async def up(
        self,
        *,
        codespace: str | None = None,
        repo: str = DEFAULT_REPO,
        machine: str = DEFAULT_MACHINE,
        idle_timeout: str = DEFAULT_IDLE_TIMEOUT,
        create: bool = True,
        model_url: str = DEFAULT_MODEL_URL,
        model_id: str = DEFAULT_MODEL_ID,
        llama_build: str = DEFAULT_LLAMA_BUILD,
        llama_tarball: str | None = None,
        remote_port: int = DEFAULT_REMOTE_PORT,
        local_port: int | None = None,
        n_ctx: int = DEFAULT_N_CTX,
        on_step: ProgressFn | None = None,
    ) -> dict:
        """Everything it takes to have a live worker host: ensure → bootstrap → forward."""
        ensured = await self.ensure(
            codespace=codespace,
            repo=repo,
            machine=machine,
            idle_timeout=idle_timeout,
            create=create,
            on_step=on_step,
        )
        if not ensured.get("ok"):
            return ensured
        name = str((ensured["codespace"] or {}).get("name") or "")
        boot = await self.bootstrap(
            name,
            model_url=model_url,
            model_id=model_id,
            llama_build=llama_build,
            llama_tarball=llama_tarball,
            remote_port=remote_port,
            n_ctx=n_ctx,
            on_step=on_step,
        )
        if not boot.get("ok"):
            return {"ok": False, "error": boot.get("error"), "output": _tail(str(boot.get("output") or ""), 20)}
        forward = await self.start_forward(name, remote_port=remote_port, local_port=local_port)
        if not forward.get("ok"):
            return {"ok": False, "error": forward.get("error")}
        requested = os.path.basename(model_id)
        served = await self.served_model(int(forward["localPort"]))
        warning = ctx_warning(n_ctx, model_url=model_url, model_id=model_id)
        if served and served != requested:
            wrong = f"the host is serving {served}, not {requested}"
            warning = f"{warning}; {wrong}" if warning else wrong
        return {
            "ok": True,
            "codespace": ensured["codespace"],
            "endpoint": forward["url"],
            "localPort": forward["localPort"],
            "remotePort": forward["remotePort"],
            "model": requested,
            # Read back through the tunnel: the bootstrap restarts a server whose
            # model does not match, so a difference here means that restart failed
            # and the numbers that come off this host belong to other weights.
            "servedModel": served or None,
            "nCtx": n_ctx,
            "warning": warning,
        }

    async def down(self, *, stop_codespace: bool = True, delete: bool = False) -> dict:
        """Drop the tunnel and, by default, the (billed) codespace behind it."""
        name = self.codespace_name
        await self.stop_forward()
        self.codespace_name = None
        out: dict[str, Any] = {"ok": True, "forwardStopped": True}
        if name is None:
            found = await self.find()
            name = str((found or {}).get("name") or "") or None
        if name and stop_codespace and not delete:
            rc, text = await self._exec("cs", "stop", "-c", name, timeout=API_TIMEOUT_SEC)
            out["codespaceStopped"] = rc == 0
            if rc != 0:
                out["ok"] = False
                out["error"] = f"gh cs stop failed: {_tail(text, 4)}"
        if name and delete:
            rc, data = await self.api(f"/user/codespaces/{name}", method="DELETE")
            out["deleted"] = rc == 0
            if rc != 0:
                out["ok"] = False
                out["error"] = f"delete failed: {data}"
        out["codespace"] = name
        return out

    async def logs(self, lines: int = 120) -> list[str]:
        """Tail the remote llama-server log (the one the bootstrap writes)."""
        found = await self.find()
        if found is None:
            return []
        count = max(1, min(lines, 2000))
        script = (
            "set -u\n"
            "trap 'rc=$?; echo \"OF:EXIT:$rc\"' EXIT\n"
            f"cat {self._work_expr()}/llama-server.log 2>/dev/null | tail -n {count}\n"
        )
        result = await self.remote(str(found.get("name") or ""), script, timeout=60)
        rows = strip_markers(str(result.get("output") or "")).splitlines()
        return [row for row in rows if row.strip()][-lines:]

    def _work_expr(self) -> str:
        """The remote work dir as a shell word — `$HOME`, or a quoted path."""
        if self.remote_work_dir is None:
            return '"$HOME"'
        return shlex.quote(self.remote_work_dir)

    # ------------------------------------------------------------------
    # status
    # ------------------------------------------------------------------

    def presence(self) -> dict:
        """Cheap snapshot block: no `gh` invocation, no network.

        The dashboard polls `/api/runners` every few seconds; shelling out to
        `gh` (worse: `gh cs list`, which is a round trip to GitHub) on every
        poll would make the control plane slower than the thing it controls.
        The live inventory lives behind `GET /api/codespace` instead.
        """
        binary = self.gh
        return {
            "available": binary is not None,
            "path": binary,
            "displayName": self.display_name,
            "running": self.forward_running(),
            "localPort": self.local_port,
            "endpoint": self.endpoint,
        }

    async def status(self, *, fresh: bool = False, ttl: float = 10.0) -> dict:
        """What the dashboard needs. `gh` calls hit the network, so this is cached."""
        now = time.monotonic()
        if not fresh and self._status_cache is not None and now - self._status_cache[0] < ttl:
            return self._status_cache[1]
        detected = await self.detect()
        codespaces: list[dict] = []
        selected: dict | None = None
        if detected.get("available") and detected.get("authenticated"):
            codespaces = await self.list_codespaces()
            selected = self.pick(codespaces)
        out = {
            "gh": detected,
            "codespaces": codespaces,
            "selected": selected,
            "displayName": self.display_name,
            "forward": {
                "running": self.forward_running(),
                "localPort": self.local_port,
                "url": self.endpoint,
                # What the far end says it is serving, not what it was asked for.
                "servedModel": await self.served_model() or None,
            },
            "endpoint": self.endpoint,
        }
        self._status_cache = (now, out)
        return out

    def _note(self, line: str) -> None:
        self.log_lines.append(line)
        del self.log_lines[:-400]

    async def aclose(self) -> None:
        await self.stop_forward()
        if self._owns_http:
            await self._http.aclose()


__all__ = [
    "DEFAULT_DISPLAY_NAME",
    "DEFAULT_IDLE_TIMEOUT",
    "DEFAULT_MACHINE",
    "DEFAULT_MODEL_ID",
    "DEFAULT_MODEL_URL",
    "DEFAULT_N_CTX",
    "DEFAULT_REMOTE_PORT",
    "DEFAULT_REPO",
    "CodespaceRunner",
]
