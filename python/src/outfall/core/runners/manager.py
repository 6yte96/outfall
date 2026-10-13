"""Runner manager — the control plane between the dashboard and the runners.

Owns the three runner drivers, the hardware probe, the task ledger (pull /
download / convert), and the smart-launch resolution: a model pick decides the
runner (ollama library → ollama daemon; GGUF → llama.cpp server) and the
hardware probe decides the flags (GPU → full offload, CPU → conservative ctx).
"""

from __future__ import annotations

import os
from typing import Any

import httpx

from outfall.core.router import Outfall
from outfall.core.runners.hardware import default_n_ctx, default_n_gpu_layers, probe
from outfall.core.runners.llamacpp import LlamaCppRunner
from outfall.core.runners.ollama import DEFAULT_URL, OllamaRunner
from outfall.core.runners.unsloth import UnslothRunner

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
    ) -> None:
        self.router = router
        self.ollama = OllamaRunner(ollama_url or os.environ.get("OUTFALL_OLLAMA_URL") or DEFAULT_URL)
        self.llamacpp = LlamaCppRunner(
            models_dir or os.environ.get("OUTFALL_MODELS_DIR") or DEFAULT_MODELS_DIR,
            llamacpp_bin or os.environ.get("OUTFALL_LLAMACPP_BIN"),
        )
        self.unsloth = UnslothRunner(models_dir or os.environ.get("OUTFALL_MODELS_DIR") or DEFAULT_MODELS_DIR)
        self.tasks: dict[str, dict] = {}
        self._probe_client: httpx.AsyncClient | None = None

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

    def _prune_tasks(self) -> None:
        done_keys = [k for k, t in self.tasks.items() if t.get("done")]
        for k in done_keys[:-10]:
            del self.tasks[k]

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
        hw = probe()
        ollama_up = await self.ollama.is_up()
        ollama_models = await self.ollama.list_models() if ollama_up else []
        gguf_models = self.llamacpp.list_models()
        unsloth_ok = self.unsloth.available()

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
            "modelsDir": os.path.expanduser(self.llamacpp.models_dir),
        }

    # ------------------------------------------------------------------
    # smart launch
    # ------------------------------------------------------------------

    def _resolve_runner(self, model_id: str, runner_hint: str | None) -> str:
        hint = (runner_hint or "auto").lower()
        if hint == "ollama":
            return "ollama"
        if hint in ("llama.cpp", "llamacpp", "gguf"):
            return "llama.cpp"
        if model_id.lower().endswith(".gguf"):
            return "llama.cpp"
        return "ollama"

    async def _launch_ollama(self, model: str, n_ctx: int) -> dict:
        up = await self.ollama.is_up()
        if not up:
            started = await self.ollama.start_daemon()
            if not started:
                return {
                    "ok": False,
                    "error": "ollama daemon is not running and the `ollama` binary was not found.",
                }
        models = await self.ollama.list_models()
        installed = next((m for m in models if str(m.get("id", "")) == model), None)
        if installed is None:
            return {"ok": False, "error": f"model '{model}' is not installed in ollama"}
        patch = {
            "local": {
                "provider": "ollama",
                "modelPath": model,
                "nCtx": n_ctx,
                "nGpuLayers": -1,
                "baseUrl": self.ollama.base_url,
            }
        }
        await self.router.apply_config(patch)
        return {
            "ok": True,
            "runner": "ollama",
            "worker": self.router.local.model_id if self.router.local else None,
            "error": None if self.router.local else "worker failed to load — see server logs",
        }

    async def _launch_llamacpp(self, model: str, n_ctx: int, n_gpu_layers: int) -> dict:
        m = self.llamacpp.find_model(model)
        if m is None:
            return {"ok": False, "error": f"model '{model}' not found in {self.llamacpp.models_dir}"}
        if self.llamacpp.binary is None:
            return {
                "ok": False,
                "error": "llama-server binary not found — install llama.cpp or set OUTFALL_LLAMACPP_BIN",
            }
        port = self.llamacpp.free_port()
        started = await self.llamacpp.start(str(m.get("path", "")), port=port, n_ctx=n_ctx, n_gpu_layers=n_gpu_layers)
        if not started:
            return {"ok": False, "error": "llama-server failed to start — check the log next to the model"}
        base_url = f"http://127.0.0.1:{port}/v1"
        patch = {
            "local": {
                "provider": "openai",
                "modelPath": str(m["id"]),
                "nCtx": n_ctx,
                "nGpuLayers": n_gpu_layers,
                "baseUrl": base_url,
                "apiKey": "unused",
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
        hw = probe()
        runner = self._resolve_runner(model_id, runner_hint)
        ctx = n_ctx or default_n_ctx(hw)
        layers = n_gpu_layers if n_gpu_layers is not None else default_n_gpu_layers(hw)
        if runner == "ollama":
            return await self._launch_ollama(model_id, ctx)
        return await self._launch_llamacpp(model_id, ctx, layers)

    async def stop(self) -> dict:
        was = self.llamacpp.running()
        await self.llamacpp.stop()
        return {
            "ok": True,
            "runnerStopped": was,
            "worker": self.router.local.model_id if self.router.local else None,
            "note": "the worker stays pointed at the stopped endpoint until the next launch",
        }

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
            return {"ok": False, "error": "llama.cpp models are GGUF files — remove the file from the Models tab"}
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
        hw = probe()
        patch = {
            "local": {
                "provider": "openai",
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


__all__ = ["DEFAULT_MODELS_DIR", "RunnerManager"]
