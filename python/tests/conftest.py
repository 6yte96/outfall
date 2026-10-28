"""Keep the suite hermetic on a machine that has run `outfall init`.

The runner deliberately falls back to a runtime cached by a previous
`outfall init` (`core/runners/llamacpp.py`), and the setup wizard reports that
runtime as installed. That is right for the product and wrong for tests that
assert "no binary": a developer who has set up a worker would see those tests
fail for a reason that has nothing to do with the change under test.

Point both caches at the test's own `tmp_path`, so every run starts from the
same empty state regardless of what is installed on the machine.
"""

from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture(autouse=True)
def _isolate_outfall_caches(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OUTFALL_RUNTIME_DIR", str(tmp_path / "outfall-runtime"))
    monkeypatch.setenv("OUTFALL_MODELS_DIR", str(tmp_path / "outfall-models"))
