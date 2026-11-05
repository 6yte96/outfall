"""Phase 1 — the launch gate: /health is not evidence that the model generates.

A llama-server whose weights failed to load, or whose context was rejected, can
answer `/health` with 200 and then return nothing for every turn. The old
launch path accepted that and pointed the router at it, so the first symptom
was a worker that replied to nothing. One token proves the whole path, and
these tests pin what each failure says — because "llama-server failed to start"
is not something a user can act on.
"""

from __future__ import annotations

import pathlib
import stat

import httpx
import pytest

from outfall.core.runners.llamacpp import LlamaCppRunner
from outfall.core.runners.manager import RunnerManager


def _runner(tmp_path, handler) -> LlamaCppRunner:
    return LlamaCppRunner(
        str(tmp_path / "models"),
        http=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )


# ---------------------------------------------------------------------------
# the completion probe
# ---------------------------------------------------------------------------


async def test_a_server_that_generates_passes(tmp_path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/completions"
        body = httpx.Response.json(request)
        # One token, deterministic: the probe must not cost a real generation.
        assert body["max_tokens"] == 1
        assert body["temperature"] == 0.0
        return httpx.Response(200, json={"choices": [{"text": "1"}]})

    runner = _runner(tmp_path, handler)
    try:
        assert await runner.probe_completion(8899) is None
    finally:
        await runner.aclose()


async def test_a_server_that_answers_health_but_generates_nothing_is_caught(tmp_path) -> None:
    """The exact state the gate was added for."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": []})

    runner = _runner(tmp_path, handler)
    try:
        reason = await runner.probe_completion(8899)
    finally:
        await runner.aclose()
    assert reason is not None
    assert "not generating" in reason


async def test_a_completion_error_is_reported_with_its_status(tmp_path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="failed to load model")

    runner = _runner(tmp_path, handler)
    try:
        reason = await runner.probe_completion(8899)
    finally:
        await runner.aclose()
    assert reason is not None
    assert "500" in reason
    assert "failed to load model" in reason


async def test_a_transport_failure_during_the_probe_is_reported(tmp_path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection reset")

    runner = _runner(tmp_path, handler)
    try:
        reason = await runner.probe_completion(8899)
    finally:
        await runner.aclose()
    assert reason is not None
    assert "/v1/completions failed" in reason


async def test_a_non_json_completion_is_rejected(tmp_path) -> None:
    """Something is answering on that port, but it is not llama-server."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>nginx</html>")

    runner = _runner(tmp_path, handler)
    try:
        reason = await runner.probe_completion(8899)
    finally:
        await runner.aclose()
    assert reason is not None
    assert "non-JSON" in reason


# ---------------------------------------------------------------------------
# the reason a failed start gives back
# ---------------------------------------------------------------------------


async def test_a_missing_binary_says_how_to_get_one(tmp_path, monkeypatch) -> None:
    monkeypatch.delenv("OUTFALL_LLAMACPP_BIN", raising=False)
    monkeypatch.setenv("PATH", "")

    runner = LlamaCppRunner(str(tmp_path / "models"))
    try:
        started = await runner.start(str(tmp_path / "m.gguf"), port=8899)
    finally:
        await runner.aclose()

    assert started is False
    assert runner.last_error is not None
    assert "outfall init" in runner.last_error
    assert "OUTFALL_LLAMACPP_BIN" in runner.last_error


async def test_the_launch_path_surfaces_the_runners_reason(tmp_path) -> None:
    """`_launch_llamacpp` used to answer "failed to start — check the log".

    The runner knows why; a control-plane caller should be told.
    """

    class StubRouter:
        local = None
        config = None

        async def apply_config(self, patch: dict) -> None:  # pragma: no cover - not reached
            raise AssertionError("config must not be patched for a failed launch")

    models = tmp_path / "models"
    models.mkdir()
    gguf = models / "worker.gguf"
    gguf.write_bytes(b"GGUF")

    manager = RunnerManager(StubRouter(), models_dir=str(models))  # type: ignore[arg-type]

    class FailingServer:
        binary = "/usr/bin/llama-server"
        models_dir = str(models)
        last_error = "llama-server exited immediately (code -4) — see /tmp/x.log"

        def find_model(self, model_id: str):  # noqa: ANN202
            return {"id": gguf.name, "path": str(gguf)}

        @staticmethod
        def free_port() -> int:
            return 8899

        async def start(self, *a, **k) -> bool:  # noqa: ANN002, ANN003
            return False

    manager.llamacpp = FailingServer()  # type: ignore[assignment]
    out = await manager.launch(gguf.name, "llama.cpp", n_ctx=4096)

    assert out["ok"] is False
    assert "code -4" in out["error"]


# ---------------------------------------------------------------------------
# the manager's acquisition entry point
# ---------------------------------------------------------------------------


async def test_acquire_runtime_adopts_the_binary_and_records_a_task(tmp_path, monkeypatch) -> None:
    class StubRouter:
        local = None
        config = None

        async def apply_config(self, patch: dict) -> None:  # pragma: no cover
            raise AssertionError("acquiring a runtime must not touch the config")

    mine = tmp_path / "llama-server"
    mine.write_text('#!/bin/sh\necho "version: 11724"\n', encoding="utf-8")
    mine.chmod(mine.stat().st_mode | stat.S_IXUSR)

    # monkeypatch, not os.environ: a test that leaves PATH or
    # OUTFALL_LLAMACPP_BIN behind changes what every later test in this process
    # discovers, and the failure would land somewhere else entirely.
    monkeypatch.setenv("OUTFALL_LLAMACPP_BIN", str(mine))
    manager = RunnerManager(StubRouter(), models_dir=str(tmp_path / "models"))  # type: ignore[arg-type]
    steps: list[tuple[int, str]] = []
    try:
        out = await manager.acquire_runtime({"download": False}, on_progress=lambda p, d: steps.append((p, d)))
    finally:
        await manager.aclose()

    assert out["ok"] is True
    assert out["binary"] == str(mine)
    assert out["source"] == "system"
    assert "target" in out
    # Adopted, so a subsequent launch uses it rather than searching again.
    assert manager.llamacpp.binary == str(mine)
    # And the long operation is visible in the ledger like every other one.
    assert any(t.get("status") == "done" for t in manager.tasks.values())


async def test_a_failed_acquisition_lands_in_the_ledger_as_an_error(tmp_path, monkeypatch) -> None:
    class StubRouter:
        local = None
        config = None

        async def apply_config(self, patch: dict) -> None:  # pragma: no cover
            raise AssertionError("not reached")

    monkeypatch.setenv("OUTFALL_LLAMACPP_BIN", str(tmp_path / "ghost"))
    monkeypatch.setenv("PATH", "")
    manager = RunnerManager(StubRouter(), models_dir=str(tmp_path / "models"))  # type: ignore[arg-type]
    try:
        out = await manager.acquire_runtime({"download": False})
    finally:
        await manager.aclose()

    assert out["ok"] is False
    assert out["reason"]
    assert any(t.get("status") == "error" for t in manager.tasks.values())


# ---------------------------------------------------------------------------
# `outfall init` argument handling
# ---------------------------------------------------------------------------


def test_init_defaults_match_the_product_pins() -> None:
    from outfall.cli.init import _parse
    from outfall.core.runners import llama_release

    opts = _parse([])
    assert opts["build"] == llama_release.PINNED_BUILD
    assert opts["n_ctx"] == llama_release.DEFAULT_WORKER_N_CTX
    assert opts["model_url"] == llama_release.DEFAULT_WORKER_MODEL_URL
    assert opts["download"] is True


def test_init_parses_every_documented_option() -> None:
    from outfall.cli.init import _parse

    opts = _parse(
        [
            "--accelerator", "vulkan",
            "--build", "b99999",
            "--model", "my.gguf",
            "--model-url", "https://example.invalid/m.gguf",
            "--n-ctx", "8192",
            "--no-download",
            "--runtime-only",
            "--llama-cpp",
            "--base-url", "http://127.0.0.1:9999/",
        ]
    )
    assert opts == {
        "accelerator": "vulkan",
        "build": "b99999",
        "model": "my.gguf",
        "model_url": "https://example.invalid/m.gguf",
        "n_ctx": 8192,
        "download": False,
        "runtime_only": True,
        "llama_cpp": True,
        "base_url": "http://127.0.0.1:9999",
    }


def test_init_refuses_an_unknown_option_rather_than_ignoring_it() -> None:
    from outfall.cli.init import _parse

    with pytest.raises(SystemExit) as err:
        _parse(["--turbo"])
    assert "--turbo" in str(err.value)


def test_init_refuses_a_non_numeric_context() -> None:
    from outfall.cli.init import _parse

    with pytest.raises(SystemExit, match="expects a number"):
        _parse(["--n-ctx", "big"])


# ---------------------------------------------------------------------------
# the acquired runtime has to be visible to everything, not just to `init`
# ---------------------------------------------------------------------------


def test_the_runner_finds_a_runtime_a_previous_init_acquired(tmp_path, monkeypatch) -> None:
    """The defect a Colab T4 exposed.

    `outfall init` acquires a binary, proves it with `--version` and a token,
    and adopts it by calling `use_binary()` on its *own* runner. That knowledge
    lived in that one process: a gateway started afterwards checked
    `OUTFALL_LLAMACPP_BIN` and PATH, found neither, and answered a dashboard
    launch with "no llama-server binary — … or run `outfall init` to fetch the
    pinned build" — to a user who had just run exactly that, on a machine where
    a working binary was already cached.
    """
    from outfall.core.runners import llama_release
    from outfall.core.runners.llamacpp import LlamaCppRunner

    monkeypatch.setenv("OUTFALL_RUNTIME_DIR", str(tmp_path / "runtime"))
    monkeypatch.delenv("OUTFALL_LLAMACPP_BIN", raising=False)
    monkeypatch.setattr("shutil.which", lambda _name: None)

    runner = LlamaCppRunner(str(tmp_path / "models"))
    assert runner.binary is None, "nothing acquired yet"

    # Exactly where acquisition puts it: keyed by build, inside the extracted tree.
    cache = pathlib.Path(llama_release.runtime_dir())
    tree = cache / f"llama-{llama_release.PINNED_BUILD}"
    tree.mkdir(parents=True)
    binary = tree / "llama-server"
    binary.write_text("#!/bin/sh\nexit 0\n")
    binary.chmod(0o755)

    assert runner.binary == str(binary)


def test_the_cache_is_the_last_resort_not_the_first(tmp_path, monkeypatch) -> None:
    """A binary the user chose outranks one we downloaded."""
    from outfall.core.runners import llama_release
    from outfall.core.runners.llamacpp import LlamaCppRunner

    monkeypatch.setenv("OUTFALL_RUNTIME_DIR", str(tmp_path / "runtime"))
    cache_tree = pathlib.Path(llama_release.runtime_dir()) / f"llama-{llama_release.PINNED_BUILD}"
    cache_tree.mkdir(parents=True)
    (cache_tree / "llama-server").write_text("#!/bin/sh\nexit 0\n")
    (cache_tree / "llama-server").chmod(0o755)

    theirs = tmp_path / "their-llama-server"
    theirs.write_text("#!/bin/sh\nexit 0\n")
    theirs.chmod(0o755)
    monkeypatch.setenv("OUTFALL_LLAMACPP_BIN", str(theirs))

    runner = LlamaCppRunner(str(tmp_path / "models"))
    assert runner.binary == str(theirs)

