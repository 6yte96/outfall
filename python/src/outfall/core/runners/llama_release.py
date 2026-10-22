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

#: Upstream x64 builds enable AVX2 and FMA. A pre-Haswell CPU will take
#: SIGILL on the first kernel, so there is nothing to download for it.
_X64_SIMD_FLOOR = ("avx2", "avx512f")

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
    reason: str | None = None
    tried: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "binary": self.binary,
            "source": self.source,
            "accelerator": self.accelerator,
            "build": self.build,
            "digest": self.digest,
            "digestVerified": self.digest_verified,
            "reason": self.reason,
            "tried": list(self.tried),
        }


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
    """Find a `llama-server` this machine can actually run.

    In order: a binary the user already has, a runtime we downloaded before,
    then the pinned release. Every candidate passes `smoke_test` before it is
    adopted — that is the rule, and the order exists so a user's own build on a
    machine upstream does not serve (no AVX2, say) is preferred over a download
    that cannot work there.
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
        found = await first_working([cached], "cached")
        if found is not None:
            return found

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
            return Acquisition(
                ok=False,
                reason=(
                    f"the {build} {choice.accelerator} build downloaded but does not run here: "
                    f"{smoke.reason}"
                ),
                tried=tried,
            )
        return Acquisition(
            ok=True,
            binary=binary,
            source="downloaded",
            accelerator=choice.accelerator,
            build=build,
            digest=digest,
            digest_verified=expected is not None,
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
    "Smoke",
    "Target",
    "acquire",
    "choose_asset",
    "classify_smoke",
    "cpu_simd_flags",
    "detect_target",
    "download_asset",
    "find_server_binary",
    "list_release_assets",
    "runtime_dir",
    "safe_extract",
    "smoke_test",
    "system_candidates",
    "unsupported_reason",
]
