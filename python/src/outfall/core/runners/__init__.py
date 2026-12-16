"""Runner drivers + manager — local model control plane (dashboard backend).

The names below resolve lazily (PEP 562). Two consumers share this package and
have nothing else in common: the control plane (httpx, the `gh` driver,
llama.cpp probing) and `core/worker_train.py`, which needs `hardware` and
nothing else. Eager imports made a torch-only environment — the training kernel,
which installs torch/transformers/peft and no gateway dependencies at all — die
on `No module named 'httpx'` before it ran a single step.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # keeps the names visible to mypy and to editors
    from outfall.core.runners.hardware import HardwareProbe, probe
    from outfall.core.runners.llamacpp import LlamaCppRunner
    from outfall.core.runners.manager import RunnerManager
    from outfall.core.runners.unsloth import UnslothRunner
    from outfall.core.runners.vllm import VllmRunner

__all__ = ["HardwareProbe", "LlamaCppRunner", "RunnerManager", "UnslothRunner", "VllmRunner", "probe"]

_LAZY: dict[str, str] = {
    "HardwareProbe": "hardware",
    "probe": "hardware",
    "LlamaCppRunner": "llamacpp",
    "RunnerManager": "manager",
    "UnslothRunner": "unsloth",
    "VllmRunner": "vllm",
}


def __getattr__(name: str) -> Any:
    submodule = _LAZY.get(name)
    if submodule is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(f"{__name__}.{submodule}"), name)
    globals()[name] = value  # cache — the next access is a dict lookup
    return value


def __dir__() -> list[str]:
    return sorted(__all__)
