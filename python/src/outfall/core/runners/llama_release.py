"""Acquiring `llama-server` — the price of one runner, paid deliberately.

One runner means outfall owns the binary matrix: OS × architecture ×
accelerator × SIMD level (docs/history/ROADMAP.md §1). This module is that ownership,
and it is deliberately split from `llamacpp.py`, which *runs* a server it was
handed. Here we decide which build this machine can run, get it, and prove it
executes before anything depends on it.

Three decisions shape the code.

**The asset is resolved, not constructed.** Upstream's asset names drift
between builds — `.zip` became `.tar.gz`, the Windows CUDA tag has been both
`cu12` and `cuda-12.4`, and Linux has been labelled both `linux` and `ubuntu`.
Building a filename from a template works until a build renames something and
then 404s at install time, on a user's machine, with no way to tell a renamed
asset from a deleted release. So we read the release's actual asset list and
match a *pattern* against it, and when nothing matches we say what the release
does contain.

**The build is pinned**, and it is the same pin the codespace host uses. That is
what makes a measurement taken on one transferable to the other: the rope-factor
cliff that turns tool calls into prose is a property of a particular llama.cpp
build and GGUF, so "the worker scored 37.5" means nothing without naming the
runtime it scored on (docs/WORKER-CONTRACT.md §5).

**A binary is proven before it is adopted.** `--version` is run first, and a
machine that cannot execute the build is detected *before* a 100 MB download
where possible. This is the same trap `docs/FAILURES.md` records for the
quantiser probe: a tool that exits non-zero may be working fine (`--help` often
exits 1), while a tool that dies on a loader error or an illegal instruction has
told you something fatal. Exit status alone is not the signal.

**Running is not the same as running on the accelerator.** A CUDA build with no
CUDA runtime loaded starts, binds, answers, and generates — on the CPU, with no
error at any level. Measured on a Colab T4: 2.7 tok/s instead of ~50, and both
`--version` and a one-token completion pass. So an accelerated build is asked
what devices it sees (`--list-devices`) before it is adopted, and a build chosen
for an accelerator that exposes none is refused. The CUDA runtime is published
separately as `cudart-llama-…`; when a CUDA build cannot see its device the
companion is fetched and unpacked beside it, then the question is asked again
(docs/history/ROADMAP.md §1, R23 — ask the runtime what it did).
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import os
import platform
import re
import shutil
import signal
import tarfile
import zipfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import httpx

#: The llama.cpp build the product runs. Shared with the codespace host so both
#: serve the worker on the same runtime; a measurement on one therefore means
#: something on the other.
PINNED_BUILD = "b11724"

#: The worker model the product ships, and the context it is served at. Shared
#: with the codespace host (`codespace.py`) so the two serve the same thing:
#: `nCtx` above phi4-mini's `rope.scaling.original_context_length` makes
#: llama.cpp pick the long-rope factors and tool calls come back as prose —
#: measured 15/15 at 4096 vs 0/20 at 8192 (docs/MODEL-RUNNERS.md).
DEFAULT_WORKER_MODEL_URL = (
    "https://huggingface.co/unsloth/Phi-4-mini-instruct-GGUF/resolve/main/Phi-4-mini-instruct-Q4_K_M.gguf"
)
DEFAULT_WORKER_MODEL_ID = "phi4-mini-Q4_K_M.gguf"
DEFAULT_WORKER_N_CTX = 4096

RELEASE_REPO = "ggml-org/llama.cpp"
RELEASE_API = "https://api.github.com/repos/{repo}/releases/tags/{build}"
RELEASE_DOWNLOAD = "https://github.com/{repo}/releases/download/{build}/{asset}"

#: Known-good digests, keyed by asset name. Verification is enforced for an
#: asset listed here and skipped — loudly — for one that is not, because a
#: fabricated digest is worse than an absent one. Pinning the build is the
#: integrity floor; fill this in when a deployment pins its own.
KNOWN_DIGESTS: dict[str, str] = {}

#: Per (os, arch): the accelerators to try, in preference order, each with the
#: fragment that identifies its asset. Matched against the release's real asset
#: names, case-insensitively — see the module docstring for why this is a
#: pattern and not a filename.
#: Every build archive's name begins with the project; the release also ships
#: `cudart-llama-…`, which is NVIDIA's CUDA runtime redistributable for machines
#: with no CUDA installed — same `bin-<os>-cuda-<ver>-<arch>` tail, no
#: `llama-server` inside. Without this anchor the CUDA patterns matched it first
#: and `outfall init` downloaded 566 MB of CUDA libraries on every GPU machine,
#: then stopped at the unpack check with "contains no llama-server". Measured on
#: a Colab T4 — this box has no AVX2, so it could never reach the CUDA path to
#: find it. The optional middle segment allows for a name with no build id,
#: which upstream already does for the cudart archives.
_LLAMA_BUILD = r"^llama-(?:[\w.]+-)?bin-"

_ASSET_PREFERENCE: dict[tuple[str, str], tuple[tuple[str, str], ...]] = {
    # Within a tier the first match in the release's own asset order wins, which
    # puts cuda-12.8 ahead of cuda-13.4 — the lower CUDA major is the safer
    # pick, because it is the one that runs on an older driver.
    ("linux", "x64"): (
        ("cuda", _LLAMA_BUILD + r"(?:ubuntu|linux)-cu(?:da)?[\w.-]*-x64"),
        ("vulkan", _LLAMA_BUILD + r"(?:ubuntu|linux)-vulkan-x64"),
        ("cpu", _LLAMA_BUILD + r"(?:ubuntu|linux)-x64"),
    ),
    ("linux", "arm64"): (
        ("vulkan", _LLAMA_BUILD + r"(?:ubuntu|linux)-vulkan-arm64"),
        ("cpu", _LLAMA_BUILD + r"(?:ubuntu|linux)-arm64"),
    ),
    # Metal is compiled into the macOS builds; there is no separate asset.
    ("macos", "arm64"): (("metal", _LLAMA_BUILD + r"macos-arm64"),),
    ("macos", "x64"): (("cpu", _LLAMA_BUILD + r"macos-x64"),),
    ("windows", "x64"): (
        ("cuda", _LLAMA_BUILD + r"win-cu(?:da)?[\w.-]*-x64"),
        ("vulkan", _LLAMA_BUILD + r"win-vulkan-x64"),
        ("cpu", _LLAMA_BUILD + r"win-cpu-x64"),
        ("cpu", _LLAMA_BUILD + r"win-x64"),
    ),
    ("windows", "arm64"): (("cpu", _LLAMA_BUILD + r"win-(?:cpu-)?arm64"),),
}

#: Accelerators that need a GPU to be present. Without one they are skipped, so
#: a CPU-only box does not fetch a CUDA build it cannot load.
_GPU_ACCELERATORS = frozenset({"cuda", "vulkan"})

#: Archive suffixes we can unpack. Ordered longest-first so `.tar.gz` is not
#: mistaken for `.gz`.
_ARCHIVE_SUFFIXES = (".tar.gz", ".tar.xz", ".tar.bz2", ".tgz", ".zip")


@dataclass(frozen=True)
class Target:
    """What this machine can run.

    `simd` is the highest x86 SIMD tier the CPU advertises, or None where the
    question does not apply (Apple Silicon, arm64) or cannot be answered on
    this platform. None is not "fine": `unsupported_reason` treats an unknown
    x64 tier as unknown rather than assuming AVX2.
    """

    os: str
    arch: str
    simd: str | None
    gpu: bool
    gpu_name: str | None = None

    def key(self) -> tuple[str, str]:
        return (self.os, self.arch)

    def describe(self) -> str:
        bits = [self.os, self.arch]
        if self.simd:
            bits.append(self.simd)
        bits.append(f"gpu={self.gpu_name or 'yes'}" if self.gpu else "cpu-only")
        return " / ".join(bits)


# ---------------------------------------------------------------------------
# detection
# ---------------------------------------------------------------------------


def _normalise_os(system: str) -> str:
    s = system.strip().lower()
    if s == "darwin":
        return "macos"
    if s.startswith("win"):
        return "windows"
    return s or "unknown"


def _normalise_arch(machine: str) -> str:
    m = machine.strip().lower()
    if m in ("x86_64", "amd64", "x64"):
        return "x64"
    if m in ("arm64", "aarch64"):
        return "arm64"
    return m or "unknown"


def cpu_simd_flags(*, proc_cpuinfo: str | None = None) -> frozenset[str]:
    """x86 SIMD feature flags this CPU advertises, lowercased.

    Linux only, from /proc/cpuinfo. Returns an empty set elsewhere, which
    callers must read as "unknown", never as "absent" — the difference decides
    whether a download is refused or merely unverified.
    """
    text = proc_cpuinfo
    if text is None:
        try:
            with open("/proc/cpuinfo", encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            return frozenset()
    flags: set[str] = set()
    for line in text.splitlines():
        name, _, value = line.partition(":")
        if name.strip().lower() in ("flags", "features"):
            flags.update(tok.lower() for tok in value.split())
    return frozenset(flags)


def _simd_tier(arch: str, flags: frozenset[str]) -> str | None:
    if arch != "x64" or not flags:
        return None
    if "avx512f" in flags:
        return "avx512"
    if "avx2" in flags:
        return "avx2"
    if "avx" in flags:
        return "avx"
    return "none"


def detect_target(
    *,
    gpu: bool = False,
    gpu_name: str | None = None,
    system: str | None = None,
    machine: str | None = None,
    proc_cpuinfo: str | None = None,
) -> Target:
    """Describe this machine. Every input is injectable so tests stay hermetic.

    `gpu` comes from the caller rather than being probed here, so this module
    does not duplicate `hardware.probe()` — and so a test can describe a box it
    is not running on.
    """
    os_name = _normalise_os(system if system is not None else platform.system())
    arch = _normalise_arch(machine if machine is not None else platform.machine())
    flags = cpu_simd_flags(proc_cpuinfo=proc_cpuinfo) if os_name == "linux" else frozenset()
    return Target(
        os=os_name,
        arch=arch,
        simd=_simd_tier(arch, flags),
        gpu=gpu,
        gpu_name=gpu_name,
    )


def unsupported_reason(target: Target) -> str | None:
    """Why no upstream build is *published* for `target`, or None if one is.

    This answers availability, not capability. It used to refuse every x64 CPU
    without AVX2 on the theory that upstream builds are compiled for AVX2/FMA —
    and that stopped being true when llama.cpp began shipping per-microarchitecture
    CPU backends (`libggml-cpu-ivybridge.so` and friends) and dispatching at
    runtime. Measured on the development box (Ivy Bridge, AVX but no AVX2/FMA):
    b11724 loads a model and generates. Predicting from CPU flags refused a
    download that works, so the question "can this machine execute it?" is left
    to `smoke_test`, which runs the binary and classifies a real SIGILL.

    Refusing a *platform* upstream does not publish for is still done here: the
    alternative is fetching ~100 MB to discover there was nothing to fetch.
    """
    if target.key() not in _ASSET_PREFERENCE:
        return (
            f"no upstream llama.cpp build is published for {target.os}/{target.arch}. "
            "Build from source and point OUTFALL_LLAMACPP_BIN at the result."
        )
    return None


# ---------------------------------------------------------------------------
# choosing the asset
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class AssetChoice:
    name: str
    accelerator: str
    url: str


def choose_asset(
    asset_names: Sequence[str],
    target: Target,
    *,
    build: str = PINNED_BUILD,
    repo: str = RELEASE_REPO,
    accelerator: str | None = None,
) -> AssetChoice | None:
    """Pick the best asset for `target` out of a release's real asset list.

    `accelerator` forces one tier — for the case where Vulkan works on a box
    whose GPU we could not detect, or where CUDA is present but broken.
    """
    archives = [n for n in asset_names if n.lower().endswith(_ARCHIVE_SUFFIXES)]
    for accel, fragment in _ASSET_PREFERENCE.get(target.key(), ()):
        if accelerator is not None and accel != accelerator:
            continue
        if accelerator is None and accel in _GPU_ACCELERATORS and not target.gpu:
            continue
        pattern = re.compile(fragment, re.IGNORECASE)
        for name in archives:
            if pattern.search(name):
                return AssetChoice(
                    name=name,
                    accelerator=accel,
                    url=RELEASE_DOWNLOAD.format(repo=repo, build=build, asset=name),
                )
    return None


def _bin_tail(name: str) -> str | None:
    """The `bin-…<archive suffix>` tail shared by a build and its CUDA runtime.

    The pair is not always the same name with a prefix: Linux ships
    `llama-b11724-bin-ubuntu-cuda-12.8-x64.tar.gz` and
    `cudart-llama-b11724-bin-ubuntu-cuda-12.8-x64.tar.gz`, while Windows drops
    the build id from the companion (`cudart-llama-bin-win-cuda-12.4-x64.zip`).
    Everything from `bin-` onward is identical, so that is what is matched.
    """
    match = re.search(r"(bin-.*)$", name, re.IGNORECASE)
    return match.group(1) if match else None


def choose_companion_asset(
    asset_names: Sequence[str],
    choice: AssetChoice,
    *,
    build: str = PINNED_BUILD,
    repo: str = RELEASE_REPO,
) -> AssetChoice | None:
    """The CUDA runtime to unpack beside a CUDA build, if the release ships one.

    The build archive links `libcudart`/`libcublas` and does not contain them;
    upstream publishes them separately as `cudart-llama-…` and expects both
    unpacked into one directory. `None` means the release publishes no companion
    for this build — the device probe then decides whether the build works,
    since a machine with its own CUDA installation may not need one.
    """
    if choice.accelerator != "cuda":
        return None
    tail = _bin_tail(choice.name)
    if tail is None:
        return None
    for name in asset_names:
        if not name.lower().startswith("cudart-llama-"):
            continue
        if not name.lower().endswith(_ARCHIVE_SUFFIXES):
            continue
        if _bin_tail(name) == tail:
            return AssetChoice(
                name=name,
                accelerator="cuda",
                url=RELEASE_DOWNLOAD.format(repo=repo, build=build, asset=name),
            )
    return None


async def list_release_assets(
    http: httpx.AsyncClient,
    *,
    build: str = PINNED_BUILD,
    repo: str = RELEASE_REPO,
) -> list[str]:
    """Asset names published for a pinned release tag.

    Raises `httpx.HTTPError` on a transport failure and returns an empty list
    for a release that exists but publishes nothing, so a caller can tell
    "could not ask" from "nothing there".
    """
    url = RELEASE_API.format(repo=repo, build=build)
    response = await http.get(url, headers={"accept": "application/vnd.github+json"})
    response.raise_for_status()
    body = response.json()
    assets = body.get("assets") if isinstance(body, dict) else None
    if not isinstance(assets, list):
        return []
    return [str(a["name"]) for a in assets if isinstance(a, dict) and a.get("name")]


# ---------------------------------------------------------------------------
# proving a binary before adopting it
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Smoke:
    """The outcome of executing a candidate binary."""

    ok: bool
    reason: str
    returncode: int | None = None


#: Substrings that mean the binary could not be loaded at all, whatever it
#: exited with. From docs/FAILURES.md: the quantiser probe had to distinguish a
#: loader failure from a tool that simply exits 1 on --help.
_LOADER_ERRORS = (
    "error while loading shared libraries",
    "cannot open shared object file",
    "is not a valid win32 application",
    "dyld: library not loaded",
    "symbol not found",
)

#: Anything a working llama-server prints for --version. Checked because exit
#: status is not the signal: --version and --help legitimately exit non-zero on
#: some builds, while an empty success tells us nothing ran.
_VERSION_MARKERS = ("version", "build", "llama", "usage")


def classify_smoke(returncode: int | None, output: str) -> Smoke:
    """Turn a `--version` run into a verdict. Pure, so the rules are testable.

    The three failures that matter are distinguished because they need
    different answers from the user: a build for a newer CPU, a missing shared
    library, and a binary that is not executable at all.
    """
    text = output.lower()

    for marker in _LOADER_ERRORS:
        if marker in text:
            return Smoke(
                ok=False,
                reason=f"the binary could not be loaded: {marker}",
                returncode=returncode,
            )

    # A process killed by a signal is reported as a negative return code.
    # SIGILL (4) is the AVX2-on-a-pre-Haswell-CPU death, and it is the reason
    # this smoke test exists at all.
    if returncode is not None and returncode < 0:
        signo = -returncode
        if signo == 4:
            return Smoke(
                ok=False,
                reason=(
                    "the binary died with SIGILL (illegal instruction): it was compiled for "
                    "CPU features this machine does not have. Build from source with "
                    "-DGGML_AVX2=OFF -DGGML_FMA=OFF."
                ),
                returncode=returncode,
            )
        return Smoke(
            ok=False,
            reason=f"the binary was killed by signal {signo}",
            returncode=returncode,
        )

    if any(marker in text for marker in _VERSION_MARKERS):
        # Deliberately not `returncode == 0`: some builds exit 1 from --version.
        # It printed what a working binary prints, so it ran.
        first_line = output.strip().splitlines()[0][:200] if output.strip() else "ran"
        return Smoke(ok=True, reason=first_line, returncode=returncode)

    if returncode == 0:
        return Smoke(
            ok=False,
            reason="the binary exited 0 but printed nothing a llama-server prints — wrong file?",
            returncode=returncode,
        )
    return Smoke(
        ok=False,
        reason=f"the binary exited {returncode} with no recognisable output: {output.strip()[:200]!r}",
        returncode=returncode,
    )


async def smoke_test(binary: str, *, timeout: float = 20.0) -> Smoke:
    """Execute `binary --version` and classify what happened.

    Never raises for a bad binary: an unusable candidate is a verdict, not an
    exception, because the caller's next move is to try another one.
    """
    run = await _run_capture(binary, "--version", timeout=timeout)
    if run.error is not None:
        return Smoke(ok=False, reason=run.error)
    return classify_smoke(run.returncode, run.output)


@dataclass(frozen=True)
class _Run:
    """One candidate execution. `error` is how it failed to run, not what it printed."""

    returncode: int | None = None
    output: str = ""
    error: str | None = None


async def _run_capture(binary: str, *args: str, timeout: float) -> _Run:
    """Run a candidate with `args` and capture stdout+stderr, never raising.

    Its own process group, so a hung candidate can be killed whole. Killing
    only the leader leaves its children holding the stdout pipe, and the wait
    below then blocks for as long as the *child* runs — a 0.5s timeout took 30s
    before this was here.
    """
    if not os.path.isfile(binary):
        return _Run(error=f"{binary} is not a file")
    try:
        proc = await asyncio.create_subprocess_exec(
            binary,
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            start_new_session=True,
        )
    except OSError as err:
        return _Run(error=f"{binary} could not be executed: {err}")
    try:
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except TimeoutError:
        await _kill_tree(proc)
        return _Run(error=f"{binary} {' '.join(args)} did not finish within {timeout:g}s")
    return _Run(returncode=proc.returncode, output=(stdout or b"").decode("utf-8", "replace"))


# ---------------------------------------------------------------------------
# proving the accelerator, not just liveness
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Device:
    """One line of `llama-server --list-devices`, split into backend and text."""

    backend: str
    label: str


@dataclass(frozen=True)
class DeviceCheck:
    """Whether the runtime exposes the accelerator its build was chosen for.

    `probed` distinguishes "asked and the answer was yes" from "there was no
    accelerator to ask about", which is the difference between a CUDA build
    proved on this machine and a CPU build that has nothing to prove.
    """

    ok: bool
    reason: str
    devices: tuple[Device, ...] = ()
    probed: bool = False


#: What each accelerator's devices are called in `--list-devices` output. The
#: names come from each backend: `CUDA0: …`, `Vulkan0: …`, and `MTL0: …` for
#: Metal (the backend is called MTL upstream, not "Metal").
_ACCELERATOR_BACKENDS: dict[str, tuple[str, ...]] = {
    "cuda": ("cuda",),
    "vulkan": ("vulkan",),
    "metal": ("metal", "mtl"),
}

#: How each accelerator is spelled in a message to a person.
_ACCELERATOR_LABELS = {"cuda": "CUDA", "vulkan": "Vulkan", "metal": "Metal"}


def parse_devices(output: str) -> list[Device]:
    """Devices from `llama-server --list-devices`.

    The build prints a header, then one `NAME[<n>]: description` line per
    device, or `(none)` when no backend loaded. Only lines after the header are
    read, so unrelated output cannot invent a device.
    """
    devices: list[Device] = []
    after_header = False
    for raw in output.splitlines():
        line = raw.strip()
        if not after_header:
            after_header = "available devices" in line.lower()
            continue
        if not line or line.startswith("("):
            continue
        match = re.match(r"([A-Za-z][A-Za-z0-9_-]*?)\d*:\s*(.*)$", line)
        if match is None:
            continue
        devices.append(Device(backend=match.group(1).lower(), label=line))
    return devices


def check_devices(accelerator: str, devices: Sequence[Device], *, output: str = "") -> DeviceCheck:
    """Does the runtime see a device of the kind the build was chosen for?

    Pure. A CPU build has nothing to prove, so it passes without a probe — the
    check exists because an accelerated build that cannot load its backend
    falls back to the CPU *silently*, and both `--version` and a completion
    still succeed.
    """
    wanted = _ACCELERATOR_BACKENDS.get(accelerator)
    if wanted is None:
        return DeviceCheck(ok=True, reason="no accelerator to prove")
    matching = tuple(d for d in devices if d.backend in wanted)
    if matching:
        return DeviceCheck(
            ok=True,
            reason=", ".join(d.label for d in matching),
            devices=tuple(devices),
            probed=True,
        )
    seen = ", ".join(d.label for d in devices) if devices else (output.strip() or "nothing")
    label = _ACCELERATOR_LABELS.get(accelerator, accelerator)
    if accelerator == "cuda":
        hint = (
            "the CUDA build links libcudart and libcublas, which upstream publishes "
            "separately as cudart-llama-… and expects unpacked beside llama-server; "
            "without them the backend cannot load and llama.cpp would run on the CPU "
            "without saying so"
        )
    else:
        hint = f"the {label} backend did not load"
    return DeviceCheck(
        ok=False,
        reason=(
            f"a {label} build was chosen, but llama.cpp reports no {label} device — "
            f"{hint}. `llama-server --list-devices` said: {seen!r}"
        ),
        devices=tuple(devices),
    )


async def probe_accelerator(binary: str, accelerator: str, *, timeout: float = 60.0) -> DeviceCheck:
    """Ask the runtime which devices it actually sees, and judge the answer.

    `--list-devices` is the only cheap question that distinguishes "this build
    loaded its GPU backend" from "this build is on the CPU and will not say
    so". It does not initialise a model, so it costs a fraction of a second.
    """
    if accelerator not in _ACCELERATOR_BACKENDS:
        return DeviceCheck(ok=True, reason="no accelerator to prove")
    run = await _run_capture(binary, "--list-devices", timeout=timeout)
    if run.error is not None:
        label = _ACCELERATOR_LABELS.get(accelerator, accelerator)
        return DeviceCheck(
            ok=False,
            reason=f"could not ask the {label} build which devices it sees: {run.error}",
            probed=True,
        )
    return check_devices(
        accelerator,
        parse_devices(run.output),
        output=run.output or f"no output (exit {run.returncode})",
    )


def tree_accelerator(tree: str) -> str | None:
    """Which accelerator a cached runtime tree was built for, from its libraries.

    A tree a previous run downloaded has no record of the asset it came from,
    so the backend shared library is the evidence: `libggml-cuda.so` means this
    is a CUDA build whatever the machine reports today.
    """
    names: list[str] = []
    for _dirpath, _dirnames, filenames in os.walk(tree):
        names.extend(name.lower() for name in filenames)
    joined = "\n".join(names)
    for accelerator, fragments in (
        ("cuda", ("ggml-cuda",)),
        ("vulkan", ("ggml-vulkan",)),
        ("metal", ("ggml-metal",)),
    ):
        if any(fragment in joined for fragment in fragments):
            return accelerator
    return None


async def _kill_tree(proc: asyncio.subprocess.Process) -> None:
    """Kill a candidate and everything it started, then reap it.

    `proc.kill()` alone signals the leader only. A binary that forked before
    hanging would keep running, keep the pipes open, and keep the event loop
    waiting on them at shutdown.
    """
    if hasattr(os, "killpg"):
        with contextlib.suppress(OSError):
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    with contextlib.suppress(OSError, ProcessLookupError):
        proc.kill()
    with contextlib.suppress(TimeoutError):
        await asyncio.wait_for(proc.wait(), timeout=2.0)


# ---------------------------------------------------------------------------
# where a binary may already be
# ---------------------------------------------------------------------------

#: Paths brew and winget install `llama-server` to. Checked after PATH so a
#: user who manages their own runtime keeps it, and before any download.
_SYSTEM_HINTS = (
    "/opt/homebrew/bin/llama-server",  # brew, Apple Silicon
    "/usr/local/bin/llama-server",  # brew, Intel mac + manual installs
    "/home/linuxbrew/.linuxbrew/bin/llama-server",  # brew on Linux
)


def system_candidates(
    *,
    env: dict[str, str] | None = None,
    hints: Sequence[str] | None = None,
) -> list[str]:
    """Existing `llama-server` binaries, most-explicitly-chosen first.

    `OUTFALL_LLAMACPP_BIN` wins over everything: a user who set it has already
    answered this question, and silently preferring a download would override
    them.

    `env` governs PATH lookup as well as the variable, and `hints` replaces the
    package-manager locations — without both, a test's result would depend on
    whether the machine running it happens to have llama.cpp installed.
    """
    environ = os.environ if env is None else env
    search_path = environ.get("PATH")
    out: list[str] = []

    explicit = environ.get("OUTFALL_LLAMACPP_BIN")
    if explicit:
        resolved = explicit if os.path.isfile(explicit) else shutil.which(explicit, path=search_path)
        if resolved:
            out.append(resolved)

    on_path = shutil.which("llama-server", path=search_path)
    if on_path:
        out.append(on_path)

    out.extend(p for p in (_SYSTEM_HINTS if hints is None else hints) if os.path.isfile(p))

    seen: set[str] = set()
    unique: list[str] = []
    for path in out:
        real = os.path.realpath(path)
        if real not in seen:
            seen.add(real)
            unique.append(path)
    return unique


def runtime_dir(*, build: str = PINNED_BUILD, root: str | None = None) -> str:
    """Where a downloaded runtime for `build` lives.

    Keyed by build, so changing the pin does not overwrite a runtime a previous
    measurement was taken on.
    """
    base = root or os.environ.get("OUTFALL_RUNTIME_DIR") or "~/.outfall/runtime"
    return os.path.join(os.path.expanduser(base), "llama.cpp", build)


def find_server_binary(tree: str) -> str | None:
    """Locate `llama-server` inside an extracted release tree.

    Release archives have put it at the root and under `build/bin/` at
    different times, so the layout is searched rather than assumed.
    """
    names = ("llama-server", "llama-server.exe")
    for dirpath, _dirnames, filenames in os.walk(tree):
        for name in names:
            if name in filenames:
                return os.path.join(dirpath, name)
    return None


# ---------------------------------------------------------------------------
# fetching and unpacking
# ---------------------------------------------------------------------------

#: A runtime archive is tens to hundreds of MB; a CUDA one can approach 2 GB.
#: 4 GiB is far beyond any real asset and stops a redirected or wrong URL from
#: filling the disk.
MAX_ARCHIVE_BYTES = 4 * 1024 * 1024 * 1024

ProgressFn = Callable[[int, str], None]


class AcquireFailed(Exception):
    """A step of the acquisition failed with something worth showing a user."""


def _sha256_of(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1024 * 256):
            digest.update(chunk)
    return digest.hexdigest()


async def download_asset(
    http: httpx.AsyncClient,
    url: str,
    dest: str,
    *,
    expected_sha256: str | None = None,
    on_progress: ProgressFn | None = None,
) -> str:
    """Stream `url` to `dest`, size-capped, and verify a digest when we have one.

    Writes to `dest.part` and renames on success, so an interrupted download
    never looks like a complete runtime to the next run. That is the same trap
    `docs/FAILURES.md` records from the other direction: a file that was
    *present* but truncated, reported as `file too short` by a loader rather
    than as a failed download.
    """
    os.makedirs(os.path.dirname(dest) or ".", exist_ok=True)
    tmp = f"{dest}.part"
    digest = hashlib.sha256()
    written = 0
    try:
        async with http.stream("GET", url, follow_redirects=True) as response:
            response.raise_for_status()
            declared = int(response.headers.get("content-length") or 0)
            if declared and declared > MAX_ARCHIVE_BYTES:
                raise AcquireFailed(f"{url} declares {declared} bytes, over the {MAX_ARCHIVE_BYTES} cap")
            with open(tmp, "wb") as f:
                async for chunk in response.aiter_bytes(1024 * 256):
                    written += len(chunk)
                    if written > MAX_ARCHIVE_BYTES:
                        raise AcquireFailed(f"{url} exceeded the {MAX_ARCHIVE_BYTES} byte cap mid-stream")
                    digest.update(chunk)
                    f.write(chunk)
                    if on_progress and declared:
                        on_progress(int(written * 100 / declared), f"{written // (1024 * 1024)} MB")
        if declared and written < declared:
            raise AcquireFailed(f"{url} ended early: {written} of {declared} bytes")
        got = digest.hexdigest()
        if expected_sha256 and got != expected_sha256:
            raise AcquireFailed(
                f"digest mismatch for {os.path.basename(dest)}: expected {expected_sha256}, got {got}"
            )
        os.replace(tmp, dest)
        return got
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _is_within(root: str, candidate: str) -> bool:
    root_real = os.path.realpath(root)
    cand_real = os.path.realpath(candidate)
    return cand_real == root_real or cand_real.startswith(root_real + os.sep)


def safe_extract(archive: str, dest: str) -> None:
    """Unpack `archive` into `dest`, refusing any member that escapes it.

    An archive is untrusted input even from a pinned release: a member named
    `../../.ssh/authorized_keys` or an absolute path would otherwise be written
    wherever it asked. Links are checked too — a symlink pointing out of the
    tree turns a later write into a write anywhere.
    """
    os.makedirs(dest, exist_ok=True)
    lower = archive.lower()
    if lower.endswith(".zip"):
        with zipfile.ZipFile(archive) as zf:
            for member in zf.namelist():
                target = os.path.join(dest, member)
                if not _is_within(dest, target):
                    raise AcquireFailed(f"archive member escapes the destination: {member!r}")
            zf.extractall(dest)
        return
    if any(lower.endswith(suffix) for suffix in (".tar.gz", ".tgz", ".tar.xz", ".tar.bz2", ".tar")):
        with tarfile.open(archive) as tf:
            for entry in tf.getmembers():
                target = os.path.join(dest, entry.name)
                if not _is_within(dest, target):
                    raise AcquireFailed(f"archive member escapes the destination: {entry.name!r}")
                if entry.islnk() or entry.issym():
                    link_target = os.path.join(dest, os.path.dirname(entry.name), entry.linkname)
                    if not _is_within(dest, link_target):
                        raise AcquireFailed(f"archive link escapes the destination: {entry.name!r}")
            # `filter="data"` refuses absolute paths, traversal and device
            # nodes. The containment check above is kept anyway: it is cheap,
            # and it names the offending member instead of raising from inside
            # tarfile.
            tf.extractall(dest, filter="data")
        return
    raise AcquireFailed(f"unsupported archive format: {os.path.basename(archive)}")


# ---------------------------------------------------------------------------
# acquisition
# ---------------------------------------------------------------------------


@dataclass
class Acquisition:
    """What `acquire` settled on, and everything it rejected getting there.

    `tried` is not decoration. The failure mode this whole module exists to
    prevent is a binary adopted without being run, so when nothing works the
    user needs to see which candidates were considered and why each was
    refused — not a single "llama-server not found".
    """

    ok: bool
    binary: str | None = None
    source: str | None = None
    accelerator: str | None = None
    build: str | None = None
    digest: str | None = None
    digest_verified: bool = False
    companion: str | None = None
    accelerator_verified: bool = False
    devices: list[str] = field(default_factory=list)
    reason: str | None = None
    tried: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "binary": self.binary,
            "source": self.source,
            "accelerator": self.accelerator,
            "acceleratorVerified": self.accelerator_verified,
            "devices": list(self.devices),
            "companion": self.companion,
            "build": self.build,
            "digest": self.digest,
            "digestVerified": self.digest_verified,
            "reason": self.reason,
            "tried": list(self.tried),
        }


@dataclass(frozen=True)
class _AcceleratorProof:
    """The device verdict, and the companion archive installed to reach it."""

    check: DeviceCheck
    companion: str | None = None


#: Files inside a CUDA runtime archive that must end up where the dynamic
#: loader looks: `$ORIGIN` of libggml-cuda.so on Linux, the executable's own
#: directory on Windows.
_RUNTIME_LIBRARY_PREFIXES = ("libcudart", "cudart", "libcublas", "cublas")


def _runtime_loader_dirs(tree: str, binary: str) -> list[str]:
    """Directories the loader searches for the CUDA runtime: the binary's first, then the backend's."""
    binary_dir = os.path.dirname(binary)
    dirs = {binary_dir}
    for dirpath, _dirnames, filenames in os.walk(tree):
        if any(name.lower() in ("libggml-cuda.so", "ggml-cuda.dll") for name in filenames):
            dirs.add(dirpath)
    return [binary_dir, *sorted(dirs - {binary_dir})]


def install_companion(archive: str, tree: str, binary: str) -> list[str]:
    """Unpack a CUDA runtime archive and place its libraries where the loader looks.

    The companion is wrapped in its own directory (`cudart-llama-b11724-…/`), so
    extracting it beside the build leaves the libraries in a *sibling* of
    `libggml-cuda.so` — and `$ORIGIN` does not look there. The T4 needed
    `LD_LIBRARY_PATH` pointing into that sibling to see them; unpacking both
    archives into one parent is not enough. The libraries are moved next to the
    backend and the executable instead, so nothing at launch needs an
    environment variable and the archive is not duplicated on disk (it is
    ~594 MB, and a copy would double the peak).

    The archive is consumed: it is deleted once unpacked, successfully or not.
    Returns the directories written to, so the caller can say what it did.
    """
    staging = f"{archive}.unpacked"
    shutil.rmtree(staging, ignore_errors=True)
    try:
        safe_extract(archive, staging)
        Path(archive).unlink(missing_ok=True)
        source = None
        for dirpath, _dirnames, filenames in os.walk(staging):
            if any(name.lower().startswith(_RUNTIME_LIBRARY_PREFIXES) for name in filenames):
                source = dirpath
                break
        if source is None:
            raise AcquireFailed(f"{os.path.basename(archive)} contains no CUDA runtime libraries")

        primary, *rest = _runtime_loader_dirs(tree, binary)
        moved: list[str] = []
        for name in os.listdir(source):
            src = os.path.join(source, name)
            if not os.path.isfile(src):
                continue
            dest = os.path.join(primary, name)
            with contextlib.suppress(FileNotFoundError):
                os.unlink(dest)
            shutil.move(src, dest)
            moved.append(name)
        for target in rest:
            for name in moved:
                shutil.copy2(os.path.join(primary, name), os.path.join(target, name))
        return [primary, *rest]
    finally:
        shutil.rmtree(staging, ignore_errors=True)


async def _ensure_accelerator(
    client: httpx.AsyncClient,
    names: Sequence[str],
    choice: AssetChoice,
    binary: str,
    cache: str,
    *,
    build: str,
    repo: str,
    on_progress: ProgressFn | None,
) -> _AcceleratorProof:
    """Prove an accelerated build sees its device, fetching the CUDA runtime if not.

    The CUDA runtime is ~594 MB, so it is only fetched when the first probe says
    the device is missing — a machine with its own CUDA installation never pays
    for it, and a machine without one gets the archive that makes the build it
    already downloaded work.
    """
    if choice.accelerator not in _ACCELERATOR_BACKENDS:
        return _AcceleratorProof(DeviceCheck(ok=True, reason="no accelerator to prove"))

    check = await probe_accelerator(binary, choice.accelerator)
    if check.ok or choice.accelerator != "cuda":
        return _AcceleratorProof(check)

    companion = choose_companion_asset(names, choice, build=build, repo=repo)
    if companion is None:
        # No companion published: the machine may have its own CUDA runtime, and
        # the probe above has already answered whether it does.
        return _AcceleratorProof(check)

    def companion_progress(pct: int, detail: str) -> None:
        if on_progress is not None:
            on_progress(pct, f"CUDA runtime: {detail}")

    expected = KNOWN_DIGESTS.get(companion.name)
    if expected is None and on_progress is not None:
        on_progress(
            0,
            f"no pinned digest for {companion.name} — verifying size only "
            "(add one to KNOWN_DIGESTS to enforce it)",
        )

    archive = os.path.join(cache, companion.name)
    try:
        await download_asset(
            client,
            companion.url,
            archive,
            expected_sha256=expected,
            on_progress=companion_progress,
        )
        install_companion(archive, cache, binary)
    except (AcquireFailed, httpx.HTTPError, tarfile.TarError, zipfile.BadZipFile, OSError) as err:
        return _AcceleratorProof(
            DeviceCheck(
                ok=False,
                reason=f"the CUDA runtime {companion.name} could not be installed beside the build: {err}",
                probed=True,
            ),
            companion.name,
        )
    finally:
        Path(archive).unlink(missing_ok=True)

    return _AcceleratorProof(await probe_accelerator(binary, "cuda"), companion.name)


async def acquire(
    target: Target,
    *,
    http: httpx.AsyncClient | None = None,
    build: str = PINNED_BUILD,
    repo: str = RELEASE_REPO,
    accelerator: str | None = None,
    root: str | None = None,
    allow_download: bool = True,
    env: dict[str, str] | None = None,
    hints: Sequence[str] | None = None,
    on_progress: ProgressFn | None = None,
) -> Acquisition:
    """Find a `llama-server` this machine can actually run *and* accelerate on.

    In order: a binary the user already has, a runtime we downloaded before,
    then the pinned release. Every candidate passes `smoke_test` before it is
    adopted, and an accelerated build also has to show the device it was chosen
    for — a CUDA build that cannot load its runtime runs on the CPU and says
    nothing, which is the failure this gate exists for.
    """
    tried: list[str] = []

    async def first_working(paths: Sequence[str], source: str) -> Acquisition | None:
        for path in paths:
            smoke = await smoke_test(path)
            if smoke.ok:
                return Acquisition(
                    ok=True,
                    binary=path,
                    source=source,
                    accelerator=accelerator,
                    build=build if source == "cached" else None,
                    reason=smoke.reason,
                    tried=list(tried),
                )
            tried.append(f"{path} ({source}): {smoke.reason}")
        return None

    # 1. the user's own binary, which may be the only one that runs here.
    found = await first_working(system_candidates(env=env, hints=hints), "system")
    if found is not None:
        return found

    # 2. a runtime a previous run downloaded and proved.
    cache = runtime_dir(build=build, root=root)
    cached = find_server_binary(cache) if os.path.isdir(cache) else None
    if cached is not None:
        smoke = await smoke_test(cached)
        cached_accel = accelerator or tree_accelerator(cache)
        cached_proof = DeviceCheck(ok=True, reason="no accelerator to prove")
        if smoke.ok and cached_accel in _ACCELERATOR_BACKENDS:
            cached_proof = await probe_accelerator(cached, cached_accel)
        if smoke.ok and cached_proof.ok:
            return Acquisition(
                ok=True,
                binary=cached,
                source="cached",
                accelerator=cached_accel,
                build=build,
                accelerator_verified=cached_proof.probed,
                devices=[d.label for d in cached_proof.devices],
                reason=smoke.reason,
                tried=list(tried),
            )
        tried.append(f"{cached} (cached): {smoke.reason if not smoke.ok else cached_proof.reason}")
        # An accelerated tree whose device cannot be seen is not adopted; the
        # download path below re-unpacks the build and can add the companion.

    if not allow_download:
        return Acquisition(
            ok=False,
            reason="no usable llama-server was found and downloading is disabled",
            tried=tried,
        )

    # 3. the pinned release — but only if a build for this machine exists.
    blocked = unsupported_reason(target)
    if blocked is not None:
        return Acquisition(ok=False, reason=blocked, tried=tried)

    client = http or httpx.AsyncClient(timeout=httpx.Timeout(connect=15.0, read=None, write=60.0, pool=15.0))
    try:
        try:
            names = await list_release_assets(client, build=build, repo=repo)
        except httpx.HTTPError as err:
            return Acquisition(
                ok=False,
                reason=f"could not read the llama.cpp {build} release listing: {err}",
                tried=tried,
            )
        if not names:
            return Acquisition(
                ok=False,
                reason=f"the llama.cpp {build} release publishes no assets",
                tried=tried,
            )

        choice = choose_asset(names, target, build=build, repo=repo, accelerator=accelerator)
        if choice is None:
            return Acquisition(
                ok=False,
                reason=(
                    f"no asset in llama.cpp {build} matches {target.describe()}. "
                    f"The release contains: {', '.join(sorted(names)[:12])}"
                ),
                tried=tried,
            )

        expected = KNOWN_DIGESTS.get(choice.name)
        if expected is None and on_progress is not None:
            on_progress(
                0,
                f"no pinned digest for {choice.name} — verifying size only "
                "(add one to KNOWN_DIGESTS to enforce it)",
            )

        archive = os.path.join(cache, choice.name)
        try:
            digest = await download_asset(
                client,
                choice.url,
                archive,
                expected_sha256=expected,
                on_progress=on_progress,
            )
            safe_extract(archive, cache)
        except (AcquireFailed, httpx.HTTPError, tarfile.TarError, zipfile.BadZipFile, OSError) as err:
            return Acquisition(ok=False, reason=f"{choice.name}: {err}", tried=tried)
        finally:
            Path(archive).unlink(missing_ok=True)

        binary = find_server_binary(cache)
        if binary is None:
            return Acquisition(
                ok=False,
                reason=f"{choice.name} unpacked but contains no llama-server",
                tried=tried,
            )
        with contextlib.suppress(OSError):
            os.chmod(binary, os.stat(binary).st_mode | 0o755)

        smoke = await smoke_test(binary)
        if not smoke.ok:
            tried.append(f"{binary} (downloaded): {smoke.reason}")
            label = _ACCELERATOR_LABELS.get(choice.accelerator, choice.accelerator)
            return Acquisition(
                ok=False,
                reason=(
                    f"the {build} {label} build downloaded but does not run here: "
                    f"{smoke.reason}"
                ),
                tried=tried,
            )

        proof = await _ensure_accelerator(
            client,
            names,
            choice,
            binary,
            cache,
            build=build,
            repo=repo,
            on_progress=on_progress,
        )
        if not proof.check.ok:
            tried.append(f"{binary} (downloaded): {proof.check.reason}")
            return Acquisition(ok=False, reason=proof.check.reason, tried=tried)

        return Acquisition(
            ok=True,
            binary=binary,
            source="downloaded",
            accelerator=choice.accelerator,
            build=build,
            digest=digest,
            digest_verified=expected is not None,
            companion=proof.companion,
            accelerator_verified=proof.check.probed,
            devices=[d.label for d in proof.check.devices],
            reason=smoke.reason,
            tried=tried,
        )
    finally:
        if http is None:
            await client.aclose()


__all__ = [
    "DEFAULT_WORKER_MODEL_ID",
    "DEFAULT_WORKER_MODEL_URL",
    "DEFAULT_WORKER_N_CTX",
    "KNOWN_DIGESTS",
    "MAX_ARCHIVE_BYTES",
    "PINNED_BUILD",
    "RELEASE_DOWNLOAD",
    "RELEASE_REPO",
    "AcquireFailed",
    "Acquisition",
    "AssetChoice",
    "Device",
    "DeviceCheck",
    "Smoke",
    "Target",
    "acquire",
    "check_devices",
    "choose_asset",
    "choose_companion_asset",
    "classify_smoke",
    "cpu_simd_flags",
    "detect_target",
    "download_asset",
    "find_server_binary",
    "install_companion",
    "list_release_assets",
    "parse_devices",
    "probe_accelerator",
    "runtime_dir",
    "safe_extract",
    "smoke_test",
    "system_candidates",
    "tree_accelerator",
    "unsupported_reason",
]
