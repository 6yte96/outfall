"""`outfall` with no arguments — the user journey's first step.

The bug this file exists to prevent: the default config ships
`local.modelPath = "worker"` so a fresh install fails loudly. `up` treated that
placeholder as a configured worker and tried to launch a file called `worker`,
which is exactly the kind of first-run failure a user cannot diagnose.
"""

from __future__ import annotations

import json
import socket

from outfall.cli import up
from outfall.core.config import ConfigManager


def _config(tmp_path, local: dict | None = None) -> ConfigManager:
    body: dict = {"privacy": {"enabled": True, "mode": "redact", "blockOnCritical": True}}
    if local is not None:
        body["local"] = local
    p = tmp_path / "config.json"
    p.write_text(json.dumps(body))
    import asyncio

    return asyncio.run(ConfigManager.load(str(p)))


def test_the_placeholder_model_is_not_a_configured_worker(tmp_path) -> None:
    """A fresh install must fall through to detection, not launch `worker`."""
    config = _config(tmp_path)
    import asyncio

    assert asyncio.run(up._configured_worker(config)) is None


def test_a_completions_model_that_does_not_exist_is_not_a_worker(tmp_path) -> None:
    config = _config(
        tmp_path,
        {"provider": "completions", "modelPath": "nope-Q4_K_M.gguf", "nCtx": 4096},
    )
    import asyncio

    assert asyncio.run(up._configured_worker(config)) is None


def test_a_completions_model_that_exists_is_a_worker(tmp_path, monkeypatch) -> None:  # noqa: ANN001
    models = tmp_path / "models"
    models.mkdir()
    (models / "w.gguf").write_bytes(b"x")
    monkeypatch.setenv("OUTFALL_MODELS_DIR", str(models))
    config = _config(tmp_path, {"provider": "completions", "modelPath": "w.gguf", "nCtx": 4096})
    import asyncio

    assert asyncio.run(up._configured_worker(config)) is not None


def test_free_port_returns_something_bindable() -> None:
    port = up._free_port(18900)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", port))
