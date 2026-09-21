"""Port of `src/privacy/types.ts` — privacy gate types."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from alone_router.contracts import PrivacyConfig, PrivacyPatternConfig

Severity = Literal["critical", "high", "low"]
SanitizeOutcome = Literal["pass", "rewritten", "redacted", "blocked"]


@dataclass
class DetectorHit:
    severity: Severity
    label: str
    matches: list[str] = field(default_factory=list)


@dataclass
class AuditEntry:
    timestamp: str
    task_id: str
    target_provider: str
    target_model: str
    outcome: SanitizeOutcome
    hits: list[DetectorHit]
    messages_in: int
    messages_out: int
    chars_in: int
    chars_out: int
    kind: str = "privacy"
    sent_keys: list[str] = field(default_factory=list)


@dataclass
class SanitizeResult:
    messages: list[dict]
    outcome: SanitizeOutcome
    hits: list[DetectorHit]
    audit: AuditEntry


@dataclass
class SanitizeRequest:
    task_id: str
    target_provider: str
    target_model: str


__all__ = [
    "AuditEntry",
    "DetectorHit",
    "PrivacyConfig",
    "PrivacyPatternConfig",
    "SanitizeOutcome",
    "SanitizeRequest",
    "SanitizeResult",
    "Severity",
]
