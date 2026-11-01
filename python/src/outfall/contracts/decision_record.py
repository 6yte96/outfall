"""The decision record — shadow telemetry for the agentic rewrite (P4).

Every turn makes a decision the product cares about: *answer locally*, *borrow
instruction* (Mode 1), or *delegate the work* (Mode 2). Today that decision is
implicit in the code path. This module makes it an explicit, append-only record so
that three separate needs can be met without changing behaviour:

* **measurement** — which signals actually predict an escalation (`ARCHITECTURE-LENS.md`
  D1: inferred estimate always, declared assessment when the worker offers one);
* **provenance** — what crossed, as which payload tier, under which policy (D2);
* **the lesson seed** — escalation decisions are training candidates, quarantined
  until reviewed (D4).

It is **shadow**: nothing here is read back to make a routing decision. Writing a
record must never change what the router does, so the writer is best-effort and a
failure is reported, not raised.

Nothing in a record is task text. A record carries *signals and counts*, never the
conversation: a shadow log that captured prompts would be a second copy of
everything the privacy gate exists to protect.

Pure: no I/O, so the estimator and the builder are testable on their own.
"""

from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, Field

DecisionMode = Literal["answer", "help", "delegate", "unknown"]
TurnKind = Literal["prose", "tool"]
OutcomeKind = Literal["answered", "helped", "delegated", "stayed", "refused", "failed", "cancelled"]
PayloadTier = Literal["brief", "material", "conversation"]
LessonState = Literal["none", "quarantined", "approved", "rejected"]

#: A declared self-assessment is worker-authored prose. It is capped so a runaway
#: generation cannot turn one record into a document, and because the record is a
#: signal store, not a transcript.
MAX_DECLARED_CHARS = 500

#: Signals that a tool result looks like a failure. Heuristic by design: it only
#: decides whether a turn is *marked* as following a failure (the `recovered`
#: metric), never whether anything is escalated.
_ERROR_RE = re.compile(
    r"(?i)(\berror\b|\btraceback\b|exception|\bfailed\b|command not found|"
    r"permission denied|no such file|not found|exit code [1-9]|exit status [1-9])"
)


class ComplexityEstimate(BaseModel):
    """The router's model-agnostic view of how hard this turn looks."""

    score: float = 0.0
    signals: list[str] = Field(default_factory=list)
    tokens: int = 0
    tools: int = 0
    history: int = 0


class DeclaredAssessment(BaseModel):
    """What the worker said about its own ability, when it says anything."""

    mode: DecisionMode
    why: str = ""
    confidence: float | None = None


class TurnInfo(BaseModel):
    kind: TurnKind
    tools: int = 0
    messages: int = 0


class DecisionChoice(BaseModel):
    mode: DecisionMode
    reason: str
    policy: str = "v1"


class Outcome(BaseModel):
    kind: OutcomeKind
    #: The turn followed a failed tool result — the observable "it stumbled" signal.
    recovered: bool = False
    latencyMs: int | None = None
    tokensIn: int = 0
    tokensOut: int = 0
    status: int | None = None


class CrossingRef(BaseModel):
    tier: PayloadTier | None = None
    chars: int = 0
    keptFraction: float = 0.0
    ledgerId: str | None = None


class LessonMark(BaseModel):
    candidate: bool = False
    state: LessonState = "none"


class SelfAssessment(BaseModel):
    inferred: ComplexityEstimate = Field(default_factory=ComplexityEstimate)
    declared: DeclaredAssessment | None = None


class DecisionRecord(BaseModel):
    ts: str
    tenant: str = "local"
    taskId: str
    turn: TurnInfo
    selfAssessment: SelfAssessment = Field(default_factory=lambda: SelfAssessment())
    decision: DecisionChoice
    outcome: Outcome
    crossing: CrossingRef = Field(default_factory=CrossingRef)
    lesson: LessonMark = Field(default_factory=LessonMark)

    model_config = {"populate_by_name": True, "extra": "ignore"}


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for part in content:
            if isinstance(part, str):
                parts.append(part)
            elif isinstance(part, dict) and isinstance(part.get("text"), str):
                parts.append(part["text"])
        return "".join(parts)
    return "" if content is None else str(content)


def tool_results_look_failed(messages: list[dict[str, Any]]) -> bool:
    """True when a tool result in this turn reads like a failure."""
    return any(
        m.get("role") == "tool" and _ERROR_RE.search(_text_of(m.get("content"))) for m in messages
    )


def estimate_complexity(
    messages: list[dict[str, Any]], tools: list[dict[str, Any]] | None
) -> ComplexityEstimate:
    """A transparent v1 estimate — shape and failure, never task keywords.

    Keyword lists are brittle across domains and languages, so this reads only
    structure: how much conversation, how many tools, how deep the history, and
    whether a tool has already failed. It is deliberately simple; the point is to
    have a *recorded* estimate that can be compared against outcomes later, not to
    be right today.
    """
    chars = 0
    history = 0
    for m in messages:
        role = m.get("role")
        if role == "system":
            continue
        history += 1
        chars += len(_text_of(m.get("content")))
        for call in m.get("tool_calls") or []:
            chars += len(str(call))

    tool_count = len(tools or [])
    tokens = max(1, chars // 4)
    signals: list[str] = []
    score = 0.0

    if tokens >= 700:
        signals.append("long_context")
        score += 0.35
    if history >= 8:
        signals.append("deep_history")
        score += 0.2
    if tool_count >= 4:
        signals.append("many_tools")
        score += 0.2
    if tool_results_look_failed(messages):
        signals.append("tool_error")
        score += 0.25

    return ComplexityEstimate(
        score=round(min(1.0, score), 4),
        signals=signals,
        tokens=tokens,
        tools=tool_count,
        history=history,
    )


def build_decision_record(
    *,
    ts: str,
    task_id: str,
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None,
    turn_kind: TurnKind,
    mode: DecisionMode,
    reason: str,
    outcome_kind: OutcomeKind,
    declared: DeclaredAssessment | None = None,
    latency_ms: int | None = None,
    tokens_in: int = 0,
    tokens_out: int = 0,
    status: int | None = None,
    crossed: bool = False,
    crossing: dict[str, Any] | None = None,
    tenant: str = "local",
    policy: str = "v1",
) -> DecisionRecord:
    """Assemble one record. Callers pass counts and enum-shaped reasons only."""
    estimate = estimate_complexity(messages, tools)
    recovered = "tool_error" in estimate.signals
    if declared is not None and len(declared.why) > MAX_DECLARED_CHARS:
        declared = declared.model_copy(update={"why": declared.why[:MAX_DECLARED_CHARS]})

    tier: PayloadTier | None = None
    chars = 0
    kept = 0.0
    ledger_id: str | None = None
    if crossed and crossing:
        # Today the only tier that can cross is the worker-authored brief (D2
        # keeps `material` off until a policy enables it).
        tier = "brief"
        chars = int(crossing.get("crossedChars") or 0)
        kept = float(crossing.get("keptFraction") or 0.0)
        ledger_id = crossing.get("taskId")

    candidate = crossed or recovered or outcome_kind in ("failed", "refused")

    return DecisionRecord(
        ts=ts,
        tenant=tenant,
        taskId=task_id,
        turn=TurnInfo(kind=turn_kind, tools=estimate.tools, messages=estimate.history),
        selfAssessment=SelfAssessment(inferred=estimate, declared=declared),
        decision=DecisionChoice(mode=mode, reason=reason, policy=policy),
        outcome=Outcome(
            kind=outcome_kind,
            recovered=recovered,
            latencyMs=latency_ms,
            tokensIn=tokens_in,
            tokensOut=tokens_out,
            status=status,
        ),
        crossing=CrossingRef(tier=tier, chars=chars, keptFraction=kept, ledgerId=ledger_id),
        lesson=LessonMark(candidate=candidate, state="quarantined" if candidate else "none"),
    )


def summarise(records: list[dict[str, Any]]) -> dict[str, Any]:
    """Counts for the dashboard. Pure so the shape is testable."""
    by_mode: dict[str, int] = {}
    by_outcome: dict[str, int] = {}
    candidates = 0
    recovered = 0
    scores: list[float] = []
    for r in records:
        mode = (r.get("decision") or {}).get("mode")
        if mode:
            by_mode[mode] = by_mode.get(mode, 0) + 1
        kind = (r.get("outcome") or {}).get("kind")
        if kind:
            by_outcome[kind] = by_outcome.get(kind, 0) + 1
        if (r.get("lesson") or {}).get("candidate"):
            candidates += 1
        if (r.get("outcome") or {}).get("recovered"):
            recovered += 1
        score = ((r.get("selfAssessment") or {}).get("inferred") or {}).get("score")
        if isinstance(score, (int, float)):
            scores.append(float(score))
    return {
        "total": len(records),
        "byMode": by_mode,
        "byOutcome": by_outcome,
        "lessonCandidates": candidates,
        "recovered": recovered,
        "avgComplexity": round(sum(scores) / len(scores), 4) if scores else 0.0,
    }


__all__ = [
    "MAX_DECLARED_CHARS",
    "ComplexityEstimate",
    "CrossingRef",
    "DecisionChoice",
    "DecisionMode",
    "DecisionRecord",
    "DeclaredAssessment",
    "LessonMark",
    "Outcome",
    "OutcomeKind",
    "PayloadTier",
    "SelfAssessment",
    "TurnInfo",
    "TurnKind",
    "build_decision_record",
    "estimate_complexity",
    "summarise",
    "tool_results_look_failed",
]
