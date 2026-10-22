"""Runner manager — the control plane between the dashboard and the runners.

Owns the three runner drivers, the hardware probe, the task ledger (pull /
download / convert), and the smart-launch resolution: a model pick decides the
runner (ollama library → ollama daemon; GGUF → llama.cpp server) and the
hardware probe decides the flags (GPU → full offload, CPU → conservative ctx).
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from typing import Any

import httpx

from outfall.core.router import Outfall
from outfall.core.runners import llama_release
from outfall.core.runners.codespace import DEFAULT_N_CTX, CodespaceRunner, strip_markers
from outfall.core.runners.hardware import default_n_ctx, default_n_gpu_layers, probe_async
from outfall.core.runners.llamacpp import LlamaCppRunner
from outfall.core.runners.ollama import DEFAULT_URL, OllamaRunner
from outfall.core.runners.unsloth import UnslothRunner
from outfall.core.secure_io import write_private

DEFAULT_MODELS_DIR = "~/.outfall/models"


def _fmt_gb(size_bytes: int) -> str:
    return f"{size_bytes / (1024**3):.1f} GB" if size_bytes else ""


class RunnerManager:
    def __init__(
        self,
        router: Outfall,
        ollama_url: str | None = None,
        models_dir: str | None = None,
        llamacpp_bin: str | None = None,
        state_path: str | None = None,
    ) -> None:
        self.router = router
        self.ollama = OllamaRunner(ollama_url or os.environ.get("OUTFALL_OLLAMA_URL") or DEFAULT_URL)
        self.llamacpp = LlamaCppRunner(
            models_dir or os.environ.get("OUTFALL_MODELS_DIR") or DEFAULT_MODELS_DIR,
            llamacpp_bin or os.environ.get("OUTFALL_LLAMACPP_BIN"),
        )
        self.unsloth = UnslothRunner(models_dir or os.environ.get("OUTFALL_MODELS_DIR") or DEFAULT_MODELS_DIR)
        # The fourth runner is not local: a GitHub Codespace reached through the
        # `gh` CLI. It is a *host* for the same llama.cpp server, so it plugs in
        # at `config.local` like the others. Environment: OUTFALL_GH_BIN,
        # OUTFALL_CODESPACE_NAME (display name), OUTFALL_CODESPACE_HOME (remote
        # work dir). No env → the real `gh` on PATH and `$HOME` in the codespace.
        self.codespace = CodespaceRunner()
        # Task-ledger persistence is opt-in: the gateway passes the state path
        # in production (a restart must not silently vaporise a multi-GB
        # download), while test constructions stay entirely in-memory.
        self._tasks_path = os.path.expanduser(state_path) if state_path else None
        self.tasks: dict[str, dict] = {}
        self._load_tasks()
        self._probe_client: httpx.AsyncClient | None = None

    def _load_tasks(self) -> None:
        """Restore the ledger; mark anything still open as interrupted.

        Only in-flight tasks are ever persisted — those are the ones a restart
        can strand. Anything open at boot becomes `interrupted` instead of
        silently vanishing, so the dashboard can say what happened.
        """
        if not self._tasks_path:
            return
        try:
            with open(self._tasks_path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return
        if not isinstance(data, dict):
            return
        for key, task in data.items():
            if isinstance(task, dict):
                self.tasks[str(key)] = {**task, "key": str(key)}
        changed = False
        for task in self.tasks.values():
            if not task.get("done"):
                task["status"] = "interrupted"
                task["done"] = True
                note = "gateway restarted mid-task"
                detail = str(task.get("detail") or "")
                task["detail"] = f"{detail} — {note}" if detail else note
                changed = True
        if changed:
            self._save_tasks()

    def _save_tasks(self) -> None:
        if not self._tasks_path:
            return
        try:
            active = {k: t for k, t in self.tasks.items() if not t.get("done")}
            write_private(self._tasks_path, json.dumps(active))
        except OSError:
            pass  # ledger persistence must never break the operation itself

    def _probe(self) -> httpx.AsyncClient:
        if self._probe_client is None:
            self._probe_client = httpx.AsyncClient(timeout=2.5, follow_redirects=True)
        return self._probe_client

    # ------------------------------------------------------------------
    # task ledger
    # ------------------------------------------------------------------

    def _task(
        self,
        key: str,
        pct: int,
        status: str,
        detail: str = "",
        done: bool = False,
    ) -> None:
        self.tasks[key] = {"key": key, "pct": pct, "status": status, "detail": detail, "done": done}
        self._save_tasks()

    def _prune_tasks(self) -> None:
        done_keys = [k for k, t in self.tasks.items() if t.get("done")]
        for k in done_keys[:-10]:
            del self.tasks[k]
        self._save_tasks()

    # ------------------------------------------------------------------
    # live worker status
    # ------------------------------------------------------------------

    async def _worker_alive(self) -> bool:
        """Live liveness probe for the current worker — config presence is
        not reality: a managed llama-server can die, an endpoint can vanish,
        an ollama daemon can stop. The snapshot's `worker.status` mirrors
        what this probe reports on every poll."""
        if self.router.local is None:
            return False
        cfg = self.router.config.local
        if cfg is None or cfg.provider == "node-llama-cpp":
            return True  # in-process engine — cannot die independently
        if cfg.provider == "ollama":
            return await self.ollama.is_up()
        base = (cfg.base_url or "").rstrip("/")
        if not base:
            return False
        try:
            r = await self._probe().get(f"{base}/models")
            return r.status_code < 500
        except Exception:
            return False

    # ------------------------------------------------------------------
    # snapshot
    # ------------------------------------------------------------------

    async def snapshot_async(self) -> dict:
        """Full control-plane snapshot. Async → runner health checks are live
        but cached (ollama 3s, hardware probe computed lazily below)."""
        hw = await probe_async()
        ollama_up = await self.ollama.is_up()
        ollama_models = await self.ollama.list_models() if ollama_up else []
        gguf_models = self.llamacpp.list_models()
        unsloth_ok = await self.unsloth.available_async()

        # `running` alone is not enough to trust the worker. A daemon can answer
        # /api/version in milliseconds and then take minutes on /api/chat, and
        # the dashboard would show a healthy green dot the whole time. Probe
        # latency is what distinguishes "up" from "up and actually usable".
        ollama_probe = await self.ollama.probe() if ollama_up else {"up": False}
        loaded = await self.ollama.ps() if ollama_up else []

        runners = [
            {
                "id": "ollama",
                "name": "ollama",
                "available": True,
                "running": ollama_up,
                "binary": self.ollama.binary,
                "endpoint": self.ollama.base_url,
                "detected": ollama_up or self.ollama.binary is not None,
                "modelCount": len(ollama_models),
                "latencyMs": ollama_probe.get("latencyMs"),
                "version": ollama_probe.get("version", ""),
                # Set when the socket answers but something is wrong. Surfaced
                # verbatim in the UI instead of being swallowed.
                "probeError": ollama_probe.get("error"),
                "loaded": loaded,
            },
            {
                "id": "llama.cpp",
                "name": "llama.cpp",
                "available": self.llamacpp.binary is not None,
                "running": self.llamacpp.running(),
                "binary": self.llamacpp.binary,
                "endpoint": self.llamacpp.server_url() or "127.0.0.1 (not running)",
                "detected": self.llamacpp.binary is not None,
                "modelCount": len(gguf_models),
            },
            {
                "id": "unsloth",
                "name": "unsloth",
                "available": unsloth_ok,
                "running": False,
                "binary": self.unsloth.python,
                "endpoint": None,
                "detected": unsloth_ok,
                "modelCount": 0,
                "installHint": self.unsloth.install_hint() if not unsloth_ok else [],
            },
        ]

        models = [*ollama_models, *gguf_models]
        for m in models:
            m["size"] = _fmt_gb(int(m.get("sizeBytes") or 0))

        local = self.router.config.local
        phase = "not-loaded"
        if self.router.local is not None:
            phase = self.router.local.stats().status  # ready | loading | error
        alive = await self._worker_alive()
        if self.router.local is None:
            status = "not-loaded"
        elif not alive:
            status = "down"
        elif phase == "loading":
            status = "loading"
        elif phase == "error":
            status = "error"
        else:
            status = "loaded"
        worker = {
            "provider": local.provider,
            "modelPath": local.model_path,
            "nCtx": local.n_ctx,
            "nGpuLayers": local.n_gpu_layers,
            "baseUrl": local.base_url,
            "activeModel": self.router.local.model_id if self.router.local else None,
            "status": status,
            "alive": alive,
            "phase": phase,
        }
        self._prune_tasks()
        return {
            "hardware": hw.to_dict(),
            "runners": runners,
            "models": models,
            "tasks": self.tasks,
            "worker": worker,
            "codespace": self.codespace.presence(),
            "modelsDir": os.path.expanduser(self.llamacpp.models_dir),
        }

    # ------------------------------------------------------------------
    # smart launch
    # ------------------------------------------------------------------

    def _resolve_runner(self, model_id: str, runner_hint: str | None) -> str:
        """One runner: llama.cpp (docs/ROADMAP.md §0.1).

        A retired hint is returned verbatim rather than coerced, so `launch`
        can say which host was asked for and why it is gone. Silently
        redirecting it would start a llama-server for a request that meant
        something else.
        """
        hint = (runner_hint or "auto").lower()
        if hint in ("ollama", "node-llama-cpp"):
            return hint
        return "llama.cpp"

    async def _launch_llamacpp(self, model: str, n_ctx: int, n_gpu_layers: int) -> dict:
        m = self.llamacpp.find_model(model)
        if m is None:
            return {"ok": False, "error": f"model '{model}' not found in {self.llamacpp.models_dir}"}
        if self.llamacpp.binary is None:
            return {
                "ok": False,
                "error": (
                    "no llama-server binary — install llama.cpp (brew/winget), set "
                    "OUTFALL_LLAMACPP_BIN, or run `outfall init` to fetch the pinned build"
                ),
            }
        port = self.llamacpp.free_port()
        started = await self.llamacpp.start(str(m.get("path", "")), port=port, n_ctx=n_ctx, n_gpu_layers=n_gpu_layers)
        if not started:
            # The runner knows why; "failed to start" is not something a user
            # can act on, and this path now includes a server that answered
            # /health but could not produce a token.
            return {
                "ok": False,
                "error": self.llamacpp.last_error or "llama-server failed to start",
            }
        base_url = f"http://127.0.0.1:{port}/v1"
        # "completions", not "openai": llama-server's chat endpoint applies its
        # own template to the tools block and the worker answers with prose
        # (docs/WORKER-CONTRACT.md §3). Outfall renders and parses instead.
        patch = {
            "local": {
                "provider": "completions",
                "modelPath": str(m["id"]),
                "nCtx": n_ctx,
                "nGpuLayers": n_gpu_layers,
                "baseUrl": base_url,
            }
        }
        await self.router.apply_config(patch)
        return {
            "ok": True,
            "runner": "llama.cpp",
            "worker": self.router.local.model_id if self.router.local else None,
            "endpoint": base_url,
            "error": None if self.router.local else "worker failed to load — see server logs",
        }

    async def launch(
        self,
        model_id: str,
        runner_hint: str | None = None,
        n_ctx: int | None = None,
        n_gpu_layers: int | None = None,
    ) -> dict:
        hw = await probe_async()
        runner = self._resolve_runner(model_id, runner_hint)
        ctx = n_ctx or default_n_ctx(hw)
        layers = n_gpu_layers if n_gpu_layers is not None else default_n_gpu_layers(hw)
        if runner != "llama.cpp":
            return {
                "ok": False,
                "error": (
                    f"runner {runner!r} is no longer a worker host: it applies its own chat "
                    "template, which stops the worker emitting tool calls "
                    "(docs/WORKER-CONTRACT.md \u00a73). Launch a GGUF on llama.cpp instead."
                ),
            }
        if ":" in model_id and not model_id.lower().endswith(".gguf"):
            return {
                "ok": False,
                "error": (
                    f"{model_id!r} looks like an Ollama tag, not a GGUF file. The worker runs "
                    "on llama.cpp: download the GGUF (POST /api/models/download) and launch "
                    "that file."
                ),
            }
        return await self._launch_llamacpp(model_id, ctx, layers)

    async def acquire_runtime(
        self,
        params: dict | None = None,
        on_progress: Callable[[int, str], None] | None = None,
    ) -> dict:
        """Get a `llama-server` this machine can run, and adopt it.

        Owned by the manager rather than the runner because it is a control
        plane action with a task ledger entry: the download is ~100 MB and the
        dashboard renders its progress like any other long operation.
        """
        opts = params or {}
        accelerator = opts.get("accelerator")
        build = str(opts.get("build") or llama_release.PINNED_BUILD)
        allow_download = opts.get("download", True) is not False

        key = f"runtime::{build}"
        self._task(key, 0, "queued", f"llama.cpp {build}")

        def step(pct: int, detail: str) -> None:
            self._task(key, pct, "downloading", detail)
            if on_progress is not None:
                on_progress(pct, detail)

        hw = await probe_async()
        target = llama_release.detect_target(gpu=hw.gpu, gpu_name=hw.gpu_name)
        result = await llama_release.acquire(
            target,
            build=build,
            accelerator=accelerator if isinstance(accelerator, str) else None,
            allow_download=allow_download,
            on_progress=step,
        )
        if result.ok and result.binary:
            self.llamacpp.use_binary(result.binary)
            self._task(key, 100, "done", f"{result.source}: {result.binary}")
        else:
            self._task(key, 100, "error", result.reason or "acquisition failed")

        out = result.to_dict()
        out["target"] = target.describe()
        return out

    async def stop(self) -> dict:
        was = self.llamacpp.running()
        await self.llamacpp.stop()
        # A codespace worker is stopped by the same button: its tunnel is the
        # only local state, and leaving an ssh forward to a server nobody is
        # using is how "it says loaded but every turn times out" starts.
        tunnel = self.codespace.forward_running()
        if tunnel:
            await self.codespace.stop_forward()
        return {
            "ok": True,
            "runnerStopped": was or tunnel,
            "codespaceTunnelStopped": tunnel,
            "worker": self.router.local.model_id if self.router.local else None,
            "note": "the worker stays pointed at the stopped endpoint until the next launch",
        }

    # ------------------------------------------------------------------
    # codespace worker host (gh-authenticated, anywhere)
    # ------------------------------------------------------------------

    async def codespace_status(self, *, fresh: bool = False) -> dict:
        return await self.codespace.status(fresh=fresh)

    async def codespace_up(self, params: dict | None = None) -> dict:
        """Bring a codespace worker host up, then point the worker at it.

        Minutes, not seconds (a cold codespace is provisioned, then measured in
        GB of model), so the caller runs this as a task and watches the ledger.
        The config patch is deliberately last: a half-built host must never
        become the live worker.
        """
        p = params or {}

        def text(key: str, default: str | None = None) -> str | None:
            value = p.get(key)
            return value.strip() if isinstance(value, str) and value.strip() else default

        def number(key: str) -> int | None:
            value = p.get(key)
            return value if isinstance(value, int) and value > 0 else None

        self._task("codespace", 1, "starting", "checking gh")

        def on_step(pct: int, detail: str) -> None:
            self._task("codespace", pct, "starting", detail)

        n_ctx = number("nCtx")
        request: dict[str, Any] = {"create": bool(p.get("create", True)), "on_step": on_step}
        for key, value in (
            ("codespace", text("codespace")),
            ("repo", text("repo")),
            ("machine", text("machine")),
            ("idle_timeout", text("idleTimeout")),
            ("model_url", text("modelUrl")),
            ("model_id", text("modelId")),
            ("llama_build", text("llamaBuild")),
            ("llama_tarball", text("llamaTarball")),
            ("remote_port", number("remotePort")),
            ("local_port", number("localPort")),
        ):
            if value is not None:
                request[key] = value
        if n_ctx is not None:
            request["n_ctx"] = n_ctx

        try:
            out = await self.codespace.up(**request)
        except Exception as err:  # noqa: BLE001 — this runs as a task; a crash must land in the ledger
            detail = f"{type(err).__name__}: {err}"
            self._task("codespace", 0, "error", detail, done=True)
            return {"ok": False, "error": detail}
        if not out.get("ok"):
            detail = str(out.get("error") or "the codespace worker host did not come up")
            tail = [row for row in strip_markers(str(out.get("output") or "")).splitlines() if row.strip()][-12:]
            if tail:
                detail = f"{detail} — " + "\n".join(tail)
            self._task("codespace", 0, "error", detail, done=True)
            return {"ok": False, "error": detail}

        ctx = out.get("nCtx")
        if not isinstance(ctx, int) or ctx <= 0:  # `up` always reports one; this keeps the patch valid anyway
            ctx = DEFAULT_N_CTX
        patch = {
            "local": {
                "provider": "completions",
                "modelPath": out.get("model"),
                "nCtx": ctx,
                "nGpuLayers": 0,
                "baseUrl": out.get("endpoint"),
                "apiKey": None,
            }
        }
        await self.router.apply_config(patch)
        detail = str(out.get("endpoint") or "")
        warning = out.get("warning")
        if isinstance(warning, str) and warning:
            detail = f"{detail} — {warning}"
        self._task("codespace", 100, "up", detail, done=True)
        return {
            "ok": True,
            "runner": "codespace",
            "endpoint": out.get("endpoint"),
            "codespace": out.get("codespace"),
            "worker": self.router.local.model_id if self.router.local else None,
            "error": None if self.router.local else "worker failed to load — see server logs",
        }

    async def codespace_down(self, params: dict | None = None) -> dict:
        """Drop the tunnel and, by default, stop the codespace (that is what
        costs money). Deleting is the only irreversible option and is confirmed
        by the caller before it gets here."""
        p = params or {}
        out = await self.codespace.down(
            stop_codespace=bool(p.get("stop", True)),
            delete=bool(p.get("delete", False)),
        )
        return {
            **out,
            "worker": self.router.local.model_id if self.router.local else None,
            "note": "the worker config still points at the codespace endpoint — `up` again, or launch another runner",
        }

    async def codespace_logs(self, lines: int = 120) -> dict:
        """The remote llama-server log, plus the runner's own local trace.

        The runner trace is where `gh` failures land: it is the only place that
        shows *which* command was run when the remote side went quiet.
        """
        remote = await self.codespace.logs(lines)
        return {"lines": remote, "runnerLog": self.codespace.log_lines[-lines:]}

    async def boot(self, runner: str) -> dict:
        if runner == "ollama":
            started = await self.ollama.start_daemon()
            if not started:
                return {"ok": False, "error": "ollama is not running and the binary was not found"}
            return {"ok": True, "runner": "ollama", "endpoint": self.ollama.base_url}
        if runner == "llama.cpp":
            if self.llamacpp.binary is None:
                return {"ok": False, "error": "llama-server binary not found"}
            return {"ok": True, "runner": "llama.cpp", "binary": self.llamacpp.binary}
        return {"ok": False, "error": f"unknown runner '{runner}'"}

    async def daemon(self, runner: str, action: str) -> dict:
        """Full lifecycle control over a runner daemon: boot / stop / restart.

        `stop` is deliberately a *daemon* kill rather than a model unload.
        Ollama has no unload call, and a daemon that answers /api/version while
        inference hangs — which is what loading a model larger than RAM looks
        like — has no other recovery. So this is the reset button, and it is the
        only operation here the UI must confirm.
        """
        if runner != "ollama":
            return {"ok": False, "error": f"runner '{runner}' has no managed daemon"}
        if action == "boot":
            return await self.boot(runner)
        if action == "stop":
            return await self.ollama.stop_daemon()
        if action == "restart":
            return await self.ollama.restart_daemon()
        return {"ok": False, "error": f"unknown action '{action}'"}

    async def delete_model(self, model: str, runner: str) -> dict:
        """Remove a downloaded model.

        Disk is the scarce resource locally, and a 4.4 GB model the user has
        finished with should not require finding a terminal.
        """
        if runner == "ollama":
            if not await self.ollama.is_up():
                return {"ok": False, "error": "ollama daemon is not running"}
            ok = await self.ollama.delete(model)
            if ok:
                return {"ok": True, "model": model, "runner": "ollama"}
            return {"ok": False, "error": f"ollama refused to delete '{model}'"}
        if runner == "llama.cpp":
            m = self.llamacpp.find_model(model)
            if m is None:
                return {"ok": False, "error": f"model '{model}' not found in {self.llamacpp.models_dir}"}
            path = os.path.abspath(str(m.get("path", "")))
            models_dir = os.path.abspath(os.path.expanduser(self.llamacpp.models_dir))
            # Only ever remove the entry inside the managed models dir. A
            # registered model is a symlink *into* that dir, so this removes the
            # link, never the file it points at — a web UI must not delete the
            # user's weights elsewhere on disk as a side effect.
            if os.path.dirname(path) != models_dir:
                return {
                    "ok": False,
                    "error": "refusing to delete a file outside the managed models directory",
                }
            freed = 0 if os.path.islink(path) else (os.path.getsize(path) if os.path.exists(path) else 0)
            try:
                os.remove(path)
            except OSError as err:
                return {"ok": False, "error": f"could not delete: {err}"}
            return {"ok": True, "model": model, "runner": "llama.cpp", "freedBytes": freed}
        return {"ok": False, "error": f"unknown runner '{runner}'"}

    # ------------------------------------------------------------------
    # long-running tasks
    # ------------------------------------------------------------------

    async def pull_model(self, model: str) -> dict:
        self._task("pull", 0, "queued", model)
        if not await self.ollama.is_up(0):
            self._task("pull", 0, "error", "ollama daemon is not running", done=True)
            return {"ok": False, "error": "ollama daemon is not running"}

        async def on_progress(pct: int, status: str) -> None:
            self._task("pull", pct, status, model)

        ok = await self.ollama.pull(model, on_progress)
        self._task("pull", 100 if ok else 0, "done" if ok else "error", model, done=True)
        return {"ok": ok, "error": None if ok else f"pull of '{model}' failed"}

    async def download_model(self, repo: str, file: str) -> dict:
        self._task("download", 1, "downloading", f"{repo}/{file}")

        def on_progress(pct: int, mb: str) -> None:
            self._task("download", pct, "downloading", f"{repo}/{file} · {mb}")

        path = await self.llamacpp.download(repo, file, on_progress)
        if path is None:
            self._task("download", 0, "error", f"{repo}/{file}", done=True)
            return {"ok": False, "error": "download failed (repo/file not found or network error)"}
        name = os.path.basename(path)
        self._task("download", 100, "done", name, done=True)
        return {"ok": True, "model": name, "path": path}

    async def download_model_url(self, url: str) -> dict:
        self._task("download", 1, "downloading", url)

        def on_progress(pct: int, mb: str) -> None:
            self._task("download", pct, "downloading", f"{url} · {mb}")

        path = await self.llamacpp.download_url(url, on_progress)
        if path is None:
            self._task("download", 0, "error", url, done=True)
            return {
                "ok": False,
                "error": "download failed (invalid url, http error, or not a .gguf stream)",
            }
        name = os.path.basename(path)
        self._task("download", 100, "done", name, done=True)
        return {"ok": True, "model": name, "path": path}

    def register_model_file(self, path: str) -> dict:
        """Register a .gguf that already exists on the host by symlinking it
        into the models dir (copy fallback when symlinks are not allowed)."""
        src = os.path.abspath(os.path.expanduser(path))
        if not src.lower().endswith(".gguf"):
            return {"ok": False, "error": "file must end with .gguf"}
        if not os.path.isfile(src):
            return {"ok": False, "error": f"file not found: {src}"}
        dest = os.path.join(os.path.expanduser(self.llamacpp.models_dir), os.path.basename(src))
        if os.path.abspath(dest) == src:
            return {"ok": True, "model": os.path.basename(src), "path": src, "linked": True}
        try:
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            if os.path.lexists(dest):
                os.remove(dest)
            try:
                os.symlink(src, dest)
                linked = True
            except OSError:
                import shutil

                shutil.copyfile(src, dest)
                linked = False
        except OSError as err:
            return {"ok": False, "error": f"registration failed: {err}"}
        return {"ok": True, "model": os.path.basename(dest), "path": dest, "linked": linked}

    async def connect_endpoint(
        self,
        base_url: str,
        model: str,
        api_key: str | None = None,
        n_ctx: int | None = None,
    ) -> dict:
        """Point the worker at any OpenAI-compatible endpoint (hosted or LAN)."""
        if not isinstance(base_url, str) or not base_url.strip():
            return {"ok": False, "error": "base URL is required"}
        if not (base_url.startswith("http://") or base_url.startswith("https://")):
            return {"ok": False, "error": "base URL must start with http:// or https://"}
        if not isinstance(model, str) or not model.strip():
            return {"ok": False, "error": "model is required"}
        hw = await probe_async()
        # A remote llama.cpp / vLLM / TGI box is a completion host, so this
        # wires one. It used to wire "openai" — a chat endpoint that templates —
        # which meant this path could never relay a tool call.
        patch = {
            "local": {
                "provider": "completions",
                "modelPath": model.strip(),
                "nCtx": n_ctx or default_n_ctx(hw),
                "nGpuLayers": 0,
                "baseUrl": base_url.strip().rstrip("/"),
                "apiKey": api_key if isinstance(api_key, str) and api_key else None,
            }
        }
        await self.router.apply_config(patch)
        return {
            "ok": True,
            "runner": "openai-endpoint",
            "worker": self.router.local.model_id if self.router.local else None,
            "endpoint": base_url.strip().rstrip("/"),
            "error": None if self.router.local else "worker failed to load — check the endpoint",
        }

    async def convert_model(self, repo: str, quant: str) -> dict:
        self._task("convert", 1, "converting", repo)

        def on_progress(pct: int, status: str) -> None:
            self._task("convert", pct, status, repo)

        path = await self.unsloth.convert_async(repo, quant, on_progress)
        if path is None:
            self._task("convert", 0, "error", repo, done=True)
            return {"ok": False, "error": "conversion failed — is unsloth installed?"}
        self._task("convert", 100, "done", os.path.basename(path), done=True)
        return {"ok": True, "model": os.path.basename(path), "path": path}

    def save_upload(self, filename: str, stream: Any) -> dict | None:
        """Persist a browser-uploaded GGUF. Returns model info or None."""
        import shutil

        name = os.path.basename(filename.replace("\\", "/"))
        if not name.lower().endswith(".gguf"):
            name += ".gguf"
        dest = os.path.join(os.path.expanduser(self.llamacpp.models_dir), name)
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        try:
            with open(dest, "wb") as out:
                shutil.copyfileobj(stream, out, length=1024 * 256)
        except OSError:
            return None
        return {"id": name, "runner": "llama.cpp", "sizeBytes": os.path.getsize(dest)}

    async def aclose(self) -> None:
        if self._probe_client is not None:
            await self._probe_client.aclose()
            self._probe_client = None
        await self.ollama.aclose()
        await self.llamacpp.aclose()
        await self.codespace.aclose()


__all__ = ["DEFAULT_MODELS_DIR", "RunnerManager"]
