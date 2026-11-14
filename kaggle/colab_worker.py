"""colab_worker.py — run the Outfall worker on a Google Colab GPU, protocol-aligned.

The sibling `relay_worker.py` serves the worker from `transformers` and forwards
messages through the model's chat template. This cell is the other arrangement,
the one the product is measured on: a **llama.cpp server** spoken to as a bare
completion engine (`local.provider: "completions"`), so the router renders the
prompt bytes itself (`render_worker_prompt()` / `parse_worker_reply()` —
`contracts/worker_protocol.py`) and the tool grammar, the fine-tune's prompt
format and the pinned six-tool measurement all hold verbatim over the wire
(docs/WORKER-CONTRACT.md §3, docs/history/ROADMAP.md §0.1).

It is a mirror of the codespace bootstrap (`core/runners/codespace.py`) —
pinned build, same model URL, same n_ctx, same /props verification — with two
differences forced by the runtimes:

- **No `gh` tunnel.** A codespace forwards its port via `gh cs ports forward`,
  which is private. Colab has no inbound network at all, so a cloudflared
  quick tunnel (no account, no token) carries the endpoint and `llama-server
  --api-key` closes it to anyone who does not have the printed token.
- **The accelerator gate must be run here.** The codespace bootstrap gets the
  CPU build; on a Colab T4 a CUDA build that silently serves on its CPU
  (measured: 2.7 tok/s instead of ~50, `--version` and one-token completions
  all passing) is exactly the trap `llama_release.py` gates against with
  `--list-devices`. This cell runs that gate itself before it prints a URL.

Run it: paste the whole file into one Colab code cell and run it. It prints the
PUBLIC tunnel URL, a WORKER CONNECT block to paste into the dashboard
(/dashboard → LOCAL WORKER → connect), and the equivalent `outfall.config.json`
patch. Stop with Runtime → Disconnect and delete runtime — it releases the GPU.

Overrides (set env before running, or re-run after changing):
  OUTFALL_GGUF_URL      where the GGUF comes from — default is the stock
                        phi-4-mini Q4_K_M the product ships; point it at the
                        Kaggle-published fine-tune once `publish_worker.sh` ran
                        (https://www.kaggle.com/api/v1/datasets/download/<slug>/<name>)
  OUTFALL_MODEL_ID      the model id (= the local `modelPath`) — filename of the URL
  OUTFALL_CTX           llama-server context (default 4096 — phi4-mini's rope
                        window; above it tool calls come back as prose)
  OUTFALL_WORKER_TOKEN  the llama-server --api-key (default: random per run)
  OUTFALL_FORCE_CPU     use the CPU build even on a GPU runtime (slow, ~2.7 tok/s)
"""

from __future__ import annotations

import glob
import json
import os
import secrets
import socket
import subprocess
import tarfile
import time
import urllib.error
import urllib.request
from pathlib import Path

# ------------------------------------------------------------ 0. constants

#: The pin the product shares (`llama_release.PINNED_BUILD`) — a measurement
#: taken here means the same thing on your machine and on a codespace.
PINNED_BUILD = "b11724"
RELEASE_REPO = "ggml-org/llama.cpp"
RELEASE_API = "https://api.github.com/repos/{repo}/releases/tags/{build}"
RELEASE_DOWNLOAD = "https://github.com/{repo}/releases/download/{build}/{asset}"

#: Names are verified against the b11724 fixture (`llama_acquire_test.py`,
#: which pins the real 36-asset listing), and the constructed name falls back
#: to the release's actual asset list when the download 404s — the "resolved,
#: not constructed" rule, lightweight, because this cell pins one build.
CUDA_BUILD = f"llama-{PINNED_BUILD}-bin-ubuntu-cuda-12.8-x64.tar.gz"
CUDA_COMPANION = f"cudart-llama-{PINNED_BUILD}-bin-ubuntu-cuda-12.8-x64.tar.gz"
CPU_BUILD = f"llama-{PINNED_BUILD}-bin-ubuntu-x64.tar.gz"

#: The same model the product and the codespace runner serve by default.
DEFAULT_MODEL_URL = (
    "https://huggingface.co/unsloth/Phi-4-mini-instruct-GGUF/resolve/main/"
    "Phi-4-mini-instruct-Q4_K_M.gguf"
)
DEFAULT_MODEL_ID = "Phi-4-mini-instruct-Q4_K_M.gguf"
PHI4_MINI_WINDOW = 4096  # the rope cliff is above it — never serve higher

PORT = None  # main() takes a free ephemeral port (_free_port); 8080 collides on this image
WORK = "/content/outfall-worker"

CLOUDFLARED_URL = (
    "https://github.com/cloudflare/cloudflared/releases/latest/download/"
    "cloudflared-linux-amd64"
)


# ------------------------------------- 1. pure helpers (imported by the tests)


def _has_gpu() -> bool:
    """What the accelerator gate needs to know: is an nvidia device visible.

    `nvidia-smi -L` exits non-zero with no driver and prints one line per GPU.
    """
    try:
        proc = subprocess.run(["nvidia-smi", "-L"], capture_output=True, text=True, timeout=30)
    except (FileNotFoundError, subprocess.SubprocessError):
        # A CPU runtime has no nvidia-smi at all; that is "no GPU", not a crash.
        # The accelerator gate still refuses a CUDA build it cannot see a device
        # for — this only lets the CPU path be chosen when there is no driver.
        return False
    return proc.returncode == 0 and bool(proc.stdout.strip())


def _driver_dirs(candidates: list[str] | None = None) -> list[str]:
    """Where the loader finds the CUDA *driver* library on a modern image.

    Not the runtime toolkit (`libcudart`, fetched as the companion and folded
    next to the binary) and not the kernel driver (`nvidia-smi` works without
    the userspace piece): `libcuda.so.1`, which the CUDA backend opens directly
    and which the loader only knows from its cache. Colab's CUDA-13 image ships
    it under `/usr/lib64-nvidia` and in the toolkit's `compat/` directory —
    neither on the default path for our tree, so the backend starts silently,
    `--list-devices` answers `(none)` with exit 0 *and no error*, and a
    CPU-serving CUDA build is exactly what the gate refuses (measured on a
    Colab T4, 2026-11-09: driver 580.82 / CUDA 13.0; the driver dir fixed the
    probe to `CUDA0: Tesla T4`).

    The default expands the toolkit `compat/` glob rather than hard-coding a
    version; `leave the loader to its cache` is the fallback. `stubs/`
    directories match the glob but are link-time libraries, and stay excluded
    because no `libcuda.so.1` symlink exists in them."""
    if candidates is None:
        candidates = [
            "/usr/lib64-nvidia",
            "/usr/local/nvidia/lib64",
            *sorted(glob.glob("/usr/local/cuda*/compat")),
        ]
    return [path for path in candidates if Path(path, "libcuda.so.1").is_file()]


def _pick_build_asset(asset_names: list[str], accelerator: str) -> str:
    """Pick the build archive out of a release's real asset list.

    The same rule as `_ASSET_PREFERENCE` in `llama_release.py`, with the same
    trap: the `cudart-llama-…` companion shares the `bin-…` tail of the build
    archive and sorts beside it, but *contains no llama-server* — it must never
    be chosen as the build (the CHANGELOG's first GPU-trip bug).
    """
    suffixes = (".tar.gz", ".tar.xz", ".tgz", ".zip")
    archives = [
        name
        for name in asset_names
        if name.lower().endswith(suffixes) and not name.lower().startswith("cudart-llama-")
    ]
    fragments = ["bin-ubuntu-x64"]
    if accelerator == "cuda":
        fragments.insert(0, "bin-ubuntu-cuda")
    for fragment in fragments:
        for name in archives:
            if fragment in name.lower():
                return name
    raise SystemExit(
        "  no matching build archive in this release; it contains:\n  "
        + "\n  ".join(sorted(archives))
    )


def _pick_companion(asset_names: list[str], build_asset: str) -> str | None:
    """The CUDA runtime companion, matched by the shared `bin-…` tail — upstream
    drops the build id from some companions, so the tail is what is identical
    (llama_release.py "the `bin-…` tail shared by a build and its runtime")."""
    tail = build_asset.lower().split("bin-", 1)[-1]
    for name in asset_names:
        if name.lower().startswith("cudart-llama-") and name.lower().split("bin-", 1)[-1] == tail:
            return name
    return None


def _connect_block(public_url: str, model_id: str, token: str, n_ctx: int) -> dict:
    """The same values in the two dialects that accept them. The dashboard's
    WORKER CONNECT box (`POST /api/worker/connect`) reads `baseUrl`, `model`,
    `nCtx`, `apiKey`; a config file merges `{"local": {…}}` with `modelPath` —
    `handle_worker_connect` 400s when `model` is missing, which is exactly the
    400 a user would hit if the box were handed the config spelling."""
    endpoint = f"{public_url.rstrip('/')}/v1"
    return {
        "dashboard": {"baseUrl": endpoint, "model": model_id, "nCtx": n_ctx, "apiKey": token},
        "config": {
            "local": {
                "provider": "completions",
                "modelPath": model_id,
                "nCtx": n_ctx,
                "baseUrl": endpoint,
                "apiKey": token,
            }
        },
    }


def _props_status(props_text: str, n_ctx: int) -> tuple[bool, str]:
    """Verify the *live* server, not the launch flags — a server that came up
    with the wrong context is worse than no server: the router's context guard
    would pass turns the server then silently truncates (codespace.py: "A live
    server with the wrong context")."""
    try:
        props = json.loads(props_text)
    except (json.JSONDecodeError, TypeError):
        return False, "not JSON"
    seen = props.get("n_ctx")
    if seen is None:
        settings = props.get("default_generation_settings") or {}
        seen = settings.get("n_ctx")
    if seen != n_ctx:
        return False, str(seen)
    return True, str(seen)


def _free_port() -> int:
    """The same trick the product's launch paths use — ask the OS for an unused
    port and take it (docs/history/COLAB-MEASURE.md: `launch` takes a free ephemeral port;
    a fixed 8080 collides with whatever the image already runs)."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _log_tail(path: str, lines: int = 20) -> str:
    try:
        text = Path(path).read_text(errors="replace")
    except OSError:
        return "(no log written)"
    return "\n".join(text.splitlines()[-lines:])


# ------------------------------------------------------- 2. network + artifacts


def _download(url: str, dest: str) -> None:
    """Stream a download to disk with a size heartbeat. Writing `<dest>.part`
    and renaming keeps a killed cell from leaving a half-written file that
    looks cached — the model fetch is resumable by re-running the cell."""
    request = urllib.request.Request(url, headers={"User-Agent": "outfall-colab/1.0"})
    part = Path(f"{dest}.part")
    with urllib.request.urlopen(request, timeout=120) as resp, part.open("wb") as out:
        total = int(resp.headers.get("Content-Length") or 0)
        done = 0
        while True:
            chunk = resp.read(1 << 22)
            if not chunk:
                break
            out.write(chunk)
            done += len(chunk)
            if total and done >= 1 << 29 and done % (1 << 28) < (1 << 22):
                print(f"    {done / 1e9:.2f} / {total / 1e9:.2f} GB", flush=True)
    part.rename(dest)


def _fetch_release_asset(asset: str, dest_dir: str, extract_to: str) -> None:
    """Download + unpack one llama.cpp release archive. On a 404, fall back to
    the release's own asset list and re-derive the name upstream is actually
    publishing under — what drifting asset names do to a constructed URL is the
    reason llama_release.py resolves instead of constructs; here one build is
    pinned, so the fallback is the safety net rather than the rule. A re-run of
    the cell skips what it already fetched: the largest part of setup is not
    worth paying twice."""
    target = Path(dest_dir) / asset
    if target.exists():
        print(f"  cached: {asset}")
    else:
        url = RELEASE_DOWNLOAD.format(repo=RELEASE_REPO, build=PINNED_BUILD, asset=asset)
        try:
            _download(url, str(target))
        except urllib.error.HTTPError as err:
            if err.code != 404:
                raise
            header = urllib.request.urlopen(
                RELEASE_API.format(repo=RELEASE_REPO, build=PINNED_BUILD), timeout=60
            ).read()
            names = [entry["name"] for entry in json.loads(header).get("assets", [])]
            if asset.startswith("cudart-llama-"):
                renamed = _pick_companion(names, CUDA_BUILD)
                if renamed is None:
                    raise SystemExit(
                        f"  no cudart companion in this release's listing:\n  {sorted(names)}"
                    ) from err
            else:
                renamed = _pick_build_asset(names, "cuda" if "cuda" in asset else "cpu")
            print(f"  '{asset}' is not published — fetching under the actual name: {renamed}")
            url = RELEASE_DOWNLOAD.format(repo=RELEASE_REPO, build=PINNED_BUILD, asset=renamed)
            target = Path(dest_dir) / renamed
            _download(url, str(target))
    print(f"  unpacking {target.name} …")
    with tarfile.open(target) as tar:
        tar.extractall(extract_to, filter="data")


def _find_server_dir(root: str) -> str:
    """`llama-server` sits at depth ≤ 3 in the archive — the same `find
    -maxdepth 3` the codespace bootstrap runs. Returns its directory for
    `LD_LIBRARY_PATH`."""
    hits: list[Path] = []
    hits.extend(sorted(Path(root).glob("llama-server")))
    hits.extend(sorted(Path(root).glob("*/llama-server")))
    hits.extend(sorted(Path(root).glob("*/*/llama-server")))
    if not hits:
        raise SystemExit(f"  llama-server not found under {root} — the archive layout changed")
    server = hits[0]
    server.chmod(0o755)
    return str(server.parent)


# ------------------------------------------------------------------- 3. main


def _stop_stale() -> None:
    """A re-run shares the VM with the previous run: another llama-server on
    another port still holds VRAM; another cloudflared still holds its tunnel.
    Kill both so the cell is idempotent (the repo's bootstrap scripts are —
    this one should be too)."""
    subprocess.run(["pkill", "-f", "outfall-worker/llama.cpp"], capture_output=True)
    subprocess.run(["pkill", "-x", "cloudflared"], capture_output=True)
    time.sleep(2)


def main() -> None:
    token = os.environ.get("OUTFALL_WORKER_TOKEN") or secrets.token_urlsafe(24)
    ctx = int(os.environ.get("OUTFALL_CTX") or PHI4_MINI_WINDOW)
    model_url = os.environ.get("OUTFALL_GGUF_URL") or DEFAULT_MODEL_URL
    model_id = os.environ.get("OUTFALL_MODEL_ID") or (model_url.rsplit("/", 1)[-1] or DEFAULT_MODEL_ID)
    model_path = Path(WORK) / "models" / model_id
    port = _free_port()
    _stop_stale()
    Path(WORK, "models").mkdir(parents=True, exist_ok=True)
    Path(WORK, "llama.cpp").mkdir(parents=True, exist_ok=True)

    accel = "cpu" if os.environ.get("OUTFALL_FORCE_CPU") else ("cuda" if _has_gpu() else "cpu")
    print(f"runtime: build {PINNED_BUILD}, accelerator {accel}, ctx {ctx}, model {model_id}")

    # -- the build, and its proven runtime ----------------------------------
    build_asset = CPU_BUILD if accel == "cpu" else CUDA_BUILD
    _fetch_release_asset(build_asset, WORK, f"{WORK}/llama.cpp")
    ld_paths = [_find_server_dir(f"{WORK}/llama.cpp")]
    if accel == "cuda":
        ld_paths.extend(_driver_dirs())
    if accel == "cuda":
        # The build links libcudart/libcublas but does not contain them:
        # upstream publishes the runtime beside it (llama_release.py, R23).
        Path(WORK, "companion").mkdir(exist_ok=True)
        _fetch_release_asset(CUDA_COMPANION, WORK, f"{WORK}/companion")
        # `install_companion` semantics (llama_acquire_test.py: "the CUDA
        # runtime is placed beside the backend not in a sibling"):
        # libggml-cuda.so has RUNPATH $ORIGIN, so the runtime belongs in the
        # binary's own directory — the sibling the archive wraps its files in
        # must be folded, or --list-devices answers (none) with no error, and
        # a CPU-serving CUDA build is exactly what this gate exists to refuse.
        companion_tree = next((p for p in Path(WORK, "companion").iterdir() if p.is_dir()), None)
        if companion_tree is None:
            raise SystemExit(f"  the cudart archive unwrapped no directory under {WORK}/companion")
        server_dir = Path(ld_paths[0])
        folded = 0
        for lib in companion_tree.iterdir():
            if not (server_dir / lib.name).exists():
                lib.rename(server_dir / lib.name)
                folded += 1
        print(f"  companion folded into the runtime tree: {folded} file(s)")

    # -- the accelerator gate ------------------------------------------------
    # A CUDA build that cannot see its device would generate on the CPU (both
    # --version and a one-token completion pass, at 2.7 tok/s). This is the
    # hand-run of `llama_release.probe_accelerator`: refuse a build that was
    # chosen for an accelerator it does not expose.
    if accel == "cuda":
        probe = subprocess.run(
            [f"{ld_paths[0]}/llama-server", "--list-devices"],
            capture_output=True,
            text=True,
            env={"LD_LIBRARY_PATH": ":".join(ld_paths), "PATH": "/usr/bin:/bin"},
            timeout=60,
        )
        devices = (probe.stdout or "").strip()
        if probe.returncode != 0 or "CUDA" not in devices:
            print(devices)
            print(probe.stderr.strip())
            raise SystemExit(
                "  the CUDA build does not expose its device — refusing.\n"
                "  (a CPU-serving CUDA build measures ~2.7 tok/s instead of ~50,\n"
                "   with no error anywhere; OUTFALL_FORCE_CPU=1 accepts the slow path)"
            )
        print(f"  accelerator gate passed: {devices}")

    # -- the model ------------------------------------------------------------
    if model_path.is_file():
        print(f"  model cached: {model_path.name} ({model_path.stat().st_size / 1e9:.2f} GB)")
    else:
        print(f"  fetching {model_url} (~2.4 GB, one time)")
        _download(model_url, str(model_path))
    if model_path.open("rb").read(4) != b"GGUF":
        raise SystemExit(f"  {model_path} does not start with the GGUF magic — not a worker file?")

    # -- serve + verify the live server ---------------------------------------
    log = str(Path(WORK) / "llama-server.log")
    print("  starting llama-server (the Q4 loads in under a minute on a T4)")
    server = subprocess.Popen(
        [
            f"{ld_paths[0]}/llama-server",
            "-m", str(model_path),
            "--host", "127.0.0.1",
            "--port", str(port),
            "-c", str(ctx),
            "--jinja",
            "--api-key", token,
        ],
        env={"LD_LIBRARY_PATH": ":".join(ld_paths), "PATH": "/usr/bin:/bin", "HOME": "/root"},
        stdout=open(log, "ab"),
        stderr=subprocess.STDOUT,
        # Colab reaps process groups when a cell ends (docs/history/COLAB-MEASURE.md's three
        # setup attempts): the server has to outlive this exec, so setsid it.
        start_new_session=True,
    )
    deadline = time.time() + 600
    while True:
        if server.poll() is not None:
            print(_log_tail(log))
            raise SystemExit("  llama-server exited early — see the log above")
        if time.time() > deadline:
            print(_log_tail(log))
            raise SystemExit("  llama-server never answered /health within 600 s")
        try:
            health = urllib.request.urlopen(
                urllib.request.Request(
                    f"http://127.0.0.1:{port}/health",
                    headers={"Authorization": f"Bearer {token}"},
                ),
                timeout=5,
            )
            health.read()
            break
        except (urllib.error.URLError, TimeoutError):
            time.sleep(5)

    props_req = urllib.request.Request(
        f"http://127.0.0.1:{port}/props", headers={"Authorization": f"Bearer {token}"}
    )
    ok, seen = _props_status(urllib.request.urlopen(props_req, timeout=10).read().decode(), ctx)
    if not ok:
        raise SystemExit(
            f"  the live server reports n_ctx {seen}, wanted {ctx} — refusing:\n"
            "  past turns the router trusts, the server silently truncates"
        )

    # -- smoke: one real completion, proving the engine generates -------------
    smoke_body = json.dumps({"prompt": "Say ok.", "max_tokens": 2, "stream": False}).encode()
    smoke_req = urllib.request.Request(
        f"http://127.0.0.1:{port}/v1/completions",
        data=smoke_body,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
    )
    answer = json.loads(urllib.request.urlopen(smoke_req, timeout=120).read())
    text = (answer["choices"][0]["text"] or "").strip()
    if not text:
        raise SystemExit("  the engine answered with no text — refusing to publish this endpoint")
    print(f"  smoke generation ok: {text[:40]!r}")

    # -- the tunnel -------------------------------------------------------------
    print("  fetching cloudflared (quick tunnel: no account, no token)")
    cloudflared = Path("/usr/local/bin/cloudflared")
    if not cloudflared.exists():
        _download(CLOUDFLARED_URL, str(cloudflared))
        cloudflared.chmod(0o755)
    tunnel_log = Path(WORK) / "cloudflared.log"
    tunnel_log.write_bytes(b"")
    tunnel = subprocess.Popen(
        ["cloudflared", "tunnel", "--url", f"http://127.0.0.1:{port}", "--no-autoupdate"],
        stdout=open(tunnel_log, "ab"),
        stderr=subprocess.STDOUT,
        start_new_session=True,  # same reaping as the server: outlive the cell
    )
    deadline = time.time() + 90
    public_url = ""
    while time.time() < deadline:
        for token_str in Path(tunnel_log).read_text(errors="replace").split():
            if token_str.startswith("https://") and "trycloudflare.com" in token_str:
                public_url = token_str.rstrip(".,)")
                break
        if public_url:
            break
        alive = tunnel.poll() is None
        time.sleep(3)
        if not alive:
            break
    if not public_url:
        print(Path(tunnel_log).read_text(errors="replace")[-500:])
        print("  the tunnel did not announce a URL; re-run the cell — nothing is cached wrong")

    # -- handoff ----------------------------------------------------------------
    block = _connect_block(public_url, model_id, token, ctx)
    print("=" * 68)
    print("WORKER CONNECT — paste into /dashboard → LOCAL WORKER → connect")
    print("=" * 68)
    print(json.dumps(block["dashboard"], indent=2))
    print("=" * 68)
    print("or merge the same keys into outfall.config.json:")
    print(json.dumps(block["config"], indent=2))
    print()
    print("verify from your machine:")
    print("  uv run --project python outfall status --config outfall.config.json")
    print("re-score the 30 tool rows through the tunnel:")
    print("  uv run python -m tools.rewrite_dataset.evaluate --model worker \\")
    print(f"      --provider completions --base-url {block['config']['local']['baseUrl']}")
    print()
    print("the boundary: the gate runs on your machine; this cell only holds the")
    print("weights. what crosses the tunnel is the rendered prompt the router")
    print("would have handed a local worker — keep the token to yourself and")
    print("disconnect the runtime when you are done (the URL dies with it).")


if __name__ == "__main__":  # guards the pytest import; fires inside a Colab cell too
    main()
