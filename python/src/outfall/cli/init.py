"""`outfall init` — turn a bare machine into one with a working worker.

Phase 1's acceptance test (docs/history/ROADMAP.md §1): on a machine with no llama.cpp
and no model, this produces a worker the router can use, and a binary that does
not run here is *rejected* rather than adopted.

Four steps, each of which can fail with something a user can act on:

1. describe the machine, so the rest of the output is interpretable;
2. get a `llama-server` — the user's own first, then a cached runtime, then the
   pinned release — and prove it executes;
3. get the worker GGUF if it is missing;
4. start the server, prove it produces a token, and only then write the config.

The config file is written *last and only on success*. Every other launch path
in the product patches the running config and leaves the file alone, because
the file is the user's. `init` is the one command whose job is to write it, and
a config pointing at a worker that was never proved is worse than no config.
"""

from __future__ import annotations

import json
import sys
from typing import Any, NoReturn

import httpx

from outfall.contracts.types import DEFAULT_WORKER_BASE_URL, LocalModelConfig
from outfall.core.runners import llama_release

from . import ollama

#: `outfall init` connects to Ollama by default (native tool calls through its
#: OpenAI-compatible chat endpoint). vLLM is the primary managed runner in the
#: dashboard/runner layer; llama.cpp remains available here through `--llama-cpp`
#: as the second managed engine (docs/MODEL-RUNNERS.md).
OLLAMA_BASE = "http://127.0.0.1:11434"
DEFAULT_OLLAMA_MODEL = "qwen3:4b-instruct-2507-q4_K_M"

#: Preference order when the machine already has models. Anything tool-capable
#: and small beats a download.
_OLLAMA_PREFERENCE = ("qwen3:4b-instruct-2507-q4_K_M", "qwen3:4b", "qwen2.5:3b", "llama3.2:3b")

USAGE = """outfall init — set up a local worker

Usage:
  outfall init [options]          # connects to Ollama (the default worker host)
  outfall init --llama-cpp        # acquire llama-server + a GGUF instead

Options:
  --accelerator <a>   Force cuda | vulkan | metal | cpu instead of probing
  --build <tag>       llama.cpp release to pin (default: the product's pin)
  --model <name>      GGUF filename in the models dir to use
  --model-url <url>   GGUF to download if the model is missing
  --n-ctx <n>         Worker context (default: the model's own window)
  --no-download       Fail rather than fetch anything over the network
  --runtime-only      Acquire and prove llama-server, then stop
  --llama-cpp         Use the llama.cpp engine (second managed engine) instead of Ollama
  --base-url <url>    Ollama base URL (default http://127.0.0.1:11434)
"""


def _parse(args: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {
        "accelerator": None,
        "build": llama_release.PINNED_BUILD,
        "model": None,
        "model_url": llama_release.DEFAULT_WORKER_MODEL_URL,
        "n_ctx": llama_release.DEFAULT_WORKER_N_CTX,
        "download": True,
        "runtime_only": False,
        "llama_cpp": False,
        "base_url": OLLAMA_BASE,
    }
    i = 0
    while i < len(args):
        a = args[i]
        nxt = args[i + 1] if i + 1 < len(args) else None
        if a == "--accelerator" and nxt:
            out["accelerator"] = nxt
            i += 2
        elif a == "--build" and nxt:
            out["build"] = nxt
            i += 2
        elif a == "--model" and nxt:
            out["model"] = nxt
            i += 2
        elif a == "--model-url" and nxt:
            out["model_url"] = nxt
            i += 2
        elif a == "--n-ctx" and nxt:
            try:
                out["n_ctx"] = int(nxt)
            except ValueError:
                raise SystemExit(f"outfall init: --n-ctx expects a number, got {nxt!r}") from None
            i += 2
        elif a == "--no-download":
            out["download"] = False
            i += 1
        elif a == "--runtime-only":
            out["runtime_only"] = True
            i += 1
        elif a == "--llama-cpp":
            out["llama_cpp"] = True
            i += 1
        elif a == "--base-url" and nxt:
            out["base_url"] = nxt.rstrip("/")
            i += 2
        else:
            raise SystemExit(f"outfall init: unknown option {a!r}\n\n{USAGE}")
    return out


def _die(message: str, *, tried: list[str] | None = None) -> NoReturn:
    # Flush first: the progress above goes to stdout, this goes to stderr, and
    # without the flush the failure is printed *before* the steps that led to
    # it whenever stdout is a pipe.
    sys.stdout.flush()
    print(f"\n  ✗ {message}", file=sys.stderr)
    if tried:
        print("\n  candidates rejected:", file=sys.stderr)
        for line in tried:
            print(f"    · {line}", file=sys.stderr)
    sys.exit(1)


async def _init_llamacpp(args: list[str], config_path: str | None = None) -> None:
    opts = _parse(args)

    from outfall.core.router import Outfall
    from outfall.core.runners.hardware import probe_async
    from outfall.core.runners.manager import RunnerManager

    router = await Outfall.init(config_path, auto_load_local=False)
    manager = RunnerManager(router)

    try:
        # 1. the machine ----------------------------------------------------
        hw = await probe_async()
        target = llama_release.detect_target(gpu=hw.gpu, gpu_name=hw.gpu_name)
        print("outfall init")
        print(f"  machine:   {target.describe()}")
        print(f"  cores:     {hw.cpu_cores}    ram: {hw.mem_gb:.1f} GB")
        print(f"  runtime:   llama.cpp {opts['build']}")

        # A machine upstream does not build for is worth saying *now*, before
        # the user waits on a download that cannot help them. An existing
        # binary may still serve it, so this is a warning and not the end.
        blocked = llama_release.unsupported_reason(target)
        if blocked is not None:
            print(f"\n  ! no upstream build fits this machine:\n    {blocked}")
            print("    looking for a binary you already have...")

        # 2. the runtime ----------------------------------------------------
        print("\n  [1/3] llama-server", flush=True)
        last_pct = -1

        def on_progress(pct: int, detail: str) -> None:
            nonlocal last_pct
            if pct != last_pct and (pct % 10 == 0 or pct == 100):
                last_pct = pct
                print(f"        {pct:3d}%  {detail}", flush=True)
            elif pct == 0:
                print(f"        {detail}", flush=True)

        acquired = await manager.acquire_runtime(
            {
                "accelerator": opts["accelerator"],
                "build": opts["build"],
                "download": opts["download"],
            },
            on_progress=on_progress,
        )
        if not acquired.get("ok"):
            _die(str(acquired.get("reason") or "could not acquire llama-server"), tried=acquired.get("tried"))

        print(f"        ok   {acquired['binary']}")
        accel = acquired.get("accelerator")
        print(f"        via  {acquired['source']}" + (f" · {accel}" if accel else ""))
        if acquired.get("digest"):
            verified = "verified" if acquired.get("digestVerified") else "recorded, not pinned"
            print(f"        sha  {str(acquired['digest'])[:16]}… ({verified})")
        if acquired.get("companion"):
            print(f"        cuda runtime alongside it: {acquired['companion']}")
        if acquired.get("acceleratorVerified"):
            devices = ", ".join(str(d) for d in acquired.get("devices") or [])
            print(f"        dev  {devices or 'accelerator proved'}")

        if opts["runtime_only"]:
            print("\n  runtime ready. --runtime-only, so the config was not touched.")
            return

        # 3. the model ------------------------------------------------------
        print("\n  [2/3] worker model", flush=True)
        model_name = opts["model"] or llama_release.DEFAULT_WORKER_MODEL_ID
        models = manager.llamacpp.list_models()
        have = next((m for m in models if str(m.get("id")) == model_name), None)
        if have is None:
            if not opts["download"]:
                _die(f"{model_name} is not in {manager.llamacpp.models_dir} and --no-download was given")
            print(f"        fetching {model_name} (~2.4 GB, once)", flush=True)
            got = await manager.download_model_url(str(opts["model_url"]))
            if not got.get("ok"):
                _die(str(got.get("error") or "model download failed"))
            model_name = str(got["model"])
            print(f"        ok   {got['path']}")
        else:
            print(f"        ok   {have.get('path')} (already here)")

        # 4. prove it, then persist ----------------------------------------
        print("\n  [3/3] starting the worker and asking it for a token", flush=True)
        launched = await manager.launch(model_name, "llama.cpp", n_ctx=int(opts["n_ctx"]))
        if not launched.get("ok"):
            _die(str(launched.get("error") or "the worker did not start"))

        local = router.config.local
        try:
            await router.config.save()
        except Exception as err:  # noqa: BLE001 - the reason is the whole point
            _die(f"the worker runs, but the config could not be written: {err}")

        print(f"        ok   {launched.get('endpoint') or DEFAULT_WORKER_BASE_URL}")
        print(f"        worker: {launched.get('worker')}")
        print("\n  config written:")
        print(f"    provider  {local.provider}")
        print(f"    model     {local.model_path}")
        print(f"    baseUrl   {local.base_url}")
        print(f"    nCtx      {local.n_ctx}")
        if int(opts["n_ctx"]) > llama_release.DEFAULT_WORKER_N_CTX:
            print(
                f"\n  ! nCtx {opts['n_ctx']} is above phi4-mini's own window "
                f"({llama_release.DEFAULT_WORKER_N_CTX}). Above it llama.cpp swaps in the "
                "long-rope factors and tool calls come back as prose "
                "(docs/MODEL-RUNNERS.md). Measure before trusting it."
            )
        print("\n  next:  outfall serve --port 8787 --api-key <token>")
    finally:
        await manager.aclose()
        with_stop = getattr(router, "stop", None)
        if callable(with_stop):
            await router.stop()


__all__ = ["USAGE", "main"]


# ---------------------------------------------------------------------------
# Ollama — the default worker host
# ---------------------------------------------------------------------------


def choose_model(available: list[str], requested: str | None) -> str:
    """Pick the worker model: the one asked for, else the best local default.

    `available` must already exclude cloud tags (see `_init_ollama`); a worker
    that runs on ollama.com would make "local-first" a false claim. When nothing
    local is installed the default is returned so the caller pulls it.
    """
    if requested:
        return requested
    for name in _OLLAMA_PREFERENCE:
        if name in available:
            return name
    for name in available:
        low = name.lower()
        if any(tag in low for tag in ("qwen3", "qwen2.5", "llama3")):
            return name
    return available[0] if available else DEFAULT_OLLAMA_MODEL


async def _pull(base_url: str, model: str) -> bool:
    """Pull a model, printing progress. False when the pull fails."""
    print(f"    pulling {model} (this can take a few minutes)…", flush=True)
    try:
        async with (
            httpx.AsyncClient(timeout=None) as client,
            client.stream("POST", f"{base_url}/api/pull", json={"model": model, "stream": True}) as res,
        ):
            res.raise_for_status()
            async for line in res.aiter_lines():
                if not line.strip():
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if event.get("error"):
                    print(f"\n    ✗ {event['error']}", file=sys.stderr)
                    return False
                status = str(event.get("status") or "")
                if status:
                    print(f"\r    {status:<40}", end="", flush=True)
        print()
        return True
    except Exception as err:  # noqa: BLE001 — any transport failure is "did not pull"
        print(f"\n    ✗ pull failed: {err}", file=sys.stderr)
        return False


async def _proves(base_url: str, model: str) -> str | None:
    """One real token from the model, or None."""
    try:
        async with httpx.AsyncClient(timeout=120) as client:
            res = await client.post(
                f"{base_url}/v1/chat/completions",
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": "Reply with exactly: OK"}],
                    "max_tokens": 8,
                    "stream": False,
                },
            )
            res.raise_for_status()
            data = res.json()
    except Exception as err:  # noqa: BLE001
        print(f"    ✗ the model did not answer: {err}", file=sys.stderr)
        return None
    content = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
    return str(content).strip() or None


async def _init_ollama(opts: dict[str, Any], config_path: str | None) -> None:
    from outfall.core.config import ConfigManager

    base = str(opts["base_url"]).rstrip("/")
    print("outfall init — worker on Ollama\n", flush=True)

    print("  [1/3] ollama", flush=True)
    entries = await ollama.fetch(base)
    if entries is None:
        sys.stdout.flush()
        print(f"\n  ✗ nothing is answering on {base}", file=sys.stderr)
        print("\n  install Ollama, then run `outfall init` again:", file=sys.stderr)
        print("    curl -fsSL https://ollama.com/install.sh | sh", file=sys.stderr)
        print("    (macOS/Windows: https://ollama.com/download)", file=sys.stderr)
        sys.exit(2)
    available = ollama.names(entries)
    local_available = ollama.names(ollama.local_entries(entries))
    skipped = [name for name in available if name not in local_available]
    print(f"    running · {len(available)} model(s) installed", flush=True)
    if skipped:
        # These answer from ollama.com. Choosing one would send every "local"
        # request off the machine, so they are not candidates.
        print(
            f"    skipped {len(skipped)} cloud model(s) that run on ollama.com: "
            f"{', '.join(skipped)}",
            flush=True,
        )

    model = choose_model(local_available, opts.get("model"))
    if ollama.is_cloud_name(model):
        print(
            f"\n  ! {model} is an Ollama cloud model — it answers from ollama.com,\n"
            "    so requests would leave this machine. Pick a local tag instead.",
            file=sys.stderr,
        )
    print(f"\n  [2/3] model  {model}", flush=True)
    if model not in available:
        if not await _pull(base, model):
            _die(f"could not pull {model}", tried=available)
        print(f"    pulled {model}", flush=True)
    else:
        print("    already installed", flush=True)

    print(f"\n  [3/3] prove  {model}", flush=True)
    answer = await _proves(base, model)
    if answer is None:
        _die(f"{model} did not produce a token")

    config = await ConfigManager.load(config_path)
    config.local = LocalModelConfig(
        provider="openai",
        modelPath=model,
        nCtx=int(opts["n_ctx"]) if opts.get("n_ctx") else 16384,
        nGpuLayers=-1,
        baseUrl=f"{base}/v1",
    )
    await config.save()

    print(f"\n  ✓ worker ready — {model} via Ollama\n", flush=True)
    print(f"    config    {config.source_path}")
    print(f"    answer    {answer[:40]!r}")
    print("\n  next:  outfall")


async def main(args: list[str], config_path: str | None = None) -> None:
    """`outfall init` — Ollama by default, llama.cpp behind `--llama-cpp`."""
    opts = _parse(args)
    if opts["llama_cpp"]:
        await _init_llamacpp(args, config_path)
        return
    await _init_ollama(opts, config_path)
