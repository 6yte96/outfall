"""Codespace worker-host tests — the whole lifecycle against a fake `gh`.

The runner shells out to `gh`, so the only honest way to test it is to put a
`gh` on disk and let it be found. The fake here is a real executable script
that:

* records every invocation, so a test can assert the exact argv — that the
  tunnel is `<remote>:<local>` and not the other way round, that `-m` is passed
  to `create` (without it, `gh` errors out on a machine with no terminal);
* keeps a state file for the codespace inventory, so create / start / stop /
  delete move the world the way GitHub's does;
* **executes the SSH script it is handed**, locally, with `bash`. The bootstrap
  therefore really runs: it finds a runtime, fetches a model over loopback
  HTTP, starts a server, reads its context back, and reports its status in the
  marker the runner parses. Nothing leaves the machine.

Two real-`gh` behaviours are simulated on purpose, because they are the reason
the marker protocol and `wake()` exist:

* the exit code is **always 0**, even when the remote script failed;
* a stopped codespace cannot be entered over `ssh` (that call just hangs), it
  can only be started through the REST API.
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import json
import os
import signal
import socket
import subprocess
import sys
import tarfile
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from outfall.core.router import Outfall
from outfall.core.runners import codespace as codespace_module
from outfall.core.runners.codespace import CodespaceRunner, strip_markers
from outfall.core.runners.manager import RunnerManager
from outfall.gateway.gateway import LlmGateway

# ---------------------------------------------------------------------------
# The fake `gh`
# ---------------------------------------------------------------------------

FAKE_GH = '''#!/usr/bin/env python3
"""A `gh` for tests: records calls, keeps state, can act as the remote host."""
import json
import os
import subprocess
import sys
import time

STATE = os.environ["FAKE_GH_STATE"]
LOG = os.environ["FAKE_GH_LOG"]
HOST = os.environ["FAKE_GH_HOST"]

argv = sys.argv[1:]
with open(LOG, "a", encoding="utf-8") as fh:
    fh.write(json.dumps(argv) + "\\n")


def state():
    with open(STATE, encoding="utf-8") as fh:
        return json.load(fh)


def save(data):
    with open(STATE, "w", encoding="utf-8") as fh:
        json.dump(data, fh)


def emit(text=""):
    sys.stdout.write(str(text) + "\\n")


def after(args, flag):
    return args[args.index(flag) + 1] if flag in args else None


def find(data, name):
    return next((cs for cs in data["codespaces"] if cs["name"] == name), None)


data = state()

if argv[:1] == ["--version"]:
    emit("gh version %s (2026-06-18)" % data.get("version", "2.46.0"))
    sys.exit(0)

if argv[:2] == ["auth", "status"]:
    if data.get("auth_rc", 0) != 0:
        sys.stderr.write("You are not logged into any GitHub hosts.\\n")
    sys.exit(int(data.get("auth_rc", 0)))

if argv[:2] == ["api", "user"]:
    emit(data.get("login", "octocat"))
    sys.exit(0)

if argv[:2] == ["cs", "list"]:
    emit(json.dumps(data["codespaces"]))
    sys.exit(0)

if argv[:2] == ["cs", "create"]:
    if data.get("create_rc", 0) != 0:
        sys.stderr.write("error creating codespace: your account cannot use this machine type\\n")
        sys.exit(int(data["create_rc"]))
    name = data.get("create_name", "outfall-worker-abc123")
    data["codespaces"].append({
        "name": name,
        "displayName": after(argv, "-d") or "codespace",
        "repository": after(argv, "-R") or "",
        "state": "Available",
        "machineName": after(argv, "-m") or "",
        "lastUsedAt": "2026-10-19T00:00:00Z",
    })
    save(data)
    emit("%s created" % name)
    sys.exit(0)

if argv[:2] == ["cs", "stop"]:
    cs = find(data, after(argv, "-c"))
    if cs:
        cs["state"] = "Shutdown"
        save(data)
    emit("codespace stopped")
    sys.exit(0)

if argv[:1] == ["api"]:
    method, path, rest = "GET", "", argv[1:]
    while rest:
        if rest[0] in ("--method", "-X") and len(rest) > 1:
            method, rest = rest[1], rest[2:]
        else:
            path, rest = rest[0], rest[1:]
    name = path.split("/user/codespaces/")[-1].split("/")[0] if "/user/codespaces/" in path else ""
    cs = find(data, name)
    if method == "POST" and path.endswith("/start"):
        if cs is None:
            sys.stderr.write("HTTP 404: Not Found\\n")
            sys.exit(1)
        # The real endpoint returns before the codespace is up; the runner has
        # to poll. One intermediate state is enough to prove that it does.
        cs["state"] = "Starting"
        save(data)
        emit(json.dumps({"state": "Starting"}))
        sys.exit(0)
    if method == "DELETE":
        data["codespaces"] = [c for c in data["codespaces"] if c["name"] != name]
        data.setdefault("deleted", []).append(name)
        save(data)
        emit(json.dumps({}))
        sys.exit(0)
    if cs is None:
        sys.stderr.write("HTTP 404: Not Found\\n")
        sys.exit(1)
    if cs["state"] == "Starting":
        cs["state"] = "Available"
        save(data)
    emit(json.dumps({"state": cs["state"]}))
    sys.exit(0)

if argv[:2] == ["cs", "ssh"]:
    script = sys.stdin.read()
    if not data.get("ssh_exec", True):
        emit("shell closed: exit status 1")
        sys.exit(0)
    env = os.environ.copy()
    # Hermeticity guard: loopback goes direct, anything else fails immediately.
    # Without this, a test that forgets to point a URL at the test host would
    # happily download 2.4 GB of model from the real internet and pass.
    env["http_proxy"] = env["https_proxy"] = "http://127.0.0.1:1"
    env["no_proxy"] = "127.0.0.1,localhost"
    proc = subprocess.run(["bash", "-s"], input=script.encode(), capture_output=True, env=env)
    sys.stdout.write(proc.stdout.decode())
    sys.stderr.write(proc.stderr.decode())
    sys.exit(0)  # the real gh returns 0 even when the remote command failed

if argv[:3] == ["cs", "ports", "forward"]:
    remote, local = argv[3].split(":")
    data.setdefault("forwards", []).append({"remote": int(remote), "local": int(local), "codespace": after(argv, "-c")})
    save(data)
    emit("Forwarding ports: remote %s <=> local %s" % (remote, local))
    sys.stdout.flush()
    if data.get("forward_serves", True):
        os.execv(sys.executable, [sys.executable, HOST, "--kind", "forward", "--port", local, "--remote", remote])
    time.sleep(600)  # a tunnel that never answers
    sys.exit(0)

sys.stderr.write("fake gh: unhandled %s\\n" % " ".join(argv))
sys.exit(1)
'''

HOST_SERVER = '''#!/usr/bin/env python3
"""Three tiny servers in one: a llama-server, a forwarded port, a file host.

`llama` is the default kind, so a copy of this file dropped in as
`llama-server` behaves like the real binary for everything the bootstrap does
(and reports the `-c` it was started with, which is how the context read-back
is tested).
"""
import argparse
import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ap = argparse.ArgumentParser()
ap.add_argument("--kind", default="llama")  # llama | forward | files
ap.add_argument("--port", type=int, required=True)
ap.add_argument("--root", default="")
ap.add_argument("--remote", type=int, default=0)  # what a forward points at
ap.add_argument("-c", "--ctx", type=int, default=4096)
ap.add_argument("-m", "--model", default="")
args, _unknown = ap.parse_known_args()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body, ctype="application/json"):
        raw = body if isinstance(body, bytes) else json.dumps(body, separators=(",", ":")).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        path = self.path.split("?")[0]
        if args.kind == "llama":
            if path == "/health":
                return self._send(200, {"status": "ok"})
            if path == "/props":
                return self._send(
                    200,
                    {
                        # The real llama-server reports the loaded file here — the
                        # field the bootstrap restarts on when it does not match.
                        "model_path": args.model,
                        "default_generation_settings": {"n_ctx": args.ctx, "model": args.model},
                    },
                )
            if path == "/v1/models":
                return self._send(200, {"data": [{"id": "fake-worker"}]})
            return self._send(404, {"error": "not found"})
        if args.kind == "forward":
            # A real `gh cs ports forward` is transparent: every path, not just the
            # ones the runner polls. Proxy to the remote port so a read-back through
            # the tunnel (`/props`) sees the server that is actually there.
            import urllib.request

            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{args.remote}{self.path}", timeout=5) as upstream:
                    return self._send(
                        upstream.status, upstream.read(), upstream.headers.get("Content-Type", "application/json")
                    )
            except Exception:
                return self._send(502, {"error": "nothing answering on the remote port"})
        target = os.path.join(args.root, path.lstrip("/"))
        if os.path.isfile(target):
            with open(target, "rb") as fh:
                return self._send(200, fh.read(), "application/octet-stream")
        return self._send(404, b"nope", "text/plain")


ThreadingHTTPServer(("127.0.0.1", args.port), Handler).serve_forever()
'''


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_port(port: int, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket() as sock:
            sock.settimeout(0.3)
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.05)
    raise AssertionError(f"nothing came up on 127.0.0.1:{port}")


async def _get(url: str, timeout: float = 5.0) -> tuple[int, dict]:
    async with httpx.AsyncClient(timeout=timeout) as client:
        with contextlib.suppress(httpx.HTTPError):
            resp = await client.get(url)
            with contextlib.suppress(ValueError):
                return resp.status_code, resp.json()
            return resp.status_code, {}
    return 0, {}  # nothing is listening any more, which is a result too


def _llama_tarball(host_script: Path) -> bytes:
    """A llama.cpp release tarball: the real one unpacks to `llama-b<build>/`."""
    payload = host_script.read_bytes()
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        info = tarfile.TarInfo("llama-b11724/llama-server")
        info.size = len(payload)
        info.mode = 0o755
        tar.addfile(info, io.BytesIO(payload))
    return buf.getvalue()


def _provision(work: Path, host_script: Path, model_id: str = "phi4-mini.gguf") -> Path:
    """Leave a codespace that has already been bootstrapped: runtime + model."""
    binary = work / "llama.cpp" / "llama-b11724" / "llama-server"
    binary.parent.mkdir(parents=True, exist_ok=True)
    binary.write_bytes(host_script.read_bytes())
    binary.chmod(0o755)
    (work / "models").mkdir(parents=True, exist_ok=True)
    (work / "models" / model_id).write_bytes(b"GGUF" + b"\0" * 64)
    return binary


def _start_llama(
    work: Path,
    port: int,
    ctx: int,
    binary: Path | None = None,
    model_id: str = "phi4-mini.gguf",
) -> subprocess.Popen[bytes]:
    """Start a stand-in llama-server the way an earlier session would have.

    `-m` included: the real one is always started by `run-worker.sh` with the
    model path, and `/props` reports it back, which is how a server left over
    from a *different* model is detected.
    """
    target = binary or (work / "llama.cpp" / "llama-b11724" / "llama-server")
    proc = subprocess.Popen(
        [
            sys.executable,
            str(target),
            "--kind",
            "llama",
            "--port",
            str(port),
            "-c",
            str(ctx),
            "-m",
            str(work / "models" / model_id),
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    _wait_port(port)
    (work / "llama-server.pid").write_text(str(proc.pid))
    return proc


def _kill_pidfile(work: Path) -> None:
    pidfile = work / "llama-server.pid"
    if not pidfile.exists():
        return
    with contextlib.suppress(ValueError), contextlib.suppress(ProcessLookupError, PermissionError):
        os.kill(int(pidfile.read_text().strip()), signal.SIGTERM)


class HostServer:
    """A loopback stand-in for the codespace's disk: serves files to `curl`."""

    def __init__(self, root: Path, host_script: Path, kind: str = "files") -> None:
        self.root = root
        self.host_script = host_script
        self.kind = kind
        self.port = 0
        self.proc: subprocess.Popen[bytes] | None = None

    def write(self, name: str, data: bytes) -> str:
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / name).write_bytes(data)
        return name

    def url(self, name: str) -> str:
        return f"http://127.0.0.1:{self.port}/{name}"

    def __enter__(self) -> HostServer:
        self.port = _free_port()
        self.proc = subprocess.Popen(
            [
                sys.executable,
                str(self.host_script),
                "--kind",
                self.kind,
                "--port",
                str(self.port),
                "--root",
                str(self.root),
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        _wait_port(self.port)
        return self

    def __exit__(self, *exc: object) -> None:
        if self.proc is not None and self.proc.poll() is None:
            self.proc.terminate()
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.proc.wait(timeout=10)


class FakeGh:
    """The written `gh`, plus its state file and call log."""

    def __init__(self, path: Path, state: Path, log: Path, host_script: Path) -> None:
        self.path = path
        self.state_path = state
        self.log_path = log
        self.host_script = host_script

    def state(self) -> dict:
        return json.loads(self.state_path.read_text())

    def patch(self, **values: object) -> None:
        data = self.state()
        for key, value in values.items():
            if key == "add" and isinstance(value, dict):
                data["codespaces"].append(value)
            else:
                data[key] = value
        self.state_path.write_text(json.dumps(data))

    def codespace(
        self, name: str = "outfall-worker-abc123", state: str = "Available", display: str = "outfall-worker"
    ) -> dict:
        return {
            "name": name,
            "displayName": display,
            "repository": "octo/blank",
            "state": state,
            "machineName": "basicLinux32gb",
            "lastUsedAt": "2026-10-19T00:00:00Z",
        }

    def calls(self) -> list[list[str]]:
        rows = [row for row in self.log_path.read_text().splitlines() if row.strip()]
        return [json.loads(row) for row in rows]

    def forwards(self) -> list[dict]:
        return list(self.state().get("forwards") or [])

    def ran(self, *prefix: str) -> list[list[str]]:
        return [call for call in self.calls() if call[: len(prefix)] == list(prefix)]


@pytest.fixture
def fake_gh(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeGh:
    host_script = tmp_path / "host_server.py"
    host_script.write_text(HOST_SERVER)
    gh = tmp_path / "gh"
    gh.write_text(FAKE_GH)
    gh.chmod(0o755)
    state = tmp_path / "gh_state.json"
    state.write_text(json.dumps({"codespaces": []}))
    log = tmp_path / "gh_calls.jsonl"
    log.write_text("")
    monkeypatch.setenv("FAKE_GH_STATE", str(state))
    monkeypatch.setenv("FAKE_GH_LOG", str(log))
    monkeypatch.setenv("FAKE_GH_HOST", str(host_script))
    monkeypatch.setenv("OUTFALL_GH_BIN", str(gh))
    return FakeGh(gh, state, log, host_script)


@pytest.fixture
def work(tmp_path: Path) -> Path:
    """The codespace's `$HOME` for this test, cleaned of any server it started."""
    path = tmp_path / "work"
    path.mkdir(parents=True, exist_ok=True)
    yield path
    _kill_pidfile(path)


@pytest.fixture
def runner(work: Path, fake_gh: FakeGh) -> CodespaceRunner:
    return CodespaceRunner(remote_work_dir=str(work))


# ---------------------------------------------------------------------------
# detection: a machine without `gh`, or without a logged-in one
# ---------------------------------------------------------------------------


async def test_detect_without_gh_is_a_clear_refusal(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OUTFALL_GH_BIN", raising=False)
    monkeypatch.setenv("PATH", str(tmp_path / "empty-bin"))  # nothing on PATH at all
    runner = CodespaceRunner(gh_bin=str(tmp_path / "gone"))
    detected = await runner.detect()
    assert detected["available"] is False
    assert detected["authenticated"] is False
    assert "OUTFALL_GH_BIN" in detected["reason"]
    out = await runner.up()
    assert out["ok"] is False and "gh CLI not found" in out["error"]
    await runner.aclose()


async def test_detect_requires_an_authenticated_gh(fake_gh: FakeGh) -> None:
    fake_gh.patch(auth_rc=1)
    runner = CodespaceRunner()
    detected = await runner.detect()
    assert detected["available"] is True
    assert detected["authenticated"] is False
    assert "gh auth login" in detected["reason"]
    out = await runner.ensure()
    assert out["ok"] is False and "gh auth login" in out["error"]
    await runner.aclose()


async def test_detect_refuses_a_gh_too_old_for_these_flags(fake_gh: FakeGh) -> None:
    fake_gh.patch(version="2.19.9")
    runner = CodespaceRunner()
    detected = await runner.detect()
    assert detected["available"] is False
    assert "too old" in detected["reason"] and "2.20.0" in detected["reason"]
    await runner.aclose()


# ---------------------------------------------------------------------------
# the lifecycle
# ---------------------------------------------------------------------------


async def test_up_provisions_a_codespace_and_points_the_worker_at_it(
    runner: CodespaceRunner, fake_gh: FakeGh, work: Path, tmp_path: Path
) -> None:
    """Create → download → start → forward, for real, all on loopback."""
    remote_port = _free_port()
    with HostServer(tmp_path / "files", fake_gh.host_script) as files:
        files.write("llama.tar.gz", _llama_tarball(fake_gh.host_script))
        files.write("phi4-mini.gguf", b"GGUF" + b"\0" * 64)
        steps: list[tuple[int, str]] = []
        out = await runner.up(
            repo="octo/blank",
            machine="basicLinux32gb",
            idle_timeout="30m",
            model_url=files.url("phi4-mini.gguf"),
            model_id="phi4-mini.gguf",
            llama_tarball=files.url("llama.tar.gz"),
            remote_port=remote_port,
            on_step=lambda pct, detail: steps.append((pct, detail)),
        )
        assert out["ok"] is True, out
        local_port = out["localPort"]
        assert out["endpoint"] == f"http://127.0.0.1:{local_port}/v1"
        # No n_ctx given: the window is the default, so the server is started at 4096.
        assert out["model"] == "phi4-mini.gguf" and out["nCtx"] == codespace_module.PHI4_MINI_WINDOW
        assert "-c 4096" in (work / "run-worker.sh").read_text()

        # The script ran for real: a server is answering inside the "codespace",
        # and the forwarded port is answering here.
        assert (await _get(f"http://127.0.0.1:{remote_port}/health"))[0] == 200
        assert (await _get(f"{out['endpoint']}/models"))[0] == 200

        # The runner saw the script's progress, not just its end.
        assert max(pct for pct, _ in steps) == 100
        assert any("fetching the model" in detail for _, detail in steps)
        assert any("worker host healthy" in detail for _, detail in steps)

        calls = fake_gh.calls()
        created = [
            "cs", "create", "-R", "octo/blank", "-m", "basicLinux32gb",
            "-d", "outfall-worker", "--idle-timeout", "30m",
        ]
        assert created in calls
        assert fake_gh.ran("cs", "ssh")
        # remote:local — the opposite of `ssh -L`, and the one ordering worth pinning
        assert fake_gh.forwards() == [
            {"remote": remote_port, "local": local_port, "codespace": "outfall-worker-abc123"}
        ]

        # Up again: no second codespace, no second download, no restart — the
        # running server keeps its pid and answers the new tunnel.
        pid = (work / "llama-server.pid").read_text().strip()
        steps.clear()
        again = await runner.up(
            model_url=files.url("phi4-mini.gguf"),
            model_id="phi4-mini.gguf",
            llama_tarball=files.url("llama.tar.gz"),
            remote_port=remote_port,
            on_step=lambda pct, detail: steps.append((pct, detail)),
        )
        assert again["ok"] is True, again
        assert len(fake_gh.ran("cs", "create")) == 1
        assert not any("fetching" in detail for _, detail in steps)
        assert not any("starting llama-server" in detail for _, detail in steps)
        assert (work / "llama-server.pid").read_text().strip() == pid
        assert len(fake_gh.forwards()) == 2 and (await _get(f"{again['endpoint']}/models"))[0] == 200
        local_port = again["localPort"]

        down = await runner.down()
        assert down["ok"] is True and down["forwardStopped"] is True and down["codespaceStopped"] is True
        assert fake_gh.state()["codespaces"][0]["state"] == "Shutdown"
        await asyncio.sleep(0.3)
        assert (await _get(f"http://127.0.0.1:{local_port}/models", timeout=1.0))[0] != 200
    await runner.aclose()


async def test_up_restarts_a_server_whose_context_does_not_match(
    runner: CodespaceRunner, fake_gh: FakeGh, work: Path
) -> None:
    """A live server started with the wrong context is not reused.

    It would answer every request, then silently truncate the ones the router's
    context guard had allowed — the failure this whole read-back exists for.
    """
    remote_port = _free_port()
    _provision(work, fake_gh.host_script)
    _start_llama(work, remote_port, ctx=4096)
    steps: list[tuple[int, str]] = []
    out = await runner.up(
        model_url="http://127.0.0.1:1/never-fetched.gguf",
        model_id="phi4-mini.gguf",
        remote_port=remote_port,
        n_ctx=8192,
        on_step=lambda pct, detail: steps.append((pct, detail)),
    )
    assert out["ok"] is True, out
    assert any("context 4096 -> 8192" in detail for _, detail in steps)
    status, props = await _get(f"http://127.0.0.1:{remote_port}/props")
    assert status == 200
    assert props["default_generation_settings"]["n_ctx"] == 8192
    await runner.down(stop_codespace=False)
    await runner.aclose()


async def test_up_restarts_a_server_serving_a_different_model(
    runner: CodespaceRunner, fake_gh: FakeGh, work: Path, tmp_path: Path
) -> None:
    """A live server serving *another* model is not reused either.

    `up` with a new modelUrl downloads the new GGUF and finds a healthy server:
    the one started with the old weights. Without reading the running model back,
    it reported the new name and forwarded to the old — every turn answered by the
    previous model, which is a benchmark that lies about which weights it
    measured.
    """
    remote_port = _free_port()
    _provision(work, fake_gh.host_script)  # the workspace already holds phi4-mini.gguf
    _start_llama(work, remote_port, ctx=4096)
    with HostServer(tmp_path / "files", fake_gh.host_script) as files:
        files.write("tuned.gguf", b"GGUF" + b"\0" * 64)
        steps: list[tuple[int, str]] = []
        out = await runner.up(
            model_url=files.url("tuned.gguf"),
            model_id="outfall-worker-Q4_K_M.gguf",
            remote_port=remote_port,
            on_step=lambda pct, detail: steps.append((pct, detail)),
        )
        assert out["ok"] is True, out
        assert any("model phi4-mini.gguf -> outfall-worker-Q4_K_M.gguf" in detail for _, detail in steps), steps
        status, props = await _get(f"http://127.0.0.1:{remote_port}/props")
        assert status == 200
        assert props["model_path"].endswith("outfall-worker-Q4_K_M.gguf")
        # And through the tunnel: `up` reports what is answering, not what it asked for.
        assert out["servedModel"] == "outfall-worker-Q4_K_M.gguf"
        assert out["model"] == "outfall-worker-Q4_K_M.gguf"
    await runner.down(stop_codespace=False)
    await runner.aclose()


async def test_served_model_says_nothing_without_a_forward(runner: CodespaceRunner) -> None:
    """No tunnel, no claim — the read-back stays empty rather than guessing."""
    assert await runner.served_model() == ""


def test_the_default_context_is_the_models_window_and_the_cliff_is_announced() -> None:
    """n_ctx 4096 is a measurement, not a budget.

    Above phi-4-mini's original window llama.cpp switches the model to its
    long-rope factors and the stock model answers in prose (measured: 4096 →
    the canonical call 15/15, 4097 → prose 0/3). A worker host whose calls
    quietly stop being calls is worse than one with a smaller context — and
    bumping nCtx is a one-field decision with an otherwise invisible cost, so
    the warning rides in the task the dashboard already shows.
    """
    assert codespace_module.DEFAULT_N_CTX == codespace_module.PHI4_MINI_WINDOW == 4096
    assert codespace_module.ctx_warning(4096) is None
    assert codespace_module.ctx_warning(2048) is None
    warning = codespace_module.ctx_warning(8192)
    assert warning is not None and "4096" in warning and "long-rope" in warning
    # A different model is a different measurement — this one does not apply.
    assert codespace_module.ctx_warning(8192, model_url="http://127.0.0.1:1/x.gguf", model_id="x.gguf") is None
    assert codespace_module.ctx_warning(8192, model_id="elsewhere.gguf") is None


async def test_a_failed_bootstrap_is_reported_even_though_gh_exits_zero(
    runner: CodespaceRunner, fake_gh: FakeGh, tmp_path: Path
) -> None:
    """`gh cs ssh` reports success for a script that failed; the marker does not."""
    with HostServer(tmp_path / "files", fake_gh.host_script) as files:
        out = await runner.up(
            model_url=files.url("model-that-is-not-there.gguf"),  # 404 → curl -f exits 22
            llama_tarball=files.url("llama-that-is-not-there.tar.gz"),
            remote_port=_free_port(),
            n_ctx=4096,
        )
    assert out["ok"] is False
    # The status is the marker's (22 = curl's "HTTP 404"), not gh's (0).
    assert "exited 22" in out["error"]
    assert "404" in out["output"] or "error" in out["output"].lower()
    # And what the dashboard shows is the script's own words, not our envelope.
    assert "OF:" not in strip_markers(out["output"])
    assert fake_gh.ran("cs", "ssh")  # it really tried, and gh said the process exited 0
    await runner.aclose()


async def test_a_stopped_codespace_is_woken_over_the_rest_api(
    fake_gh: FakeGh, work: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`gh cs ssh` to a stopped codespace hangs forever, so we do not call it.

    Measured against the real CLI: 3 minutes, no output, exit 0. The REST API
    says what is going on and the state is pollable, so the runner starts the
    codespace first and only then opens a shell.
    """
    monkeypatch.setattr(codespace_module, "WAKE_POLL_SEC", 0.05)
    fake_gh.patch(add=fake_gh.codespace(state="Shutdown"))
    runner = CodespaceRunner(remote_work_dir=str(work))
    steps: list[tuple[int, str]] = []
    out = await runner.ensure(on_step=lambda pct, detail: steps.append((pct, detail)))
    assert out["ok"] is True, out
    assert out["codespace"]["state"] == "Available"
    assert any("starting the codespace (Shutdown)" in detail for _, detail in steps)
    assert fake_gh.ran("api", "--method", "POST", "/user/codespaces/outfall-worker-abc123/start")
    assert not fake_gh.ran("cs", "ssh")
    assert not fake_gh.ran("cs", "create")
    await runner.aclose()


async def test_logs_read_the_remote_server_log(runner: CodespaceRunner, fake_gh: FakeGh, work: Path) -> None:
    fake_gh.patch(add=fake_gh.codespace())
    (work / "llama-server.log").write_text(
        "llama_model_loader: loaded meta data\nmain: server is listening on 127.0.0.1\n"
    )
    lines = await runner.logs(20)
    assert lines == ["llama_model_loader: loaded meta data", "main: server is listening on 127.0.0.1"]  # no markers
    await runner.aclose()


# ---------------------------------------------------------------------------
# the manager and the control-plane endpoints
# ---------------------------------------------------------------------------


async def _router(tmp_path: Path) -> Outfall:
    cfg = {
        "knowledge": {"dir": str(tmp_path / "k"), "topK": 3, "maxNotes": 10, "stalenessDays": 30},
        "privacy": {"enabled": True, "mode": "redact", "blockOnCritical": True},
    }
    path = tmp_path / "config.json"
    path.write_text(json.dumps(cfg))
    return await Outfall.init(str(path))


async def test_manager_up_points_the_worker_at_the_codespace(
    fake_gh: FakeGh, work: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OUTFALL_CODESPACE_HOME", str(work))
    monkeypatch.setenv("OUTFALL_TASKS_PATH", str(tmp_path / "tasks.json"))
    router = await _router(tmp_path)
    manager = RunnerManager(router)
    remote_port = _free_port()  # inside the codespace; here it keeps the stand-in off 8080
    try:
        files = HostServer(tmp_path / "files", fake_gh.host_script)
        with files:
            files.write("llama.tar.gz", _llama_tarball(fake_gh.host_script))
            files.write("phi4-mini.gguf", b"GGUF" + b"\0" * 64)
            out = await manager.codespace_up(
                {
                    "modelUrl": files.url("phi4-mini.gguf"),
                    "modelId": "phi4-mini.gguf",
                    "llamaBuild": "b11724",
                    "llamaTarball": files.url("llama.tar.gz"),
                    "remotePort": remote_port,
                    "nCtx": 4096,
                }
            )
        assert out["ok"] is True, out
        # Tripwire: the runtime came from the loopback host, not from GitHub.
        # (Getting this wrong means a test that downloads 100 MB of llama.cpp.)
        installed = work / "llama.cpp" / "llama-b11724" / "llama-server"
        assert installed.read_bytes() == fake_gh.host_script.read_bytes()
        # The patch is what makes it the worker — and it lands only after the
        # forwarded port answers.
        assert router.local is not None
        assert router.config.local is not None
        assert router.config.local.provider == "completions"
        assert router.config.local.base_url == out["endpoint"]
        assert router.config.local.n_ctx == 4096
        assert router.config.local.model_path == "phi4-mini.gguf"

        task = manager.tasks["codespace"]
        assert task["status"] == "up" and task["done"] is True and task["pct"] == 100
        snapshot = await manager.snapshot_async()
        assert snapshot["codespace"]["running"] is True
        assert snapshot["codespace"]["endpoint"] == out["endpoint"]

        down = await manager.codespace_down({})
        assert down["ok"] is True and down["codespaceStopped"] is True
        assert manager.tasks["codespace"]["done"] is True
    finally:
        await manager.aclose()


async def test_manager_puts_the_context_warning_in_the_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A one-field decision with an invisible cost has to reach the dashboard."""
    monkeypatch.setenv("OUTFALL_TASKS_PATH", str(tmp_path / "tasks.json"))
    router = await _router(tmp_path)
    manager = RunnerManager(router)

    async def fake_up(**kwargs: object) -> dict:
        return {
            "ok": True,
            "endpoint": "http://127.0.0.1:1/v1",
            "model": "phi4-mini-Q4_K_M.gguf",
            "nCtx": 8192,
            "warning": codespace_module.ctx_warning(8192),
        }

    try:
        monkeypatch.setattr(manager.codespace, "up", fake_up)
        out = await manager.codespace_up({"nCtx": 8192})
        assert out["ok"] is True
        detail = manager.tasks["codespace"]["detail"]
        assert detail.startswith("http://127.0.0.1:1/v1") and "long-rope" in detail
    finally:
        await manager.aclose()


async def test_manager_reports_a_bootstrap_failure_in_the_ledger(
    fake_gh: FakeGh, work: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failed `up` must be legible from the dashboard, not just from a log."""
    monkeypatch.setenv("OUTFALL_CODESPACE_HOME", str(work))
    monkeypatch.setenv("OUTFALL_TASKS_PATH", str(tmp_path / "tasks.json"))
    router = await _router(tmp_path)
    manager = RunnerManager(router)
    try:
        fake_gh.patch(create_rc=1)
        out = await manager.codespace_up({})
        assert out["ok"] is False
        assert "gh cs create failed" in out["error"] and "machine type" in out["error"]
        task = manager.tasks["codespace"]
        assert task["status"] == "error" and task["done"] is True and task["pct"] == 0
        assert "gh cs create failed" in task["detail"]
        assert manager.codespace.forward_running() is False
    finally:
        await manager.aclose()


def _gateway(router: Outfall, **kw: object) -> LlmGateway:
    gw = LlmGateway(router, port=0, auth_token="t", **kw)  # type: ignore[arg-type]
    return gw


def test_codespace_endpoints(fake_gh: FakeGh, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OUTFALL_TASKS_PATH", str(tmp_path / "tasks.json"))
    monkeypatch.setenv("OUTFALL_CODESPACE_HOME", str(tmp_path / "work"))
    router = asyncio.run(_router(tmp_path))
    gw = _gateway(router)
    with TestClient(gw.app) as client:
        h = {"Authorization": "Bearer t"}
        body = client.get("/api/codespace", headers=h).json()
        assert body["gh"]["authenticated"] is True and body["gh"]["login"] == "octocat"
        assert body["selected"] is None and body["readOnly"] is False

        # Reject rather than drop: a misspelled field would otherwise mean a
        # codespace that never matches the one the user meant.
        assert client.post("/api/codespace/up", json={"modelURL": "x"}, headers=h).status_code == 400
        assert client.post("/api/codespace/up", json={"modelUrl": "ftp://host/m.gguf"}, headers=h).status_code == 400
        assert client.post("/api/codespace/up", json={"nCtx": "many"}, headers=h).status_code == 400
        assert client.post("/api/codespace/up", json={"create": "yes"}, headers=h).status_code == 400
        assert client.post("/api/codespace/down", json={"nope": True}, headers=h).status_code == 400
        assert client.post("/api/codespace/down", json={"delete": "yes"}, headers=h).status_code == 400

        # Deleting the codespace is the one irreversible thing here.
        fake_gh.patch(add=fake_gh.codespace(name="outfall-worker-abc123"))
        assert client.post("/api/codespace/down", json={"delete": True}, headers=h).status_code == 409
        ok = client.post(
            "/api/codespace/down",
            json={"delete": True, "stop": False},
            headers={**h, "x-confirm-danger": "true"},
        )
        assert ok.status_code == 200 and ok.json()["deleted"] is True
        assert fake_gh.state()["deleted"] == ["outfall-worker-abc123"]

        # `up` is a task: the request returns as soon as the work is queued.
        # Nothing to reuse and `create: false` → the failure is quick, and the
        # ledger is where the dashboard finds it.
        queued = client.post(
            "/api/codespace/up",
            json={
                "create": False,
                "modelUrl": f"http://127.0.0.1:{_free_port()}/never.gguf",
                "remotePort": _free_port(),
            },
            headers=h,
        )
        assert queued.status_code == 200 and queued.json() == {"ok": True, "task": "codespace"}
        task = None
        for _ in range(200):
            task = client.get("/api/runners", headers=h).json()["tasks"].get("codespace")
            if task and task["done"]:
                break
            time.sleep(0.05)
        assert task is not None and task["done"] is True, task
        assert task["status"] == "error" and "no codespace for this worker" in task["detail"]

        log = client.get("/api/codespace/log", headers=h)
        assert log.status_code == 200 and set(log.json()) == {"lines", "runnerLog"}
    # Only the codespace runner is closed here: the rest of the manager's
    # clients were first used inside TestClient's loop, which is gone by now
    # (the same reason the other runner tests use a stub manager).
    asyncio.run(gw.runners.codespace.aclose())
    asyncio.run(gw.router.stop())


def test_codespace_endpoints_are_read_only_when_the_gateway_is(
    fake_gh: FakeGh, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OUTFALL_TASKS_PATH", str(tmp_path / "tasks.json"))
    router = asyncio.run(_router(tmp_path))
    gw = _gateway(router, read_only=True)
    with TestClient(gw.app) as client:
        h = {"Authorization": "Bearer t"}
        assert client.get("/api/codespace", headers=h).status_code == 200
        assert client.get("/api/codespace", headers=h).json()["readOnly"] is True
        assert client.post("/api/codespace/up", json={}, headers=h).status_code == 403
        assert client.post("/api/codespace/down", json={}, headers=h).status_code == 403
        assert client.get("/api/codespace/log", headers=h).status_code == 200
    # Only the codespace runner is closed here: the rest of the manager's
    # clients were first used inside TestClient's loop, which is gone by now
    # (the same reason the other runner tests use a stub manager).
    asyncio.run(gw.runners.codespace.aclose())
    asyncio.run(gw.router.stop())
