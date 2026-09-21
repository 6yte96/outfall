"""Port of `src/privacy/detector.ts` — critical-info scanner (keys, emails, PII…)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from alone_router.contracts import PrivacyPatternConfig

from .types import DetectorHit, Severity

MAX_MATCHES_PER_HIT = 10


@dataclass(frozen=True)
class _Builtin:
    label: str
    re: re.Pattern[str]
    severity: Severity


BUILTIN_PATTERNS: list[_Builtin] = [
    _Builtin(
        "aws-access-key",
        re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
        "critical",
    ),
    _Builtin(
        "private-key",
        re.compile(
            r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----[\s\S]{0,400}?"
            r"-----END (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"
        ),
        "critical",
    ),
    _Builtin("api-key", re.compile(r"\b(?:sk|pk|rk|gk)-[A-Za-z0-9_\-]{16,}\b"), "critical"),
    _Builtin(
        "jwt",
        re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\b"),
        "critical",
    ),
    _Builtin(
        "database-url",
        re.compile(r"\b(?:postgres|mysql|mongodb|redis)(?:\+\w+)?:\/\/[^\s\"'`]+"),
        "critical",
    ),
    _Builtin("bearer-token", re.compile(r"\bBearer\s+[A-Za-z0-9._\-]{16,}\b"), "high"),
    _Builtin("email", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "high"),
    _Builtin(
        "phone",
        re.compile(r"\b(?:\+?\d{1,3}[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}\b"),
        "high",
    ),
    _Builtin("ssn", re.compile(r"\b\d{3}-\d{2}-\d{4}\b"), "critical"),
    _Builtin("credit-card", re.compile(r"\b(?:\d{4}[\s-]?){3}\d{4}\b"), "critical"),
    _Builtin(
        "ip-address",
        re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b"),
        "high",
    ),
    _Builtin(
        "url-credentials",
        re.compile(r"\bhttps?:\/\/[^\s\"'`]*:[^\s\"'`@]*@[^\s\"'`]+\b"),
        "critical",
    ),
]


@dataclass
class DetectOptions:
    custom: list[PrivacyPatternConfig] | None = None


def _luhn_ok(raw: str) -> bool:
    digits = [int(c) for c in raw if c.isdigit()]
    if len(digits) < 13 or len(digits) > 19:
        return False
    total = 0
    parity = len(digits) % 2
    for i, d in enumerate(digits):
        if i % 2 == parity:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def _collect(pattern: re.Pattern[str], text: str, *, luhn: bool = False) -> list[str]:
    out: list[str] = []
    for m in pattern.finditer(text):
        value = m.group(0)
        if luhn and not _luhn_ok(value):
            continue
        out.append(value)
        if len(out) >= MAX_MATCHES_PER_HIT:
            break
    return out


def detect_critical_info(text: str, opts: DetectOptions | None = None) -> list[DetectorHit]:
    hits: list[DetectorHit] = []
    for p in BUILTIN_PATTERNS:
        matches = _collect(p.re, text, luhn=p.label == "credit-card")
        if matches:
            hits.append(DetectorHit(severity=p.severity, label=p.label, matches=matches))
    for c in opts.custom if opts and opts.custom else []:
        try:
            re_ = re.compile(c.regex)
            matches = _collect(re_, text)
            if matches:
                hits.append(DetectorHit(severity=c.severity, label=c.label, matches=matches))
        except re.error:
            continue
    return hits


def redact_text(text: str, hits: list[DetectorHit]) -> str:
    out = text
    # Longest first so a full AWS key is replaced before a prefix fragment.
    replacements: list[tuple[str, str]] = []
    for hit in hits:
        for m in hit.matches:
            replacements.append((m, f"[REDACTED:{hit.label}]"))
    replacements.sort(key=lambda pair: len(pair[0]), reverse=True)
    for raw, placeholder in replacements:
        out = out.replace(raw, placeholder)
    return out


__all__ = ["BUILTIN_PATTERNS", "DetectOptions", "detect_critical_info", "redact_text"]
