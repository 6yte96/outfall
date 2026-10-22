"""First-run setup — the installer + open-source model catalog for the
command center.

The dashboard shows a wizard on first run: the user picks a runner
(ollama / llama.cpp / unsloth — install it from here if missing, or just
connect it if already on the machine), picks an open-source model from the
curated catalog, and the worker is launched. A marker file at
`~/.outfall/setup-done.json` records the choice and gates the wizard.
"""

from __future__ import annotations

import asyncio
import json
import os
import platform
import shutil
import subprocess  # noqa: F401  (kept for parity with the TS original)
import sys
import zipfile
from datetime import UTC, datetime
from typing import Any

import httpx

from outfall.contracts.types import DEFAULT_WORKER_BASE_URL
from outfall.core.runners.hardware import advise, default_n_ctx, default_n_gpu_layers, probe_async

SETUP_DIR = "~/.outfall"
MARKER_FILE = "setup-done.json"

# ---------------------------------------------------------------------------
# curated catalogs of open-source models (sources: ollama library, HF GGUF,
# unsloth bnb-4bit repos). Entries: id, size, quant, and the payload needed
# to fetch/launch it on the chosen runner.
# ---------------------------------------------------------------------------

OLLAMA_CATALOG: list[dict] = [
    {"id": "qwen2.5:0.5b", "size": "0.5B", "quant": "q8_0", "note": "tiny fast worker — great default"},
    {"id": "qwen2.5:1.5b", "size": "1.5B", "quant": "q4_k_m", "note": "balanced worker"},
    {"id": "qwen2.5:3b", "size": "3B", "quant": "q4_k_m", "note": "recommended worker"},
    {"id": "qwen2.5:7b", "size": "7B", "quant": "q4_k_m", "note": "strong worker on 8GB+ ram"},
    {"id": "qwen2.5:14b", "size": "14B", "quant": "q4_k_m", "note": "frontier-class local worker"},
    {"id": "qwen3:1.7b", "size": "1.7B", "quant": "q4_k_m", "note": "next-gen tool calling"},
    {"id": "qwen3:4b", "size": "4B", "quant": "q4_k_m", "note": "tool calling worker"},
    {"id": "qwen3:8b", "size": "8B", "quant": "q4_k_m", "note": "strong tool calling"},
    {"id": "qwen3:14b", "size": "14B", "quant": "bf16", "note": "heavy hitter"},
    {"id": "llama3.2:1b", "size": "1B", "quant": "q4_k_m", "note": "tiny + fast"},
    {"id": "llama3.2:3b", "size": "3B", "quant": "q4_k_m", "note": "solid small worker"},
    {"id": "llama3.3:70b", "size": "70B", "quant": "q4_k_m", "note": "needs a big machine"},
    {"id": "llama3.1:8b", "size": "8B", "quant": "q4_0", "note": "classic 8B"},
    {"id": "gemma3:1b", "size": "1B", "quant": "q8_0", "note": "tiny teacher"},
    {"id": "gemma3:4b", "size": "4B", "quant": "q4_k_m", "note": "good instruction follower"},
    {"id": "gemma3:12b", "size": "12B", "quant": "q4_k_m", "note": ""},
    {"id": "gemma3:27b", "size": "27B", "quant": "q4_k_m", "note": ""},
    {"id": "gemma2:2b", "size": "2B", "quant": "q8_0", "note": ""},
    {"id": "gemma2:9b", "size": "9B", "quant": "q4_k_m", "note": ""},
    {"id": "phi4:14b", "size": "14B", "quant": "q4_k_m", "note": "strong reasoning"},
    {"id": "phi3.5:3.8b", "size": "3.8B", "quant": "q4_k_m", "note": "compact and smart"},
    {"id": "mistral:7b", "size": "7B", "quant": "q4_k_m", "note": "the classic"},
    {"id": "mixtral:8x7b", "size": "47B", "quant": "q2_k", "note": "MoE — 47B total"},
    {"id": "deepseek-r1:1.5b", "size": "1.5B", "quant": "q4_k_m", "note": "reasoning — small"},
    {"id": "deepseek-r1:7b", "size": "7B", "quant": "q4_k_m", "note": "reasoning worker"},
    {"id": "deepseek-r1:14b", "size": "14B", "quant": "q4_k_m", "note": "serious reasoning"},
    {"id": "deepseek-r1:32b", "size": "32B", "quant": "q4_k_m", "note": ""},
    {"id": "hermes3:8b", "size": "8B", "quant": "q4_k_m", "note": "tool-calling tuned"},
    {"id": "tulu3:8b", "size": "8B", "quant": "q4_k_m", "note": ""},
    {"id": "dolphin3:8b", "size": "8B", "quant": "q4_k_m", "note": ""},
    {"id": "granite3-dense:2b", "size": "2B", "quant": "q4_k_m", "note": "fast enterprise"},
    {"id": "granite3-dense:8b", "size": "8B", "quant": "q4_k_m", "note": ""},
    {"id": "smollm2:1.7b", "size": "1.7B", "quant": "q4_k_m", "note": "tiny on-device"},
    {"id": "smollm2:135m", "size": "135M", "quant": "q8_0", "note": "runs anywhere"},
]

GGFUF_CATALOG: list[dict] = [
    {
        "id": "qwen2.5-0.5b-instruct-q4_k_m.gguf",
        "size": "0.5B",
        "quant": "q4_k_m",
        "repo": "unsloth/Qwen2.5-0.5B-Instruct-GGUF",
        "file": "qwen2.5-0.5b-instruct-q4_k_m.gguf",
        "note": "tiny fast worker",
    },
    {
        "id": "qwen2.5-1.5b-instruct-q4_k_m.gguf",
        "size": "1.5B",
        "quant": "q4_k_m",
        "repo": "unsloth/Qwen2.5-1.5B-Instruct-GGUF",
        "file": "qwen2.5-1.5b-instruct-q4_k_m.gguf",
        "note": "balanced worker",
    },
    {
        "id": "qwen2.5-3b-instruct-q4_k_m.gguf",
        "size": "3B",
        "quant": "q4_k_m",
        "repo": "unsloth/Qwen2.5-3B-Instruct-GGUF",
        "file": "qwen2.5-3b-instruct-q4_k_m.gguf",
        "note": "recommended worker",
    },
    {
        "id": "llama-3.2-1b-instruct-q4_k_m.gguf",
        "size": "1B",
        "quant": "q4_k_m",
        "repo": "unsloth/Llama-3.2-1B-Instruct-GGUF",
        "file": "llama-3.2-1b-instruct-q4_k_m.gguf",
        "note": "tiny + fast",
    },
    {
        "id": "llama-3.2-3b-instruct-q4_k_m.gguf",
        "size": "3B",
        "quant": "q4_k_m",
        "repo": "unsloth/Llama-3.2-3B-Instruct-GGUF",
        "file": "llama-3.2-3b-instruct-q4_k_m.gguf",
        "note": "solid small worker",
    },
    {
        "id": "Phi-3.5-mini-instruct-Q4_K_M.gguf",
        "size": "3.8B",
        "quant": "q4_k_m",
        "repo": "bartowski/Phi-3.5-mini-instruct-GGUF",
        "file": "Phi-3.5-mini-instruct-Q4_K_M.gguf",
        "note": "compact and smart",
    },
    {
        "id": "gemma-3-4b-it-Q4_K_M.gguf",
        "size": "4B",
        "quant": "q4_k_m",
        "repo": "bartowski/gemma-3-4b-it-GGUF",
        "file": "gemma-3-4b-it-Q4_K_M.gguf",
        "note": "good instruction follower",
    },
    {
        "id": "Mistral-7B-Instruct-v0.3-Q4_K_M.gguf",
        "size": "7B",
        "quant": "q4_k_m",
        "repo": "bartowski/Mistral-7B-Instruct-v0.3-GGUF",
        "file": "Mistral-7B-Instruct-v0.3-Q4_K_M.gguf",
        "note": "the classic",
    },
    {
        "id": "DeepSeek-R1-Distill-Qwen-7B-Q4_K_M.gguf",
        "size": "7B",
        "quant": "q4_k_m",
        "repo": "bartowski/DeepSeek-R1-Distill-Qwen-7B-GGUF",
        "file": "DeepSeek-R1-Distill-Qwen-7B-Q4_K_M.gguf",
        "note": "reasoning worker",
    },
    {
        "id": "Qwen3-8B-Q4_K_M.gguf",
        "size": "8B",
        "quant": "q4_k_m",
        "repo": "bartowski/Qwen3-8B-GGUF",
        "file": "Qwen3-8B-Q4_K_M.gguf",
        "note": "strong tool calling",
    },
]

UNSLOTH_CATALOG: list[dict] = [
    {
        "id": "Qwen2.5-1.5B-Instruct-bnb-4bit",
        "size": "1.5B",
        "quant": "bnb-4bit",
        "repo": "unsloth/Qwen2.5-1.5B-Instruct-bnb-4bit",
        "note": "balanced worker",
    },
    {
        "id": "Qwen2.5-3B-Instruct-bnb-4bit",
        "size": "3B",
        "quant": "bnb-4bit",
        "repo": "unsloth/Qwen2.5-3B-Instruct-bnb-4bit",
        "note": "recommended worker",
    },
    {
        "id": "Llama-3.2-1B-Instruct-bnb-4bit",
        "size": "1B",
        "quant": "bnb-4bit",
        "repo": "unsloth/Llama-3.2-1B-Instruct-bnb-4bit",
        "note": "tiny + fast",
    },
    {
        "id": "Llama-3.2-3B-Instruct-bnb-4bit",
        "size": "3B",
        "quant": "bnb-4bit",
        "repo": "unsloth/Llama-3.2-3B-Instruct-bnb-4bit",
        "note": "solid small worker",
    },
    {
        "id": "Phi-3.5-mini-instruct-bnb-4bit",
        "size": "3.8B",
        "quant": "bnb-4bit",
        "repo": "unsloth/Phi-3.5-mini-instruct-bnb-4bit",
        "note": "compact and smart",
    },
    {
        "id": "Mistral-7B-Instruct-v0.3-bnb-4bit",
        "size": "7B",
        "quant": "bnb-4bit",
        "repo": "unsloth/Mistral-7B-Instruct-v0.3-bnb-4bit",
        "note": "the classic",
    },
    {
        "id": "Qwen3-4B-Instruct-bnb-4bit",
        "size": "4B",
        "quant": "bnb-4bit",
        "repo": "unsloth/Qwen3-4B-Instruct-bnb-4bit",
        "note": "tool calling worker",
    },
]


def catalog_for(runner: str) -> list[dict]:
    return {
        "ollama": OLLAMA_CATALOG,
        "llama.cpp": GGFUF_CATALOG,
        "unsloth": UNSLOTH_CATALOG,
    }.get(runner, [])


# ---------------------------------------------------------------------------
# installer
# ---------------------------------------------------------------------------


class SetupManager:
    """First-run state + installers. Progress goes through the runner
    manager's task ledger so the dashboard renders it like any transfer."""

    def __init__(
        self,
        manager: Any,
        models_dir: str | None = None,
        http: httpx.AsyncClient | None = None,
        setup_dir: str | None = None,
    ) -> None:
        self.manager = manager
        self.models_dir = os.path.expanduser(models_dir or manager.llamacpp.models_dir)
        self.dir = os.path.expanduser(setup_dir or SETUP_DIR)
        self._http = http or httpx.AsyncClient(timeout=45)
        self._owns_http = http is None

    @property
    def marker_path(self) -> str:
        return os.path.join(self.dir, MARKER_FILE)

    # ------------------------------------------------------------------
    # state
    # ------------------------------------------------------------------

    def first_run(self) -> bool:
        return not os.path.isfile(self.marker_path)

    def chosen(self) -> dict | None:
        try:
            with open(self.marker_path) as f:
                data = json.load(f)
            return data if isinstance(data, dict) else None
        except (OSError, json.JSONDecodeError):
            return None

    async def complete(self, provider: str | None = None, model: str | None = None, skipped: bool = False) -> dict:
        chosen_provider = provider.strip() if isinstance(provider, str) and provider.strip() else ""
        chosen_model = model.strip() if isinstance(model, str) and model.strip() else ""
        payload = {
            "provider": chosen_provider or None,
            "model": chosen_model or None,
            "skipped": bool(skipped),
            "at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        os.makedirs(self.dir, exist_ok=True)
        with open(self.marker_path, "w") as f:
            json.dump(payload, f)
        result: dict = {"ok": True, **payload}
        if chosen_provider and chosen_model:
            result["configSync"] = await self._sync_config(chosen_provider, chosen_model)
        return result

    # Wizard runner id -> LocalModelConfig.provider literal. One runner, so
    # every accepted choice lands on the same worker host: a llama.cpp server
    # spoken to as a bare completion engine (docs/ROADMAP.md §0.1). `unsloth`
    # is a GGUF *builder*, so its output is served the same way.
    _PROVIDER_MAP = {"llama.cpp": "completions", "unsloth": "completions"}

    async def _sync_config(self, provider: str, model: str) -> dict:
        """Write the wizard's choice into the router config.

        The marker file and the config used to drift apart — the wizard recorded
        one worker while the config pointed somewhere else, and nothing ever
        reconciled them. Setup is now the single source of truth: choosing a
        worker here updates the config the router actually reads.
        """
        router = getattr(self.manager, "router", None)
        cfg = getattr(router, "config", None)
        literal = self._PROVIDER_MAP.get(provider)
        if cfg is None or literal is None:
            return {"ok": False, "reason": "no writable router config"}

        hw = await probe_async()
        update: dict[str, Any] = {
            "provider": literal,
            "model_path": model,
            "n_ctx": default_n_ctx(hw),
            "n_gpu_layers": default_n_gpu_layers(hw),
            # The wizard runs before any server does, so this is the port
            # outfall will start one on. `_launch_llamacpp` overwrites it with
            # the port actually bound, which is the only one that is true.
            "base_url": DEFAULT_WORKER_BASE_URL,
        }
        # modelPath must be a real GGUF on disk: the worker host loads a file,
        # not a registry name.
        candidate = os.path.join(os.path.expanduser(self.manager.llamacpp.models_dir), os.path.basename(model))
        if os.path.isfile(candidate):
            update["model_path"] = candidate
        else:
            return {
                "ok": False,
                "reason": (
                    f"{model!r} is not in the llama.cpp models dir yet — download it first, "
                    "then re-run setup so modelPath can be pointed at the file"
                ),
            }

        try:
            cfg.local = cfg.local.model_copy(update=update)
            await cfg.save()
        except Exception as err:
            return {"ok": False, "reason": f"could not write config: {err}"}

        if router is not None:
            await router._reload_local()
        return {"ok": True, "provider": literal, "model": cfg.local.model_path}

    async def state(self) -> dict:
        """Everything the wizard needs in one payload."""
        up = await self.manager.ollama.is_up()
        ollama_bin = self.manager.ollama.binary
        llama_bin = self.manager.llamacpp.binary
        unsloth_ok = await self.manager.unsloth.available_async()
        ollama_running = up
        providers = [
            {
                "id": "ollama",
                "name": "ollama",
                "installed": bool(ollama_bin) or up,
                "running": ollama_running,
                "binary": ollama_bin,
                "note": "managed model runtime — pulls from the ollama library",
            },
            {
                "id": "llama.cpp",
                "name": "llama.cpp",
                "installed": llama_bin is not None,
                "running": self.manager.llamacpp.running(),
                "binary": llama_bin,
                "note": "native GGUF engine — the outfall default",
            },
            {
                "id": "unsloth",
                "name": "unsloth",
                "installed": unsloth_ok,
                "running": False,
                "binary": self.manager.unsloth.python if unsloth_ok else None,
                "note": "converts + quantizes huggingface models to GGUF for llama.cpp",
            },
        ]
        hw = await probe_async()
        chosen = self.chosen()
        return {
            "firstRun": self.first_run(),
            "chosen": chosen,
            "providers": providers,
            "catalog": {"ollama": OLLAMA_CATALOG, "gguf": GGFUF_CATALOG, "unsloth": UNSLOTH_CATALOG},
            "hardware": hw.to_dict(),
            # Warn before the user commits to a worker this machine cannot run.
            "advisory": advise(hw, chosen.get("model") if chosen else None),
        }

    # ------------------------------------------------------------------
    # subprocess + fetch primitives (monkeypatchable in tests)
    # ------------------------------------------------------------------

    async def _fetch(self, url: str, timeout: float = 45.0) -> bytes:
        r = await self._http.get(url, timeout=timeout)
        if r.status_code != 200:
            raise RuntimeError(f"http {r.status_code} from {url}")
        return r.content

    async def _run(self, cmd: list[str], *, timeout: float = 900.0, env: dict | None = None) -> tuple[int, str]:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            env=env or os.environ.copy(),
        )
        try:
            stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except TimeoutError:
            proc.kill()
            raise
        return proc.returncode or 0, (stdout or b"").decode(errors="replace")

    # ------------------------------------------------------------------
    # installers
    # ------------------------------------------------------------------

    async def install(self, provider: str) -> dict:
        key = f"setup::{provider}"
        t = self.manager._task
        t(key, 0, "queued", provider)
        try:
            if provider == "ollama":
                out = await self._install_ollama(key)
            elif provider == "llama.cpp":
                out = await self._install_llamacpp(key)
            elif provider == "unsloth":
                out = await self._install_unsloth(key)
            else:
                out = {"ok": False, "error": f"unknown provider '{provider}'"}
            t(
                key,
                100 if out.get("ok") else 0,
                "done" if out.get("ok") else "error",
                out.get("detail") or provider,
                done=True,
            )
            return out
        except Exception as err:
            t(key, 0, "error", str(err), done=True)
            return {"ok": False, "error": str(err)}

    async def _install_ollama(self, key: str) -> dict:
        t = self.manager._task
        if self.manager.ollama.binary or await self.manager.ollama.is_up(0):
            return {"ok": True, "provider": "ollama", "detail": "ollama is already on the machine"}
        t(key, 5, "downloading", "official ollama installer")
        try:
            script = await self._fetch("https://ollama.com/install.sh")
        except Exception as err:
            return {"ok": False, "error": f"could not fetch the installer: {err}"}
        os.makedirs(self.dir, exist_ok=True)
        path = os.path.join(self.dir, "ollama-install.sh")
        with open(path, "wb") as f:
            f.write(script)
        t(key, 25, "installing", "running the installer — root/sudo may be needed")
        try:
            code, out = await self._run(["sh", path], timeout=600)
        except TimeoutError:
            return {"ok": False, "error": "ollama installer timed out"}
        except OSError as err:
            return {"ok": False, "error": f"installer failed to run: {err}"}
        if code != 0:
            return {"ok": False, "error": "ollama installer failed", "detail": out[-400:]}
        return {"ok": True, "provider": "ollama", "detail": "ollama installed — boot the daemon from the runners tab"}

    async def _install_llamacpp(self, key: str) -> dict:
        t = self.manager._task
        if self.manager.llamacpp.binary is not None:
            return {"ok": True, "provider": "llama.cpp", "detail": "llama.cpp is already on the machine"}
        t(key, 5, "resolving", "latest llama.cpp release")
        try:
            raw = await self._fetch("https://api.github.com/repos/ggml-org/llama.cpp/releases/latest")
            release = json.loads(raw.decode())
        except Exception as err:
            return {"ok": False, "error": f"could not resolve the latest release: {err}"}
        machine = platform.machine().lower()
        want = "arm64" if machine in ("aarch64", "arm64") else "x64"
        asset = next(
            (a for a in release.get("assets", []) if a.get("name") and f"-bin-ubuntu-{want}" in a.get("name", "")),
            None,
        )
        if asset is None:
            asset = next(
                (a for a in release.get("assets", []) if a.get("name") and f"-bin-linux-{want}" in a.get("name", "")),
                None,
            )
        if asset is None:
            return {"ok": False, "error": "no prebuilt linux binary in the latest release — build llama.cpp manually"}
        url = asset.get("browser_download_url", "")
        name = asset.get("name", "llama.zip")
        dest_dir = os.path.join(self.dir, "llamacpp")
        os.makedirs(dest_dir, exist_ok=True)
        t(key, 15, "downloading", name)
        try:
            data = await self._fetch(url, timeout=1800)
        except Exception as err:
            return {"ok": False, "error": f"download failed: {err}"}
        zip_path = os.path.join(dest_dir, name)
        with open(zip_path, "wb") as f:
            f.write(data)
        t(key, 65, "unpacking", name)
        try:
            with zipfile.ZipFile(zip_path) as z:
                z.extractall(dest_dir)
        except zipfile.BadZipFile:
            return {"ok": False, "error": "downloaded asset is not a zip archive"}
        top_bin = os.path.join(dest_dir, "bin", "llama-server")
        if os.path.isfile(top_bin):
            llama_server = top_bin
        else:
            subdir = next(
                (
                    os.path.join(dest_dir, d)
                    for d in os.listdir(dest_dir)
                    if os.path.isdir(os.path.join(dest_dir, d))
                    and os.path.isfile(os.path.join(dest_dir, d, "bin", "llama-server"))
                ),
                None,
            )
            if subdir is None:
                return {"ok": False, "error": "llama-server not found inside the archive"}
            llama_server = os.path.join(subdir, "bin", "llama-server")
        os.chmod(llama_server, 0o755)
        self.manager.llamacpp._binary_hint = llama_server  # noqa: SLF001
        return {"ok": True, "provider": "llama.cpp", "detail": f"llama-server ready → {llama_server}"}

    async def _install_unsloth(self, key: str) -> dict:
        t = self.manager._task
        if await self.manager.unsloth.available_async():
            return {"ok": True, "provider": "unsloth", "detail": "unsloth is already on the machine"}
        t(key, 5, "preparing", "isolated python env")
        venv = os.path.join(self.dir, ".unsloth-env")
        uv = shutil.which("uv")
        try:
            if uv:
                code, out = await self._run([uv, "venv", venv])
            else:
                code, out = await self._run([sys.executable, "-m", "venv", venv])
        except TimeoutError:
            return {"ok": False, "error": "env creation timed out"}
        except OSError as err:
            return {"ok": False, "error": f"could not create the env: {err}"}
        if code != 0:
            return {"ok": False, "error": "could not create the env", "detail": out[-400:]}
        py = os.path.join(venv, "bin", "python")
        t(key, 20, "installing", "pip install unsloth — large download, this takes a while")
        try:
            code, out = await self._run([py, "-m", "pip", "install", "--quiet", "unsloth"], timeout=2400)
        except TimeoutError:
            return {"ok": False, "error": "pip install timed out"}
        except OSError as err:
            return {"ok": False, "error": f"pip failed to run: {err}"}
        if code != 0:
            return {"ok": False, "error": "pip install unsloth failed", "detail": out[-400:]}
        os.environ["OUTFALL_UNSLOTH_PYTHON"] = py
        from outfall.core.runners.unsloth import UnslothRunner

        self.manager.unsloth = UnslothRunner(self.models_dir)
        t(key, 95, "verifying", "import probe")
        if not await self.manager.unsloth.available_async():
            return {"ok": False, "error": "unsloth import probe failed — the env was created but the import failed"}
        return {"ok": True, "provider": "unsloth", "detail": f"unsloth ready → {py}"}


__all__ = [
    "SetupManager",
    "catalog_for",
    "GGFUF_CATALOG",
    "MARKER_FILE",
    "OLLAMA_CATALOG",
    "SETUP_DIR",
    "UNSLOTH_CATALOG",
]
