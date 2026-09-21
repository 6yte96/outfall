"""Port of `src/privacy/sanitizer.ts` — the privacy gate between worker and any remote AI.

Nothing leaves the perimeter without passing through here: outbound messages are
scanned for critical info, and when found, the worker model itself rewrites them
into sanitized form before forwarding. Deterministic redaction is the fallback;
hard-blocking is the last line of defense.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import cast

from alone_router.contracts import PrivacyConfig
from alone_router.providers.local.base import GenerateOptions, ILocalProvider

from .audit import AuditLogger
from .detector import DetectOptions, detect_critical_info, redact_text
from .types import AuditEntry, DetectorHit, SanitizeOutcome, SanitizeRequest, SanitizeResult

_REWRITE_MSG_RE = re.compile(r"^MSG\s+(\d+):\s*([\s\S]*)$", re.MULTILINE)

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
        self._config = config
        self._worker = worker
        self._audit = audit or AuditLogger(config.audit_log_path)

    @property
    def config(self) -> PrivacyConfig:
        return self._config

    @property
    def audit(self) -> AuditLogger:
        return self._audit

    def reconfigure(self, config: PrivacyConfig, worker: ILocalProvider | None = None) -> None:
        self._config = config
        if worker is not None:
            self._worker = worker

    @property
    def _block_on_critical(self) -> bool:
        return self._config.block_on_critical is not False

    def _scan(self, messages: list[Message]) -> list[DetectorHit]:
        all_hits: list[DetectorHit] = []
        for m in messages:
            all_hits.extend(detect_critical_info(m.get("content", ""), DetectOptions(custom=self._config.patterns)))
        return all_hits

    async def sanitize(self, messages: list[Message], req: SanitizeRequest) -> SanitizeResult:
        chars_in = _chars(messages)
        all_hits = self._scan(messages)

        if not all_hits:
            audit = _make_audit(req, "pass", [], messages, messages)
            await self._audit.record(audit)
            return SanitizeResult(messages=messages, outcome="pass", hits=[], audit=audit)

        out = messages
        outcome = "redacted"
        # Never send raw secrets to the rewrite worker — only already-redacted text.
        redacted_src = [
            {"role": m.get("role", ""), "content": redact_text(m.get("content", ""), all_hits)} for m in messages
        ]

        if self._config.mode == "rewrite" and self._worker:
            rewritten = await self._rewrite(redacted_src, all_hits)
            if rewritten:
                out = rewritten
                outcome = "rewritten"
            elif self._block_on_critical and any(h.severity == "critical" for h in all_hits):
                return await self._block(messages, all_hits, req, chars_in)

        remaining = self._scan(out)
        if remaining:
            out = [{"role": m.get("role", ""), "content": redact_text(m.get("content", ""), remaining)} for m in out]
            outcome = "redacted"

        still_critical = self._scan(out)
        if any(h.severity == "critical" for h in still_critical) and self._block_on_critical:
            return await self._block(messages, remaining, req, chars_in)

        audit = _make_audit(req, outcome, all_hits, messages, out)
        await self._audit.record(audit)
        return SanitizeResult(messages=out, outcome=cast(SanitizeOutcome, outcome), hits=all_hits, audit=audit)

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

    async def _rewrite(
        self,
        messages: list[Message],
        hits: list[DetectorHit],
    ) -> list[Message] | None:
        worker = self._worker
        if worker is None:
            return None
        flagged = [(i, m) for i, m in enumerate(messages) if len(m.get("content", "")) > 0]
        labels = ", ".join(sorted({h.label for h in hits}))
        prompt_lines = [
            "You are the privacy rewrite step inside an enterprise AI gateway.",
            f"The following conversation contains sensitive information ({labels}) that must never",
            "reach an external AI model.",
            "Rewrite EVERY message below into a sanitized version:",
            "- Replace each sensitive value with a placeholder like [EMAIL], [API-KEY], [TOKEN], [IP].",
            "- Keep the structure, intent, and non-sensitive content intact.",
            '- Output exactly one line per message: "MSG <index>: <sanitized text>"',
            "",
        ]
        prompt_lines.extend(f"MSG {i}: {m.get('content', '')}" for i, m in flagged)
        try:
            res = await worker.generate(
                [
                    {
                        "role": "system",
                        "content": "You output only sanitized rewrites, never the original sensitive text.",
                    },
                    {"role": "user", "content": "\n".join(prompt_lines)},
                ],
                GenerateOptions(max_tokens=1024, temperature=0.1, stop=["<|im_end|>"]),
            )
            out = [dict(m) for m in messages]
            seen = 0
            for m in _REWRITE_MSG_RE.finditer(res.text):
                idx = int(m.group(1))
                text = m.group(2).strip()
                if 0 <= idx < len(out) and text:
                    out[idx] = {**out[idx], "content": text}
                    seen += 1
            return out if seen == len(flagged) else None
        except Exception:
            return None


__all__ = ["PrivacySanitizer"]
