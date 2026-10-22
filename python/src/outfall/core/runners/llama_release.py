"""Acquiring `llama-server` — the price of one runner, paid deliberately.

One runner means outfall owns the binary matrix: OS × architecture ×
accelerator × SIMD level (docs/ROADMAP.md §1). This module is that ownership,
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
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import platform
import re
import shutil
import signal
from collections.abc import Sequence
from dataclasses import dataclass

import httpx

#: The llama.cpp build the product runs. Shared with the codespace host so both
#: serve the worker on the same runtime; a measurement on one therefore means
#: something on the other.
PINNED_BUILD = "b11724"

RELEASE_REPO = "ggml-org/llama.cpp"
RELEASE_API = "https://api.github.com/repos/{repo}/releases/tags/{build}"
RELEASE_DOWNLOAD = "https://github.com/{repo}/releases/download/{build}/{asset}"

#: Known-good digests, keyed by asset name. Verification is enforced for an
#: asset listed here and skipped — loudly — for one that is not, because a
#: fabricated digest is worse than an absent one. Pinning the build is the
#: integrity floor; fill this in when a deployment pins its own.
KNOWN_DIGESTS: dict[str, str] = {}

#: Upstream x64 builds enable AVX2 and FMA. A pre-Haswell CPU will take
#: SIGILL on the first kernel, so there is nothing to download for it.
_X64_SIMD_FLOOR = ("avx2", "avx512f")

#: Per (os, arch): the accelerators to try, in preference order, each with the
#: fragment that identifies its asset. Matched against the release's real asset
#: names, case-insensitively — see the module docstring for why this is a
#: pattern and not a filename.
_ASSET_PREFERENCE: dict[tuple[str, str], tuple[tuple[str, str], ...]] = {
    ("linux", "x64"): (
        ("cuda", r"bin-(?:ubuntu|linux)-cu(?:da)?[\w.-]*-x64"),
        ("vulkan", r"bin-(?:ubuntu|linux)-vulkan-x64"),
        ("cpu", r"bin-(?:ubuntu|linux)-x64"),
    ),
    ("linux", "arm64"): (
        ("vulkan", r"bin-(?:ubuntu|linux)-vulkan-arm64"),
        ("cpu", r"bin-(?:ubuntu|linux)-arm64"),
    ),
    # Metal is compiled into the macOS builds; there is no separate asset.
    ("macos", "arm64"): (("metal", r"bin-macos-arm64"),),
    ("macos", "x64"): (("cpu", r"bin-macos-x64"),),
    ("windows", "x64"): (
        ("cuda", r"bin-win-cu(?:da)?[\w.-]*-x64"),
        ("vulkan", r"bin-win-vulkan-x64"),
        ("cpu", r"bin-win-cpu-x64"),
        ("cpu", r"bin-win-x64"),
    ),
    ("windows", "arm64"): (("cpu", r"bin-win-(?:cpu-)?arm64"),),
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
    """Why no upstream build can serve `target`, or None if one can.

    Refusing here is the point: the alternative is fetching ~100 MB and
    discovering it at the first matrix multiply, as SIGILL, inside a server the
    user just launched.
    """
    if target.key() not in _ASSET_PREFERENCE:
        return (
            f"no upstream llama.cpp build is published for {target.os}/{target.arch}. "
            "Build from source and point OUTFALL_LLAMACPP_BIN at the result."
        )
    if target.arch == "x64" and target.simd in ("avx", "none"):
        return (
            f"upstream llama.cpp x64 builds are compiled with AVX2 and FMA, and this CPU "
            f"reports {target.simd!r} — a downloaded binary would die with SIGILL on its "
            "first kernel. Build from source with -DGGML_AVX2=OFF -DGGML_FMA=OFF, or set "
            "OUTFALL_LLAMACPP_BIN to a binary that already runs here."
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
    if not os.path.isfile(binary):
        return Smoke(ok=False, reason=f"{binary} is not a file")
    try:
        proc = await asyncio.create_subprocess_exec(
            binary,
            "--version",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            # Its own process group, so a hung candidate can be killed whole.
            # Killing only the leader leaves its children holding the stdout
            # pipe, and the wait below then blocks for as long as the *child*
            # runs — a 0.5s timeout took 30s before this was here.
            start_new_session=True,
        )
    except OSError as err:
        return Smoke(ok=False, reason=f"{binary} could not be executed: {err}")
    try:
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
    except TimeoutError:
        await _kill_tree(proc)
        return Smoke(
            ok=False,
            reason=f"{binary} --version did not finish within {timeout:g}s",
        )
    return classify_smoke(proc.returncode, (stdout or b"").decode("utf-8", "replace"))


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


def system_candidates(*, env: dict[str, str] | None = None) -> list[str]:
    """Existing `llama-server` binaries, most-explicitly-chosen first.

    `OUTFALL_LLAMACPP_BIN` wins over everything: a user who set it has already
    answered this question, and silently preferring a download would override
    them.
    """
    environ = os.environ if env is None else env
    out: list[str] = []

    explicit = environ.get("OUTFALL_LLAMACPP_BIN")
    if explicit:
        resolved = explicit if os.path.isfile(explicit) else shutil.which(explicit)
        if resolved:
            out.append(resolved)

    on_path = shutil.which("llama-server")
    if on_path:
        out.append(on_path)

    out.extend(p for p in _SYSTEM_HINTS if os.path.isfile(p))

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


__all__ = [
    "KNOWN_DIGESTS",
    "PINNED_BUILD",
    "RELEASE_DOWNLOAD",
    "RELEASE_REPO",
    "AssetChoice",
    "Smoke",
    "Target",
    "choose_asset",
    "classify_smoke",
    "cpu_simd_flags",
    "detect_target",
    "find_server_binary",
    "list_release_assets",
    "runtime_dir",
    "smoke_test",
    "system_candidates",
    "unsupported_reason",
]
