"""The privacy gate between the local worker and any remote AI.

Nothing leaves the perimeter without passing through here, in two deterministic
stages:

1. **Generalise** (`generalise.py`) — remove what identifies the *machine*: file
   paths, hostnames, repository and organisation names, internal addresses, ticket
   ids. None of that is a secret, so the credential detector never sees it, and
   it is the part that actually profiles the user.
2. **Redact** (`detector.py`) — replace credential-shaped values (keys, tokens,
   emails, card numbers) with labelled placeholders, then rescan and block
   anything critical that survives.

No model is involved at either stage. An LLM handed already-redacted text can
only paraphrase what is left, so it cannot improve on this — while costing a
generation on the critical path of every delegation and opening a
prompt-injection surface where untrusted content is fed to a model whose output
gets forwarded.

The worker prompt asks for a generalised task and a fine-tuned worker produces
one. This floor exists because an untrained worker will not: it restates the
user's context in its DELEGATE line, and that must not be what decides whether
the machine leaks.
"""

from __future__ import annotations

from datetime import UTC, datetime

from alone_router.contracts import PrivacyConfig
from alone_router.providers.local.base import ILocalProvider

from .audit import AuditLogger
from .detector import DetectOptions, detect_critical_info, redact_text
from .generalise import generalise, needs_generalisation
from .types import AuditEntry, DetectorHit, SanitizeOutcome, SanitizeRequest, SanitizeResult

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
        """Generalise machine context, redact credentials, block what survives.

        Two different jobs, in this order:

        1. **Generalise.** Remove what identifies the machine and its owner —
           paths, hostnames, repo and org names, internal addresses, ticket ids.
           These are not secrets, so the credential detector never flagged them,
           and they are what actually profiles the user. Deterministic, by rule.

           This is the **floor**. The worker prompt asks for a generalised task,
           and a fine-tuned worker produces one — but an untrained 3B worker will
           restate the user's context in its DELEGATE line, and that must not be
           the thing that decides whether the machine leaks.

        2. **Redact.** Replace credential-shaped values (keys, tokens, emails)
           with labelled placeholders, then rescan.

        Neither step involves a model, so untrusted content cannot influence the
        verdict, and a model that "refuses to sanitise" changes nothing.
        """
        chars_in = _chars(messages)

        # --- 1. generalise machine context -------------------------------
        out: list[Message] = []
        removed: dict[str, int] = {}
        for m in messages:
            content = m.get("content", "")
            if needs_generalisation(content):
                res = generalise(content)
                content = res.text
                for kind, n in res.removed.items():
                    removed[kind] = removed.get(kind, 0) + n
            out.append({"role": m.get("role", ""), "content": content})

        # --- 2. detect + redact credentials ------------------------------
        all_hits = self._scan(out)

        if not all_hits:
            outcome: SanitizeOutcome = "generalised" if removed else "pass"
            audit = _make_audit(req, outcome, [], messages, out)
            await self._audit.record(audit)
            return SanitizeResult(
                messages=out, outcome=outcome, hits=[], audit=audit, generalised=removed
            )

        out = [
            {"role": m.get("role", ""), "content": redact_text(m.get("content", ""), all_hits)} for m in out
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
        return SanitizeResult(
            messages=out, outcome="redacted", hits=all_hits, audit=audit, generalised=removed
        )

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
