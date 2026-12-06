"""Port of `src/privacy/detector.ts` — critical-info scanner (keys, emails, PII…)."""

from __future__ import annotations

import re
from dataclasses import dataclass

from outfall.contracts import PrivacyPatternConfig

from .types import DetectorHit, Severity

MAX_MATCHES_PER_HIT = 10

_SEVERITY_RANK: dict[Severity, int] = {"low": 0, "high": 1, "critical": 2}


@dataclass(frozen=True)
class _Builtin:
    label: str
    re: re.Pattern[str]
    severity: Severity
    # Which capture group holds the value to redact. 0 means the whole match.
    # `password=hunter2` must keep the key name and redact only the value.
    value_group: int = 0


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
    # GitHub / GitLab tokens. The `sk-` family above never matched them, so a
    # `ghp_…` pasted into a conversation left the machine verbatim — caught by
    # kaggle/prove_gate.py, which sends one through a real delegation and asserts
    # on what the frontier provider was handed. `github_pat_` is the fine-grained
    # shape; `glpat-` is GitLab's.
    _Builtin(
        "github-token",
        re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{20,})\b"),
        "critical",
    ),
    _Builtin("gitlab-token", re.compile(r"\bglpat-[A-Za-z0-9_\-]{20,}\b"), "critical"),
    # Provider key families the generic `sk-` rule never matched. Each one was
    # verified to cross the gate verbatim before this rule existed — the prefix
    # is what makes the shape unmistakable, so no model or heuristic is needed.
    # (Stripe's `pk_` keys are publishable and deliberately not matched.)
    _Builtin(
        "stripe-key",
        re.compile(r"\b(?:sk|rk)_(?:live|test)_[A-Za-z0-9]{16,}\b"),
        "critical",
    ),
    # Slack bot/user/app/refresh tokens: `xoxb-`, `xoxp-`, `xoxa-`, `xoxr-`, `xoxs-`.
    _Builtin("slack-token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b"), "critical"),
    # Google API keys are exactly `AIza` + 35 URL-safe characters.
    _Builtin("google-api-key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"), "critical"),
    _Builtin("huggingface-token", re.compile(r"\bhf_[A-Za-z0-9]{30,}\b"), "critical"),
    _Builtin("npm-token", re.compile(r"\bnpm_[A-Za-z0-9]{30,}\b"), "critical"),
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
        # A leading `\b` cannot match *before* a `+` (space and plus are both non-word),
        # so the engine re-anchors after the sign and emits `+[REDACTED:phone]` — a
        # stranded plus in text the user reads. An explicit lookbehind instead lets
        # the whole number including its `+` be the match. The trailing guard stays a
        # permissive `\b`: a period-suffixed number must still be caught, because the
        # generaliser declines those (its `(?![\w.])` blocks a trailing sentence dot)
        # and this stage is the only thing standing behind it.
        re.compile(r"(?<![\w.+])(?:\+\d{1,3}[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}\b"),
        "high",
    ),
    # International numbers. The 3-3-4 pattern above is North-American in shape, so
    # `+44 20 7946 0958` and `+33 1 42 68 53 00` slipped past it entirely — a PII
    # leak in a product whose only promise is that this does not leave the machine.
    # A literal `+` is a strong enough signal to allow looser grouping: erring
    # toward redaction is the correct bias for a gate, and false positives only
    # cost a placeholder in a brief the external model reads. Group sizes vary by
    # country (1 to 4 digits), so they are bounded rather than fixed; the final
    # group must still be 2-4 digits, which every real national number satisfies.
    _Builtin(
        "phone",
        re.compile(r"(?<![\w+])\+\d{1,3}[\s.-]?(?:\(?\d{1,4}\)?[\s.-]?){1,4}\d{2,4}\b"),
        "high",
    ),
    # Trunk-prefixed national format (`020 7946 0958`), which is how UK local
    # numbers are normally written — no `+` in sight. Explicit separators are
    # required so an unbroken 10-digit order or account number cannot match.
    _Builtin(
        "phone",
        re.compile(r"(?<![\w.])0\d{1,4}[\s.-]\(?\d{3,4}\)?[\s.-]\d{3,4}\b"),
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
    # Plain-text credentials. A password is not key-shaped, so the rules above
    # never saw `password=Sup3rS3cret!` and "block on critical" never fired.
    # Keep the key name; redact only the value (value_group=1).
    #
    # The lookbehind excludes a *letter* but not `_` or a digit, because the
    # shape that actually appears in logs and compose files is prefixed:
    # `DB_PASSWORD=`, `MYSQL_ROOT_PASSWORD=`, `MY_REFRESH_TOKEN=`. A leading
    # `\b` could not match after `_` (a word character), so those env-var forms
    # were invisible to a rule that claimed to cover them.
    _Builtin(
        "password",
        re.compile(
            r"(?<![A-Za-z])(?:password|passwd|pass|pwd|secret|token|api[_-]?key)\s*[:=]\s*"
            r"(\"[^\"]+\"|'[^']+'|\S+)",
            re.IGNORECASE,
        ),
        "high",
        value_group=1,
    ),
    # Prose: "user admin pass hunter2". The negative lookahead keeps ordinary
    # instructions ("pass the tests", "pass it along") out. The value must also
    # look credential-shaped — contain a digit or a symbol — because otherwise
    # normal prose ("the tests pass alone and fail together") reads as a
    # password and the gate over-redacts every review comment. A purely
    # alphabetic password is still caught in its explicit form
    # (`password=correcthorse`), which is the shape that actually appears.
    _Builtin(
        "password",
        re.compile(
            r"\bpass(?:word)?\s+(?!the\b|a\b|an\b|it\b|this\b|that\b|your\b|my\b|"
            r"all\b|tests?\b|through\b|along\b|over\b|on\b|back\b)"
            r"(?=\S*[0-9!@#$%^&*_+=~-])(\S{4,})",
            re.IGNORECASE,
        ),
        "high",
        value_group=1,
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


def _collect(
    pattern: re.Pattern[str], text: str, *, luhn: bool = False, group: int = 0
) -> list[str]:
    out: list[str] = []
    for m in pattern.finditer(text):
        value = m.group(group)
        if not value:
            continue
        if luhn and not _luhn_ok(value):
            continue
        out.append(value)
        if len(out) >= MAX_MATCHES_PER_HIT:
            break
    return out


def _merge_hits(hits: list[DetectorHit]) -> list[DetectorHit]:
    """Collapse hits that share a label, and drop contained matches.

    Several built-in patterns describe overlapping shapes of the same value — an
    international number matches both the 3-3-4 rule and the looser country-code
    rule, and a credit card can also read as a phone. Left alone the audit log
    records the same secret twice, and the removal count overstates what was
    actually stripped. A shorter match wholly inside a longer one is redundant:
    `redact_text` replaces longest-first, so the short match is already gone by
    the time it would be applied.
    """
    order: list[str] = []
    merged: dict[str, DetectorHit] = {}
    for h in hits:
        existing = merged.get(h.label)
        if existing is None:
            merged[h.label] = DetectorHit(severity=h.severity, label=h.label, matches=list(h.matches))
            order.append(h.label)
            continue
        # Keep the most severe classification if two patterns disagree.
        if _SEVERITY_RANK[h.severity] > _SEVERITY_RANK[existing.severity]:
            existing.severity = h.severity
        existing.matches.extend(h.matches)

    for label in order:
        hit = merged[label]
        uniq = list(dict.fromkeys(hit.matches))
        kept = [m for m in uniq if not any(m != other and m in other for other in uniq)]
        hit.matches = kept
    return [merged[label] for label in order]


def detect_critical_info(text: str, opts: DetectOptions | None = None) -> list[DetectorHit]:
    hits: list[DetectorHit] = []
    for p in BUILTIN_PATTERNS:
        matches = _collect(p.re, text, luhn=p.label == "credit-card", group=p.value_group)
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
    return _merge_hits(hits)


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
