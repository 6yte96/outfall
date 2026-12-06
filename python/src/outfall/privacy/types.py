"""Port of `src/privacy/types.ts` — privacy gate types."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

from outfall.contracts import PrivacyConfig, PrivacyPatternConfig

Severity = Literal["critical", "high", "low"]

# `pass`        nothing machine-specific or credential-shaped was found
# `generalised` machine context removed, nothing credential-shaped found
# `redacted`    credential-shaped values replaced with labelled placeholders
# `blocked`     something critical survived; nothing is forwarded
#
# "rewritten" is retained only so historical audit logs still parse. It is no
# longer produced: redaction is deterministic and a model in the gate was the
# wrong design — see docs/history/HANDOFF.md §7b.
SanitizeOutcome = Literal["pass", "generalised", "redacted", "blocked", "rewritten"]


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
    # How many harness tool definitions crossed the gate with this call.
    definitions: int = 0


@dataclass
class SanitizeResult:
    messages: list[dict]
    outcome: SanitizeOutcome
    hits: list[DetectorHit]
    audit: AuditEntry
    # What the generalisation stage removed: {"path": 2, "host": 1, ...}.
    # Distinct from `hits`, which are credential-shaped findings.
    generalised: dict[str, int] = field(default_factory=dict)
    # Tool definitions after the gate, with names and schema keys untouched.
    tools: list[dict] | None = None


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
