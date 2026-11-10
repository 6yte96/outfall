"""The Colab worker cell keeps the product's invariants while it runs off-machine.

`kaggle/colab_worker.py` is pasted into a Colab cell, so the runtime that
serves the worker is the same arrangement the product pins: llama.cpp behind
the bare-completion protocol (`worker_host_conformance_test.py` names it the
sanctioned host), the pinned b11724 build (`llama_release_test.py` fixes the
real asset listing), and `n_ctx` at phi4-mini's rope window (`MODEL-RUNNERS.md`
documents the measured cliff). Nothing here contacts the network; the tests
pin the *decisions* the cell encodes, against the same fixtures the product's
own tests pin theirs to.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "kaggle"))

import colab_worker as cell  # noqa: E402

#: Asset names as pinned by `llama_acquire_test.py` for build b11724 — the
#: product's own fixture, so a cell that drifts from it fails here first.
CUDA_BUILD = cell.CUDA_BUILD
CUDA_COMPANION = cell.CUDA_COMPANION
CPU_BUILD = cell.CPU_BUILD
_CUDART_TRAP = "cudart-llama-b11724-bin-ubuntu-cuda-x64.tar.gz"


# --------------------------------------------------------------------------
# Choosing the build: the cudart companion must never be the build
# --------------------------------------------------------------------------


def test_on_a_gpu_runtime_the_cuda_build_is_chosen_from_the_real_listing() -> None:
    names = [CUDA_COMPANION, CUDA_BUILD, CPU_BUILD, "llama-bX-bin-macos-arm64.tar.gz"]
    assert cell._pick_build_asset(names, "cuda") == CUDA_BUILD


def test_without_a_gpu_the_cpu_build_is_chosen_and_cudart_is_skipped() -> None:
    names = [CUDA_COMPANION, CUDA_BUILD, CPU_BUILD]
    assert cell._pick_build_asset(names, "cpu") == CPU_BUILD


def test_a_cudart_archive_is_never_the_build() -> None:
    # The trap the whole resolver exists for: the companion shares the
    # `bin-…-x64` tail and sorts before the build, but holds no llama-server.
    names = [_CUDART_TRAP, CPU_BUILD]
    assert cell._pick_build_asset(names, "cpu") == CPU_BUILD


def test_a_machine_without_nvidia_smi_is_a_cpu_machine(monkeypatch) -> None:
    """The CLI runs this cell on a CPU Colab too; no driver is not an error."""
    def missing(*args, **kwargs):  # noqa: ANN001, ANN202
        raise FileNotFoundError("nvidia-smi")

    monkeypatch.setattr(cell.subprocess, "run", missing)
    assert cell._has_gpu() is False


def test_choosing_a_build_from_an_empty_listing_fails_loudly() -> None:
    with pytest.raises(SystemExit, match="no matching build archive"):
        cell._pick_build_asset([], "cuda")


def test_the_companion_is_matched_by_its_shared_bin_tail() -> None:
    names = [CUDA_BUILD, CPU_BUILD, "llama-bX-bin-macos-arm64.tar.gz"]
    assert cell._pick_companion(names + [CUDA_COMPANION], CUDA_BUILD) == CUDA_COMPANION


def test_a_companion_without_shared_tail_is_not_one() -> None:
    assert cell._pick_companion([CPU_BUILD], CUDA_BUILD) is None


# --------------------------------------------------------------------------
# The handoff: both dialects, the dashboard's and the config file's
# --------------------------------------------------------------------------


def test_handoff_prints_the_dashboard_dialect_worker_connect_reads() -> None:
    # `POST /api/worker/connect` 400s without `model` — a block printed in the
    # config spelling (`modelPath`) would make the user's first paste fail.
    block = cell._connect_block("https://foo.trycloudflare.com/", "w.gguf", "tok", 4096)
    assert block["dashboard"]["baseUrl"] == "https://foo.trycloudflare.com/v1"
    assert block["dashboard"]["model"] == "w.gguf"
    assert block["dashboard"]["nCtx"] == 4096
    assert block["dashboard"]["apiKey"] == "tok"


def test_the_config_patch_is_only_ever_the_sanctioned_worker_host() -> None:
    # The conformance invariant: every configuration path produces
    # `completions` (llama.cpp as a bare completion engine) or `openai`
    # (Ollama). A cell printed `openai` would relay the harness's prompt
    # through a chat template — the exact divergence this cell exists to avoid.
    local = cell._connect_block("https://foo.trycloudflare.com", "w.gguf", "t", 4096)["config"]["local"]
    assert local["provider"] == "completions"
    assert local["modelPath"] == "w.gguf"
    assert local["baseUrl"] == "https://foo.trycloudflare.com/v1"
    assert local["nCtx"] == 4096


def test_a_trailing_slash_on_the_tunnel_url_does_not_double_the_slash() -> None:
    block = cell._connect_block("https://foo.trycloudflare.com/", "x.gguf", "t", 4096)
    assert block["dashboard"]["baseUrl"].count("//") == 1  # the https:// only


# --------------------------------------------------------------------------
# The live-server verification: trust /props, not the launch flags
# --------------------------------------------------------------------------


def test_the_live_server_must_report_the_pinned_rope_window() -> None:
    assert cell._props_status('{"n_ctx": 4096}', 4096) == (True, "4096")
    ok, seen = cell._props_status('{"n_ctx": 8192}', 4096)
    assert not ok and seen == "8192"


def test_a_props_report_that_cannot_be_read_is_a_refusal_not_a_none() -> None:
    ok, seen = cell._props_status("not json", 4096)
    assert not ok
    # the propagate path says what it read instead of acknowledging nothing
    assert cell._props_status('{"default_generation_settings": {"n_ctx": 4096}}', 4096) == (True, "4096")


# --------------------------------------------------------------------------
# The driver userspace: the image moves, the loader only reads its cache
# --------------------------------------------------------------------------


def test_only_a_directory_holding_the_loadable_driver_library_is_used(tmp_path) -> None:
    # Measured on the CUDA-13 Colab image (2026-11-09): a CUDA build whose
    # `libcuda.so.1` is off the loader path starts silently and reports
    # `(none)` with exit 0 — the (none) that cost two refused runs. The rules:
    # a candidate counts only when `libcuda.so.1` is really in it; `libcuda.so`
    # without a `.1` is a link-time artifact (a `stubs/` shape), not loadable.
    real = tmp_path / "real"
    empty = tmp_path / "empty"
    compat = tmp_path / "compat"
    stubs = tmp_path / "stubs"
    for directory in (real, empty, compat, stubs):
        directory.mkdir()
    (real / "libcuda.so.1").write_text("")
    (compat / "libcuda.so.512.123").write_text("")
    (compat / "libcuda.so.1").write_text("")
    (stubs / "libcuda.so").write_text("")

    found = cell._driver_dirs([str(real), str(empty), str(compat), str(stubs)])
    assert found == [str(real), str(compat)]


def test_no_candidate_holding_nothing_yields_no_dirs(tmp_path) -> None:
    assert cell._driver_dirs([str(tmp_path)]) == []


def test_the_default_patrol_covers_the_two_places_the_image_ships(tmp_path) -> None:
    # The default list must include the two places a modern image carries the
    # driver userspace: the container mount and the compat layer beside the
    # toolkit. The check reads the source so no CUDA version this image
    # happens to run today is hard-coded.
    import inspect

    source = inspect.getsource(cell._driver_dirs)
    assert "/usr/lib64-nvidia" in source
    assert "cuda*/compat" in source
