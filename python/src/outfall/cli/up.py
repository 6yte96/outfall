"""`outfall` with no arguments — find a worker, start, explain. No flags needed.

The product worked for its authors and nobody else: every step assumed knowledge
of the codebase (which model id, which port, that tool relay needs a particular
host). This command is the fix — it detects what is on the machine, writes the
config if it had to, starts the gateway on a free port, and prints one block a
person can act on. See `docs/USER-JOURNEY.md`.
"""

from __future__ import annotations

import os
import socket
import sys
from pathlib import Path

import httpx

from outfall.contracts.types import LocalModelConfig
from outfall.core.config import ConfigManager

DEFAULT_PORT = 8787
OLLAMA_TAGS = "http://127.0.0.1:11434/api/tags"
OLLAMA_BASE = "http://127.0.0.1:11434/v1"


def _free_port(start: int) -> int:
    """The first port at or after `start` that this machine will give us."""
    for port in range(start, start + 40):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    return start


async def _ollama_worker() -> LocalModelConfig | None:
    """A worker config for a running Ollama, or None.

    Ollama is the only host that is *native* about tool calls today: it renders
    the model's own template and returns OpenAI-shaped calls. That is why it is
    detected first — not because it is preferred, but because it works.
    """
    try:
        async with httpx.AsyncClient(timeout=3) as client:
            res = await client.get(OLLAMA_TAGS)
            res.raise_for_status()
            data = res.json()
    except Exception:
        return None

    models = [m.get("name") for m in (data.get("models") or []) if m.get("name")]
    if not models:
        return None
    # Prefer a model that is good at both prose and tools; fall back to whatever
    # is there rather than forcing a download.
    preferred = next(
        (m for m in models if any(tag in str(m).lower() for tag in ("qwen3", "qwen2.5", "llama3"))),
        models[0],
    )
    return LocalModelConfig(
        provider="openai",
        modelPath=str(preferred),
        nCtx=16384,
        nGpuLayers=-1,
        baseUrl=OLLAMA_BASE,
    )


async def _configured_worker(config: ConfigManager) -> LocalModelConfig | None:
    """The worker the config names, if the host it names is actually answering."""
    local = config.local
    if not local.model_path:
        return None
    if local.provider == "openai" and local.base_url:
        # Reachable is not enough: the named model must be installed, or the
        # first request fails with "model not found" after the gateway is up.
        try:
            async with httpx.AsyncClient(timeout=3) as client:
                res = await client.get(local.base_url.rstrip("/") + "/models")
                res.raise_for_status()
                ids = [m.get("id") for m in (res.json().get("data") or [])]
        except Exception:
            return None
        return local if local.model_path in ids else None
    # `completions` (a llama.cpp server) is launched by serve --launch, so a
    # model file that actually exists is enough to proceed. The default config
    # ships a placeholder ("worker") to make a fresh install fail loudly rather
    # than look configured; that must count as "no worker" here, or the first
    # run tries to launch a file called `worker`.
    if local.provider != "completions":
        return None
    candidate = Path(os.path.expanduser(local.model_path))
    if not candidate.is_absolute():
        candidate = Path(os.path.expanduser(os.environ.get("OUTFALL_MODELS_DIR", "~/.outfall/models"))) / candidate
    return local if candidate.is_file() else None


async def main(args: list[str], config_path: str | None = None) -> None:
    from . import serve

    config = await ConfigManager.load(config_path)
    worker = await _configured_worker(config)
    source = "configured"

    if worker is None:
        detected = await _ollama_worker()
        if detected is not None:
            config.local = detected
            await config.save()
            worker = detected
            source = "detected Ollama, written to your config"
        else:
            print("outfall: no worker found, so there is nothing to route to yet.\n", file=sys.stderr)
            print("  pick one:", file=sys.stderr)
            print("    outfall init          # download llama.cpp + a small model (no other install)", file=sys.stderr)
            print("    or run Ollama, then:  outfall", file=sys.stderr)
            print("\n  the dashboard can do both: outfall serve  then open /dashboard", file=sys.stderr)
            sys.exit(2)

    assert worker is not None
    port = _free_port(DEFAULT_PORT)
    print(f"[outfall] worker: {worker.model_path} ({source})", file=sys.stderr)
    tools = (
        "native (host renders the template)"
        if worker.provider == "openai"
        else "worker protocol (needs a protocol-aware worker)"
    )
    print(f"[outfall] tools:  {tools}", file=sys.stderr)

    # `--launch` only applies to a llama.cpp worker. Asking it to launch an
    # Ollama tag is the kind of self-inflicted error this command exists to
    # remove.
    argv = ["--port", str(port)]
    if worker.provider == "completions":
        argv.append("--launch")
    await serve.main(argv, config_path)


__all__ = ["main"]
