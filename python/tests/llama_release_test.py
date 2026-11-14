"""Phase 1 — acquiring llama-server: detection, asset choice, and the smoke gate.

Nothing here touches the network or GitHub. The release listing goes through an
`httpx.MockTransport`, and the smoke test runs *real* executables written to
disk, the way `codespace_test.py` tests its bootstrap against a fake `gh` —
because the whole point of a smoke test is what a process actually does, and a
mocked subprocess would only assert that the mock was called.
"""

from __future__ import annotations

import os
import stat
import sys
import time

import httpx
import pytest

from outfall.core.runners.llama_release import (
    PINNED_BUILD,
    Target,
    check_devices,
    choose_asset,
    choose_companion_asset,
    classify_smoke,
    cpu_simd_flags,
    detect_target,
    find_server_binary,
    list_release_assets,
    parse_devices,
    probe_accelerator,
    runtime_dir,
    smoke_test,
    system_candidates,
    tree_accelerator,
    unsupported_reason,
)

pytestmark = pytest.mark.skipif(
    sys.platform == "win32",
    reason="the smoke-gate tests execute /bin/sh scripts",
)


def _cpuinfo(flags: str) -> str:
    return f"processor\t: 0\nmodel name\t: Test CPU\nflags\t\t: fpu vme {flags}\n"


# ---------------------------------------------------------------------------
# detection
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("flags", "expected"),
    [
        ("avx avx2 avx512f fma", "avx512"),
        ("avx avx2 fma", "avx2"),
        ("avx f16c", "avx"),
        ("sse4_2", "none"),
    ],
)
def test_the_simd_tier_comes_from_the_cpu_flags(flags: str, expected: str) -> None:
    target = detect_target(system="Linux", machine="x86_64", proc_cpuinfo=_cpuinfo(flags))
    assert target.simd == expected


def test_an_unreadable_cpu_is_unknown_not_assumed_capable() -> None:
    """None must not be read as "fine".

    Guessing avx2 here is how you ship a SIGILL: the download would be allowed
    on a machine nobody measured.
    """
    target = detect_target(system="Linux", machine="x86_64", proc_cpuinfo="")
    assert target.simd is None
    assert unsupported_reason(target) is None or "AVX2" in (unsupported_reason(target) or "")


def test_flags_are_read_from_either_linux_key() -> None:
    """x86 says "flags"; arm and some kernels say "features"."""
    assert "avx2" in cpu_simd_flags(proc_cpuinfo="flags : avx2 fma\n")
    assert "neon" in cpu_simd_flags(proc_cpuinfo="Features : neon asimd\n")


@pytest.mark.parametrize(
    ("system", "machine", "os_name", "arch"),
    [
        ("Darwin", "arm64", "macos", "arm64"),
        ("Darwin", "x86_64", "macos", "x64"),
        ("Windows", "AMD64", "windows", "x64"),
        ("Linux", "aarch64", "linux", "arm64"),
        ("Linux", "x86_64", "linux", "x64"),
    ],
)
def test_os_and_arch_are_normalised(system: str, machine: str, os_name: str, arch: str) -> None:
    target = detect_target(system=system, machine=machine)
    assert (target.os, target.arch) == (os_name, arch)


def test_the_simd_question_is_not_asked_off_linux() -> None:
    """Apple Silicon has no x86 SIMD tier, and /proc/cpuinfo does not exist."""
    assert detect_target(system="Darwin", machine="arm64").simd is None


# ---------------------------------------------------------------------------
# refusing a machine no upstream build serves
# ---------------------------------------------------------------------------


def test_a_pre_haswell_x64_box_is_served_by_the_pinned_build() -> None:
    """The dev box: Ivy Bridge, AVX but no AVX2/FMA — and it runs b11724.

    Measured, not assumed: the pinned CPU archive loaded a model and generated a
    token here. llama.cpp ships one CPU backend per microarchitecture
    (`libggml-cpu-ivybridge.so` among them) and dispatches at runtime, so the
    old AVX2 precondition refused a download that works. Whether a build
    executes is the smoke gate's question now, not a prediction from CPU flags.
    """
    target = Target(os="linux", arch="x64", simd="avx", gpu=False)
    assert unsupported_reason(target) is None
    assert choose_asset(REAL_B11724_ASSETS, target) is not None


@pytest.mark.parametrize("tier", ["avx2", "avx512"])
def test_a_modern_x64_box_is_supported(tier: str) -> None:
    assert unsupported_reason(Target(os="linux", arch="x64", simd=tier, gpu=False)) is None


def test_apple_silicon_is_supported_with_no_simd_tier_at_all() -> None:
    assert unsupported_reason(Target(os="macos", arch="arm64", simd=None, gpu=False)) is None


def test_a_platform_upstream_does_not_publish_is_refused() -> None:
    reason = unsupported_reason(Target(os="freebsd", arch="x64", simd="avx2", gpu=False))
    assert reason is not None
    assert "freebsd/x64" in reason


# ---------------------------------------------------------------------------
# choosing an asset out of a release's real listing
# ---------------------------------------------------------------------------

#: Shaped like a real release: several platforms, a GPU variant, and the
#: non-archive files that sit beside them.
ASSETS = [
    f"llama-{PINNED_BUILD}-bin-ubuntu-x64.tar.gz",
    f"llama-{PINNED_BUILD}-bin-ubuntu-vulkan-x64.tar.gz",
    f"llama-{PINNED_BUILD}-bin-ubuntu-arm64.tar.gz",
    f"llama-{PINNED_BUILD}-bin-macos-arm64.tar.gz",
    f"llama-{PINNED_BUILD}-bin-macos-x64.tar.gz",
    f"llama-{PINNED_BUILD}-bin-win-cpu-x64.zip",
    f"llama-{PINNED_BUILD}-bin-win-vulkan-x64.zip",
    "llama.cpp.source.tar.gz",
    "sha256sums.txt",
]


#: The **real** asset list of the pinned build, `b11724`, copied from the
#: release API. `ASSETS` above is shaped like a release; this is one, and the
#: difference mattered: the synthetic fixture had no `cudart-llama-…` entry, so
#: the suite was green while `outfall init` on an actual CUDA machine downloaded
#: 566 MB of NVIDIA runtime libraries and then stopped at "contains no
#: llama-server". A listing that resembles reality is not reality.
REAL_B11724_ASSETS = [
    'cudart-llama-b11724-bin-ubuntu-cuda-12.8-x64.tar.gz',
    'cudart-llama-b11724-bin-ubuntu-cuda-13.4-arm64.tar.gz',
    'cudart-llama-b11724-bin-ubuntu-cuda-13.4-x64.tar.gz',
    'cudart-llama-bin-win-cuda-12.4-x64.zip',
    'cudart-llama-bin-win-cuda-13.4-arm64.zip',
    'cudart-llama-bin-win-cuda-13.4-x64.zip',
    'llama-b11724-bin-android-arm64-snapdragon.tar.gz',
    'llama-b11724-bin-android-arm64.tar.gz',
    'llama-b11724-bin-linux-arm64-snapdragon.tar.gz',
    'llama-b11724-bin-macos-arm64.tar.gz',
    'llama-b11724-bin-macos-x64.tar.gz',
    'llama-b11724-bin-ubuntu-arm64.tar.gz',
    'llama-b11724-bin-ubuntu-cuda-12.8-x64.tar.gz',
    'llama-b11724-bin-ubuntu-cuda-13.4-arm64.tar.gz',
    'llama-b11724-bin-ubuntu-cuda-13.4-x64.tar.gz',
    'llama-b11724-bin-ubuntu-openvino-2026.4.1-x64.tar.gz',
    'llama-b11724-bin-ubuntu-rocm-10.0-x64.tar.gz',
    'llama-b11724-bin-ubuntu-s390x.tar.gz',
    'llama-b11724-bin-ubuntu-sycl-fp16-x64.tar.gz',
    'llama-b11724-bin-ubuntu-sycl-fp32-x64.tar.gz',
    'llama-b11724-bin-ubuntu-vulkan-arm64.tar.gz',
    'llama-b11724-bin-ubuntu-vulkan-x64.tar.gz',
    'llama-b11724-bin-ubuntu-x64.tar.gz',
    'llama-b11724-bin-win-cpu-arm64.zip',
    'llama-b11724-bin-win-cpu-x64.zip',
    'llama-b11724-bin-win-cuda-12.4-x64.zip',
    'llama-b11724-bin-win-cuda-13.4-arm64.zip',
    'llama-b11724-bin-win-cuda-13.4-x64.zip',
    'llama-b11724-bin-win-opencl-adreno-arm64.zip',
    'llama-b11724-bin-win-openvino-2026.4.1-x64.zip',
    'llama-b11724-bin-win-rocm-10.0-x64.zip',
    'llama-b11724-bin-win-sycl-x64.zip',
    'llama-b11724-bin-win-vulkan-arm64.zip',
    'llama-b11724-bin-win-vulkan-x64.zip',
    'llama-b11724-ui.tar.gz',
    'llama-b11724-xcframework.zip',
]


def test_the_cuda_runtime_redistributable_is_never_mistaken_for_the_build() -> None:
    """The bug a Colab T4 found that this box never could.

    Upstream ships `cudart-llama-<build>-bin-ubuntu-cuda-<ver>-x64.tar.gz` beside
    `llama-<build>-bin-ubuntu-cuda-<ver>-x64.tar.gz`. The tails are identical, the
    cudart archive holds NVIDIA's CUDA runtime and no `llama-server`, and it sorts
    first. Every GPU machine downloaded it.
    """
    choice = choose_asset(REAL_B11724_ASSETS, Target(os="linux", arch="x64", simd="avx2", gpu=True))
    assert choice is not None
    assert choice.name == "llama-b11724-bin-ubuntu-cuda-12.8-x64.tar.gz", choice.name
    assert not choice.name.startswith("cudart-")


def test_no_target_can_be_handed_a_cudart_archive() -> None:
    """The anchor is on every pattern, not only the one that was caught."""
    for os_name, arch in (("linux", "x64"), ("linux", "arm64"), ("windows", "x64"),
                          ("windows", "arm64"), ("macos", "x64"), ("macos", "arm64")):
        for gpu in (True, False):
            choice = choose_asset(
                REAL_B11724_ASSETS,
                Target(os=os_name, arch=arch, simd="avx2", gpu=gpu, gpu_name="T4" if gpu else None),
            )
            if choice is not None:
                assert not choice.name.startswith("cudart-"), (os_name, arch, gpu, choice.name)
                assert choice.name.startswith("llama-"), (os_name, arch, gpu, choice.name)


def test_the_lower_cuda_major_is_taken_when_two_are_published() -> None:
    """b11724 ships cuda 12.8 and 13.4. The 12.x build runs on older drivers,
    so the one a random GPU box can load is the one to take."""
    choice = choose_asset(REAL_B11724_ASSETS, Target(os="linux", arch="x64", simd="avx2", gpu=True))
    assert choice is not None and "cuda-12.8" in choice.name


def test_the_real_listing_still_serves_a_cpu_only_linux_box() -> None:
    choice = choose_asset(REAL_B11724_ASSETS, Target(os="linux", arch="x64", simd="avx2", gpu=False))
    assert choice is not None
    assert choice.name == "llama-b11724-bin-ubuntu-x64.tar.gz", choice.name


def test_a_gpu_box_takes_the_accelerated_build() -> None:
    target = Target(os="linux", arch="x64", simd="avx2", gpu=True, gpu_name="RTX 4090")
    choice = choose_asset(ASSETS, target)
    assert choice is not None
    assert choice.accelerator == "vulkan"
    assert "vulkan" in choice.name
    assert choice.url.endswith(choice.name)
    assert PINNED_BUILD in choice.url


def test_cuda_wins_over_vulkan_when_the_release_ships_it() -> None:
    assets = [*ASSETS, f"llama-{PINNED_BUILD}-bin-ubuntu-cuda-12.4-x64.tar.gz"]
    choice = choose_asset(assets, Target(os="linux", arch="x64", simd="avx2", gpu=True))
    assert choice is not None
    assert choice.accelerator == "cuda"


def test_a_cpu_only_box_never_picks_a_gpu_build() -> None:
    """A CUDA build on a box with no GPU fails at load, not at use."""
    choice = choose_asset(ASSETS, Target(os="linux", arch="x64", simd="avx2", gpu=False))
    assert choice is not None
    assert choice.accelerator == "cpu"
    assert "vulkan" not in choice.name and "cuda" not in choice.name


def test_apple_silicon_takes_the_mac_arm64_build() -> None:
    choice = choose_asset(ASSETS, Target(os="macos", arch="arm64", simd=None, gpu=False))
    assert choice is not None
    # Metal is compiled in, so the mac build counts as accelerated even though
    # the box reports no nvidia-smi GPU.
    assert choice.accelerator == "metal"
    assert "macos-arm64" in choice.name


@pytest.mark.parametrize(
    "cuda_asset",
    [
        "llama-bXXXX-bin-win-cu12-x64.zip",
        "llama-bXXXX-bin-win-cuda-12.4-x64.zip",
        "llama-bXXXX-bin-win-cuda-13.0-x64.zip",
    ],
)
def test_every_windows_cuda_tag_upstream_has_used_still_matches(cuda_asset: str) -> None:
    """The reason the asset is resolved rather than constructed.

    Upstream has labelled the Windows CUDA build `cu12` and `cuda-12.4` at
    different times. A template would have 404'd on the rename, on a user's
    machine, at install time.
    """
    choice = choose_asset([cuda_asset], Target(os="windows", arch="x64", simd="avx2", gpu=True))
    assert choice is not None, cuda_asset
    assert choice.accelerator == "cuda"


@pytest.mark.parametrize("label", ["linux", "ubuntu"])
def test_both_linux_labels_upstream_has_used_still_match(label: str) -> None:
    choice = choose_asset([f"llama-bX-bin-{label}-x64.tar.gz"], Target(os="linux", arch="x64", simd="avx2", gpu=False))
    assert choice is not None, label


def test_a_non_archive_asset_is_never_chosen() -> None:
    """`sha256sums.txt` and a source tarball are not a runtime."""
    target = Target(os="linux", arch="x64", simd="avx2", gpu=False)
    choice = choose_asset(["sha256sums.txt", "llama-bX-bin-ubuntu-x64.txt"], target)
    assert choice is None


def test_nothing_matching_is_none_rather_than_a_wrong_guess() -> None:
    assert choose_asset(ASSETS, Target(os="linux", arch="riscv64", simd=None, gpu=False)) is None


def test_an_explicit_accelerator_overrides_the_preference_order() -> None:
    """For a GPU we failed to detect, or a CUDA stack that is broken."""
    target = Target(os="linux", arch="x64", simd="avx2", gpu=False)
    choice = choose_asset(ASSETS, target, accelerator="vulkan")
    assert choice is not None
    assert choice.accelerator == "vulkan"


# ---------------------------------------------------------------------------
# the CUDA runtime that has to sit beside a CUDA build
# ---------------------------------------------------------------------------


def test_the_cuda_runtime_companion_is_found_beside_the_build() -> None:
    """The build links libcudart and does not contain it.

    Upstream publishes the runtime as a separate archive with the same tail and
    expects both unpacked into one directory; without it the CUDA backend cannot
    load and llama.cpp serves on the CPU without an error (docs/history/HANDOFF.md §7m).
    """
    target = Target(os="linux", arch="x64", simd="avx2", gpu=True)
    choice = choose_asset(REAL_B11724_ASSETS, target)
    assert choice is not None

    companion = choose_companion_asset(REAL_B11724_ASSETS, choice)
    assert companion is not None
    assert companion.name == "cudart-llama-b11724-bin-ubuntu-cuda-12.8-x64.tar.gz"
    assert companion.url.endswith(companion.name)


def test_the_companion_is_matched_without_the_build_id() -> None:
    """Windows drops the build id from the companion's name.

    `llama-b11724-bin-win-cuda-12.4-x64.zip` ships beside
    `cudart-llama-bin-win-cuda-12.4-x64.zip`. Matching whole names would miss
    it, so the shared `bin-…` tail is what is compared.
    """
    names = ["llama-b11724-bin-win-cuda-12.4-x64.zip", "cudart-llama-bin-win-cuda-12.4-x64.zip"]
    choice = choose_asset(names, Target(os="windows", arch="x64", simd="avx2", gpu=True))
    assert choice is not None

    companion = choose_companion_asset(names, choice)
    assert companion is not None
    assert companion.name == "cudart-llama-bin-win-cuda-12.4-x64.zip"


def test_a_companion_for_a_different_cuda_version_is_not_taken() -> None:
    names = [
        "llama-b11724-bin-ubuntu-cuda-13.4-x64.tar.gz",
        "cudart-llama-b11724-bin-ubuntu-cuda-12.8-x64.tar.gz",
    ]
    choice = choose_asset(names, Target(os="linux", arch="x64", simd="avx2", gpu=True))
    assert choice is not None
    assert choose_companion_asset(names, choice) is None


def test_a_cpu_build_has_no_companion_to_fetch() -> None:
    choice = choose_asset(REAL_B11724_ASSETS, Target(os="linux", arch="x64", simd="avx2", gpu=False))
    assert choice is not None
    assert choose_companion_asset(REAL_B11724_ASSETS, choice) is None


def test_a_missing_companion_is_none_rather_than_a_wrong_guess() -> None:
    """A machine with its own CUDA installation needs no companion."""
    names = ["llama-b11724-bin-ubuntu-cuda-12.8-x64.tar.gz"]
    choice = choose_asset(names, Target(os="linux", arch="x64", simd="avx2", gpu=True))
    assert choice is not None
    assert choose_companion_asset(names, choice) is None


# ---------------------------------------------------------------------------
# the release listing
# ---------------------------------------------------------------------------


async def test_the_release_listing_returns_asset_names() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert f"/releases/tags/{PINNED_BUILD}" in request.url.path
        assert request.headers["accept"] == "application/vnd.github+json"
        return httpx.Response(200, json={"assets": [{"name": n} for n in ASSETS]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        names = await list_release_assets(http)
    assert names == ASSETS


async def test_a_release_with_no_assets_is_empty_not_an_error() -> None:
    """Distinguishable from "could not ask", which raises."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"assets": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        assert await list_release_assets(http) == []


async def test_a_missing_release_raises_rather_than_looking_empty() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"message": "Not Found"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(httpx.HTTPError):
            await list_release_assets(http)


# ---------------------------------------------------------------------------
# the smoke gate — pure classification
# ---------------------------------------------------------------------------


def test_sigill_is_named_as_a_cpu_feature_mismatch() -> None:
    """The failure this gate exists for, and the one it must explain."""
    smoke = classify_smoke(-4, "")
    assert smoke.ok is False
    assert "SIGILL" in smoke.reason
    assert "-DGGML_AVX2=OFF" in smoke.reason


def test_a_loader_error_fails_even_with_a_zero_exit() -> None:
    """docs/FAILURES.md: `file too short` on a file that was present.

    A loader error is fatal whatever the exit status says.
    """
    smoke = classify_smoke(0, "llama-server: error while loading shared libraries: libggml.so")
    assert smoke.ok is False
    assert "could not be loaded" in smoke.reason


def test_a_nonzero_exit_that_printed_a_version_counts_as_working() -> None:
    """The exact trap docs/FAILURES.md records for the quantiser probe.

    `--help` exiting 1 *is* the binary working. Demanding exit 0 cost a run.
    """
    smoke = classify_smoke(1, "version: 11724 (abc1234)\nbuilt with gcc")
    assert smoke.ok is True


def test_a_silent_success_is_not_accepted() -> None:
    """Exit 0 and no output means something ran that is not llama-server."""
    smoke = classify_smoke(0, "")
    assert smoke.ok is False
    assert "printed nothing" in smoke.reason


def test_another_signal_is_reported_as_itself() -> None:
    smoke = classify_smoke(-9, "")
    assert smoke.ok is False
    assert "signal 9" in smoke.reason


# ---------------------------------------------------------------------------
# the device gate — liveness is not capability
# ---------------------------------------------------------------------------


def test_devices_are_read_from_what_the_binary_prints() -> None:
    output = (
        "Available devices:\n"
        "  CUDA0: Tesla T4 (14912 MiB, 14807 MiB free)\n"
        "  Vulkan0: llvmpipe (32768 KiB)\n"
    )
    devices = parse_devices(output)
    assert [d.backend for d in devices] == ["cuda", "vulkan"]
    assert devices[0].label.startswith("CUDA0: Tesla T4")


def test_no_devices_is_a_valid_answer() -> None:
    """The T4 without its CUDA runtime printed exactly this."""
    assert parse_devices("Available devices:\n  (none)\n") == []
    assert parse_devices("") == []


def test_text_before_the_header_cannot_invent_a_device() -> None:
    output = "loading backend CUDA0: nonsense\nAvailable devices:\n  (none)"
    assert parse_devices(output) == []


def test_a_cuda_build_that_sees_no_cuda_device_is_refused_plainly() -> None:
    """Both the liveness gate and a completion pass in this state.

    The message has to name what actually happened — CPU fallback — and the
    archive that fixes it, because "the worker is slow" is not diagnosable.
    """
    check = check_devices("cuda", [], output="(none)")
    assert check.ok is False
    assert "no CUDA device" in check.reason
    assert "on the CPU" in check.reason
    assert "cudart" in check.reason
    assert "(none)" in check.reason


def test_a_cuda_device_satisfies_the_check() -> None:
    devices = parse_devices("Available devices:\n  CUDA0: Tesla T4 (14912 MiB, 14807 MiB free)")
    check = check_devices("cuda", devices)
    assert check.ok is True
    assert check.probed is True
    assert "Tesla T4" in check.reason


def test_a_cpu_build_has_nothing_to_prove() -> None:
    check = check_devices("cpu", [])
    assert check.ok is True
    assert check.probed is False


def test_each_accelerator_is_matched_to_its_own_backend() -> None:
    vulkan = parse_devices("Available devices:\n  Vulkan0: NVIDIA GeForce RTX 4090")
    assert check_devices("vulkan", vulkan).ok is True
    assert check_devices("cuda", vulkan).ok is False

    metal = parse_devices("Available devices:\n  Metal: Apple M2")
    assert check_devices("metal", metal).ok is True
    assert check_devices("cuda", metal).ok is False


async def test_the_probe_asks_the_binary_not_the_platform(tmp_path) -> None:
    """The gate's question is `--list-devices`, and it is asked of the process."""
    binary = _script(
        tmp_path,
        "llama-server",
        'echo "Available devices:"; echo "  CUDA0: Tesla T4 (14912 MiB, 14807 MiB free)"',
    )
    check = await probe_accelerator(binary, "cuda")
    assert check.ok is True
    assert "Tesla T4" in check.reason


async def test_a_binary_that_cannot_answer_the_device_question_is_refused(tmp_path) -> None:
    binary = _script(tmp_path, "llama-server", "exit 3")
    check = await probe_accelerator(binary, "cuda")
    assert check.ok is False
    assert "no CUDA device" in check.reason


def test_a_cached_tree_is_recognised_by_its_backend_library(tmp_path) -> None:
    (tmp_path / "libggml-cuda.so").write_text("", encoding="utf-8")
    assert tree_accelerator(str(tmp_path)) == "cuda"

    other = tmp_path / "vulkan"
    other.mkdir()
    (other / "libggml-vulkan.so").write_text("", encoding="utf-8")
    assert tree_accelerator(str(other)) == "vulkan"

    plain = tmp_path / "cpu"
    plain.mkdir()
    (plain / "libggml-cpu-x64.so").write_text("", encoding="utf-8")
    assert tree_accelerator(str(plain)) is None


# ---------------------------------------------------------------------------
# the smoke gate — against real processes
# ---------------------------------------------------------------------------


def _script(tmp_path, name: str, body: str) -> str:
    path = tmp_path / name
    path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return str(path)


async def test_a_working_binary_passes_the_gate(tmp_path) -> None:
    binary = _script(tmp_path, "llama-server", 'echo "version: 11724 (deadbeef)"')
    smoke = await smoke_test(binary)
    assert smoke.ok is True
    assert "11724" in smoke.reason


async def test_a_binary_that_exits_one_but_prints_usage_passes(tmp_path) -> None:
    binary = _script(tmp_path, "llama-server", 'echo "usage: llama-server [options]"; exit 1')
    assert (await smoke_test(binary)).ok is True


async def test_a_binary_that_dies_on_an_illegal_instruction_is_rejected(tmp_path) -> None:
    """A real SIGILL, not a mocked return code.

    This is the Ivy Bridge outcome for an upstream x64 build, and the gate has
    to survive it rather than adopt the binary.
    """
    binary = _script(tmp_path, "llama-server", "kill -ILL $$")
    smoke = await smoke_test(binary)
    assert smoke.ok is False
    assert "SIGILL" in smoke.reason
    assert smoke.returncode == -4


async def test_a_binary_with_a_missing_library_is_rejected(tmp_path) -> None:
    binary = _script(
        tmp_path,
        "llama-server",
        'echo "llama-server: error while loading shared libraries: libggml-base.so:'
        ' cannot open shared object file" >&2',
    )
    smoke = await smoke_test(binary)
    assert smoke.ok is False
    assert "could not be loaded" in smoke.reason


async def test_a_path_that_is_not_a_file_is_rejected(tmp_path) -> None:
    smoke = await smoke_test(str(tmp_path / "nope"))
    assert smoke.ok is False
    assert "not a file" in smoke.reason


async def test_a_non_executable_file_is_rejected(tmp_path) -> None:
    path = tmp_path / "llama-server"
    path.write_text("not a binary", encoding="utf-8")
    smoke = await smoke_test(str(path))
    assert smoke.ok is False


async def test_a_hanging_binary_does_not_hang_the_gate(tmp_path) -> None:
    """The timeout must bound the wait, not just start a clock.

    `sleep` is a *child* of the shell, so killing only the process leader left
    the child holding the stdout pipe and the gate waited for the child: a
    0.5s timeout took 30s. The elapsed time is asserted because the original
    bug made the suite slow, not red, which is how it would come back.
    """
    binary = _script(tmp_path, "llama-server", "sleep 30")
    started = time.monotonic()
    smoke = await smoke_test(binary, timeout=0.5)
    elapsed = time.monotonic() - started

    assert smoke.ok is False
    assert "did not finish" in smoke.reason
    assert elapsed < 5.0, f"the timeout did not bound the wait: {elapsed:.1f}s"


# ---------------------------------------------------------------------------
# finding what is already on the machine
# ---------------------------------------------------------------------------


def test_an_explicit_binary_wins_over_anything_on_path(tmp_path) -> None:
    """A user who set OUTFALL_LLAMACPP_BIN has already answered this.

    Preferring a download over their choice would silently override them — and
    on a machine with no upstream build, their binary is the only one that runs.
    """
    mine = tmp_path / "llama-server"
    mine.write_text("x", encoding="utf-8")
    candidates = system_candidates(env={"OUTFALL_LLAMACPP_BIN": str(mine)})
    assert candidates[0] == str(mine)


def test_an_unset_explicit_binary_is_not_invented(tmp_path) -> None:
    candidates = system_candidates(env={"OUTFALL_LLAMACPP_BIN": str(tmp_path / "ghost")})
    assert str(tmp_path / "ghost") not in candidates


def test_the_same_binary_is_not_offered_twice(tmp_path) -> None:
    mine = tmp_path / "llama-server"
    mine.write_text("x", encoding="utf-8")
    candidates = system_candidates(env={"OUTFALL_LLAMACPP_BIN": str(mine)})
    assert len(candidates) == len({os.path.realpath(c) for c in candidates})


# ---------------------------------------------------------------------------
# the extracted tree, and where runtimes live
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("layout", ["llama-server", "build/bin/llama-server", "llama-b1/bin/llama-server"])
def test_the_server_is_found_wherever_the_archive_put_it(tmp_path, layout: str) -> None:
    """Release archives have used all of these layouts."""
    target = tmp_path / layout
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("x", encoding="utf-8")
    assert find_server_binary(str(tmp_path)) == str(target)


def test_an_archive_without_a_server_is_reported_as_such(tmp_path) -> None:
    (tmp_path / "llama-cli").write_text("x", encoding="utf-8")
    assert find_server_binary(str(tmp_path)) is None


def test_runtimes_are_kept_per_build(tmp_path) -> None:
    """Changing the pin must not overwrite the runtime a score was taken on."""
    a = runtime_dir(build="b11724", root=str(tmp_path))
    b = runtime_dir(build="b12000", root=str(tmp_path))
    assert a != b
    assert a.endswith(os.path.join("llama.cpp", "b11724"))
