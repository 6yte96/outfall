"""Typed contracts shared by the gateway, the router and the CLI.

The models are pydantic, and the exports here resolve lazily (PEP 562) so that
pydantic is only needed by the code that actually builds a model. The modules
that have to run *without* the gateway stack — `contracts/worker_protocol.py`
(the worker's wire format) and the dataset builder behind it — are imported by
the training kernel, which installs torch/transformers/peft and nothing else;
an eager re-export made `stage_dataset()` die on `No module named 'pydantic'`
in a torch-only environment. `from outfall.contracts import RouterConfig` is
still one statement, it just no longer happens because a parser was imported.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # keeps the names visible to mypy and to editors
    from outfall.contracts.types import (
        Artifact,
        ContextItem,
        DecisionLogConfig,
        Delegation,
        DelegationConfig,
        DelegationDefaults,
        DelegationResult,
        DelegationTarget,
        EventType,
        FallbackRef,
        KnowledgeConfig,
        LocalModelConfig,
        PrivacyConfig,
        PrivacyPatternConfig,
        ProviderAccount,
        ProviderConfig,
        ProviderPricing,
        ProviderQuota,
        RequestLogConfig,
        ResponseFormat,
        ResponseStyleConfig,
        RouterConfig,
        RouterEvent,
        StyleMode,
        TaskConstraints,
        TeacherConfig,
        WorkerConfig,
    )

__all__ = [
    "Artifact",
    "ContextItem",
    "Delegation",
    "DelegationConfig",
    "DelegationDefaults",
    "DelegationResult",
    "DelegationTarget",
    "EventType",
    "FallbackRef",
    "KnowledgeConfig",
    "LocalModelConfig",
    "PrivacyConfig",
    "PrivacyPatternConfig",
    "ProviderAccount",
    "ProviderConfig",
    "ProviderPricing",
    "ProviderQuota",
    "DecisionLogConfig",
    "RequestLogConfig",
    "ResponseFormat",
    "ResponseStyleConfig",
    "RouterConfig",
    "RouterEvent",
    "StyleMode",
    "TaskConstraints",
    "TeacherConfig",
    "WorkerConfig",
]

_MODELS = "outfall.contracts.types"


def __getattr__(name: str) -> Any:
    if name not in __all__:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(_MODELS), name)
    globals()[name] = value  # cache — the next access is a dict lookup
    return value


def __dir__() -> list[str]:
    return sorted(__all__)
