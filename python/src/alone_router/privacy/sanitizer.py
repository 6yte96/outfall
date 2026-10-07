"""The privacy gate between the local worker and any remote AI.

Nothing leaves the perimeter without passing through here.

**Redaction is deterministic and always applied.** The detector matches known
sensitive shapes (keys, tokens, emails, PII) and replaces each match with a
label placeholder. There is no model-in-the-loop rewriting: an LLM handed
already-redacted text can only paraphrase what is left, so it cannot improve
privacy — while costing a full generation on the critical path of every
delegation and opening a prompt-injection surface (untrusted content is fed to a
model that then emits the content that gets forwarded).

So the gate has three deterministic steps and no model: redact, rescan, block
what is still critical.
"""

from __future__ import annotations

from datetime import UTC, datetime

from alone_router.contracts import PrivacyConfig
from alone_router.providers.local.base import ILocalProvider

from .audit import AuditLogger
from .detector import DetectOptions, detect_critical_info, redact_text
from .types import AuditEntry, DetectorHit, SanitizeRequest, SanitizeResult

Message = dict[str, str]  # {"role": str, "content": str}


def _utc_now() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _chars(messages: list[Message]) -> int:
    return sum(len(m.get("content", "")) for m in messages)


def _make_audit(
    req: SanitizeRequest,
    outcome: str,
    hits: list[DetectorHit],
    messages_in: list[Message],
    messages_out: list[Message],
) -> AuditEntry:
    return AuditEntry(
        timestamp=_utc_now(),
        task_id=req.task_id,
        target_provider=req.target_provider,
        target_model=req.target_model,
        outcome=outcome,  # type: ignore[arg-type]
        hits=hits,
        messages_in=len(messages_in),
        messages_out=len(messages_out),
        chars_in=_chars(messages_in),
        chars_out=_chars(messages_out),
    )


class PrivacySanitizer:
    def __init__(
        self,
        config: PrivacyConfig,
        worker: ILocalProvider | None = None,
        audit: AuditLogger | None = None,
    ) -> None:
        """`worker` is accepted for call-site compatibility and ignored.

        Redaction no longer runs a model in the loop, so the gate has no use for
        a local provider. Kept as a positional no-op rather than removed so
        existing callers (`AloneRouter._rebuild_privacy`, tests) do not change.
        """
        self._config = config
        self._audit = audit or AuditLogger(config.audit_log_path)

    @property
    def config(self) -> PrivacyConfig:
        return self._config

    @property
    def audit(self) -> AuditLogger:
        return self._audit

    def reconfigure(self, config: PrivacyConfig, worker: ILocalProvider | None = None) -> None:
        """`worker` is accepted for compatibility and ignored — see `__init__`."""
        self._config = config

    @property
    def _block_on_critical(self) -> bool:
        return self._config.block_on_critical is not False

    def _scan(self, messages: list[Message]) -> list[DetectorHit]:
        all_hits: list[DetectorHit] = []
        for m in messages:
            all_hits.extend(detect_critical_info(m.get("content", ""), DetectOptions(custom=self._config.patterns)))
        return all_hits

    async def sanitize(self, messages: list[Message], req: SanitizeRequest) -> SanitizeResult:
        """Redact, rescan, and block anything still critical.

        Deterministic at every step: the detector is the only thing that decides
        what is sensitive, so this cannot be talked out of its verdict by model
        output or by untrusted content in the conversation.
        """
        chars_in = _chars(messages)
        all_hits = self._scan(messages)

        if not all_hits:
            audit = _make_audit(req, "pass", [], messages, messages)
            await self._audit.record(audit)
            return SanitizeResult(messages=messages, outcome="pass", hits=[], audit=audit)

        out = [
            {"role": m.get("role", ""), "content": redact_text(m.get("content", ""), all_hits)} for m in messages
        ]

        # Rescan what actually survived redaction. A hit here means the detector
        # found something the first pass did not fully cover, so redact again and
        # re-verify rather than assuming the first pass was complete.
        remaining = self._scan(out)
        if remaining:
            out = [{"role": m.get("role", ""), "content": redact_text(m.get("content", ""), remaining)} for m in out]

        still_critical = self._scan(out)
        if any(h.severity == "critical" for h in still_critical) and self._block_on_critical:
            return await self._block(messages, remaining or all_hits, req, chars_in)

        audit = _make_audit(req, "redacted", all_hits, messages, out)
        await self._audit.record(audit)
        return SanitizeResult(messages=out, outcome="redacted", hits=all_hits, audit=audit)

    async def _block(
        self,
        messages: list[Message],
        hits: list[DetectorHit],
        req: SanitizeRequest,
        chars_in: int,
    ) -> SanitizeResult:
        audit = AuditEntry(
            timestamp=_utc_now(),
            task_id=req.task_id,
            target_provider=req.target_provider,
            target_model=req.target_model,
            outcome="blocked",
            hits=hits,
            messages_in=len(messages),
            messages_out=0,
            chars_in=chars_in,
            chars_out=0,
        )
        await self._audit.record(audit)
        return SanitizeResult(messages=[], outcome="blocked", hits=hits, audit=audit)


__all__ = ["PrivacySanitizer"]
