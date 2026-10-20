"""The privacy gate: detect, generalise, redact, rescore, audit, vault.

Exports resolve lazily (PEP 562) — the same reason as `outfall.contracts`: the
callers that must run in a minimal environment are not the callers that need the
whole gate. The dataset validator imports `detector` (pure regex, no I/O) to
prove a training row does not leak the machine it was written on, and eager
re-exports made that import pull `sanitizer` → the provider registry → httpx,
which a torch-only training environment does not have. `import outfall.privacy`
behaviour is unchanged for the gateway, the CLI and the tests.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # keeps the names visible to mypy and to editors
    from .audit import AuditLogger
    from .detector import DetectOptions, detect_critical_info, redact_text
    from .sanitizer import PrivacySanitizer
    from .types import AuditEntry, DetectorHit, SanitizeRequest, SanitizeResult

__all__ = [
    "AuditEntry",
    "AuditLogger",
    "DetectOptions",
    "DetectorHit",
    "PrivacySanitizer",
    "SanitizeRequest",
    "SanitizeResult",
    "detect_critical_info",
    "redact_text",
]

_SOURCE: dict[str, str] = {
    "AuditLogger": ".audit",
    "DetectOptions": ".detector",
    "detect_critical_info": ".detector",
    "redact_text": ".detector",
    "PrivacySanitizer": ".sanitizer",
    "AuditEntry": ".types",
    "DetectorHit": ".types",
    "SanitizeRequest": ".types",
    "SanitizeResult": ".types",
}


def __getattr__(name: str) -> Any:
    module = _SOURCE.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(module, __name__), name)
    globals()[name] = value  # cache — the next access is a dict lookup
    return value


def __dir__() -> list[str]:
    return sorted(__all__)
