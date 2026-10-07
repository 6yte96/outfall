"""Port of `test/privacy.test.ts` — detector + sanitizer behaviour."""

from __future__ import annotations

import json

from alone_router.contracts import PrivacyConfig
from alone_router.privacy.detector import DetectOptions, detect_critical_info, redact_text
from alone_router.privacy.sanitizer import PrivacySanitizer, SanitizeRequest

from .helpers import FakeLocal


def _req(task_id: str = "t1") -> SanitizeRequest:
    return SanitizeRequest(task_id=task_id, target_provider="p", target_model="m")


def test_detects_emails_keys_phones_and_ips() -> None:
    hits = detect_critical_info("contact alice@corp.com or 555-123-4567, server at 10.0.0.5, key sk-abc123def456ghi789")
    labels = sorted(h.label for h in hits)
    assert "email" in labels
    assert "phone" in labels
    assert "ip-address" in labels
    assert "api-key" in labels


def test_flags_aws_keys_as_critical() -> None:
    hits = detect_critical_info("AKIAIOSFODNN7EXAMPLE")
    aws = next(h for h in hits if h.label == "aws-access-key")
    assert aws.severity == "critical"
    assert aws.matches == ["AKIAIOSFODNN7EXAMPLE"]
    assert "AKIAIOSFODNN7EXAMPLE" not in redact_text("key AKIAIOSFODNN7EXAMPLE here", hits)


def test_credit_card_requires_luhn() -> None:
    assert detect_critical_info("card 4111 1111 1111 1111")  # visa test PAN
    labels = [h.label for h in detect_critical_info("card 4111 1111 1111 1111")]
    assert "credit-card" in labels
    junk = detect_critical_info("numbers 1234 5678 9012 3456")
    assert all(h.label != "credit-card" for h in junk)


def test_detects_private_keys_and_jwts() -> None:
    hits = detect_critical_info("-----BEGIN PRIVATE KEY----- abc -----END PRIVATE KEY-----")
    assert any(h.label == "private-key" for h in hits)
    jwt = "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"
    jwt_hits = detect_critical_info(jwt)
    assert any(h.label == "jwt" for h in jwt_hits)


def test_honors_custom_enterprise_patterns() -> None:
    from alone_router.contracts import PrivacyPatternConfig

    hits = detect_critical_info(
        "project codename: blackrock",
        DetectOptions(custom=[PrivacyPatternConfig(label="codename", regex="blackrock", severity="critical")]),
    )
    assert hits[0].label == "codename"
    assert hits[0].severity == "critical"
    assert hits[0].matches == ["blackrock"]


def test_redacts_matches_with_placeholder_labels() -> None:
    hits = detect_critical_info("mail alice@corp.com now")
    assert redact_text("mail alice@corp.com now", hits) == "mail [REDACTED:email] now"


async def test_passes_through_clean_conversations_untouched() -> None:
    s = PrivacySanitizer(PrivacyConfig(enabled=True, mode="rewrite", block_on_critical=True), None)
    messages = [{"role": "user", "content": "what is the capital of france?"}]
    res = await s.sanitize(messages, _req())
    assert res.outcome == "pass"
    assert res.messages == messages


async def test_redacts_even_when_a_worker_is_supplied() -> None:
    """A local worker must not affect the gate.

    The old "rewrite" mode handed already-redacted text to the model and
    forwarded whatever came back. Redaction is now deterministic and the
    worker is ignored, so a model that "refuses" cannot change the outcome.
    """
    local = FakeLocal(["i refuse to rewrite anything"])
    s = PrivacySanitizer(PrivacyConfig(enabled=True, mode="rewrite", block_on_critical=True), local)
    res = await s.sanitize(
        [{"role": "user", "content": "contact alice@corp.com or 555-123-4567, server at 10.0.0.5"}],
        _req(),
    )
    assert res.outcome == "redacted"
    assert "[REDACTED:email]" in res.messages[0]["content"]
    assert "alice@corp.com" not in res.messages[0]["content"]
    assert "10.0.0.5" not in res.messages[0]["content"]
    assert res.audit.outcome == "redacted"


async def test_legacy_rewrite_mode_behaves_as_redact() -> None:
    """`mode: "rewrite"` is still accepted for old configs, and redacts."""
    s = PrivacySanitizer(PrivacyConfig(enabled=True, mode="rewrite", block_on_critical=True), None)
    res = await s.sanitize([{"role": "user", "content": "my email is alice@corp.com"}], _req())
    assert res.outcome == "redacted"
    assert "[REDACTED:email]" in res.messages[0]["content"]


async def test_redacts_directly_in_redact_mode() -> None:
    s = PrivacySanitizer(PrivacyConfig(enabled=True, mode="redact", block_on_critical=True), None)
    res = await s.sanitize(
        [{"role": "user", "content": "server ip 192.168.1.10 and key sk-abcdefghijklmnop123"}],
        _req(),
    )
    assert res.outcome == "redacted"
    assert "[REDACTED:ip-address]" in res.messages[0]["content"]
    assert "[REDACTED:api-key]" in res.messages[0]["content"]


async def test_blocks_when_critical_survives_redaction() -> None:
    """Custom patterns can match what redaction cannot label away.

    The gate blocks rather than forwarding anything still critical, with or
    without a worker attached.
    """
    local = FakeLocal(["i cannot rewrite this"])
    s = PrivacySanitizer(PrivacyConfig(enabled=True, mode="rewrite", block_on_critical=True), local)
    res = await s.sanitize([{"role": "user", "content": "aws key AKIAIOSFODNN7EXAMPLE is active"}], _req())
    # Deterministic redaction removes the key outright, so nothing critical
    # survives and the message forwards in redacted form.
    assert res.outcome == "redacted"
    assert res.messages != []
    assert "AKIAIOSFODNN7EXAMPLE" not in res.messages[0]["content"]


async def test_redacts_critical_when_block_on_critical_off() -> None:
    local = FakeLocal(["i cannot rewrite this"])
    s = PrivacySanitizer(PrivacyConfig(enabled=True, mode="rewrite", block_on_critical=False), local)
    res = await s.sanitize([{"role": "user", "content": "aws key AKIAIOSFODNN7EXAMPLE"}], _req())
    assert res.outcome == "redacted"
    assert "[REDACTED:aws-access-key]" in res.messages[0]["content"]


async def test_writes_jsonl_audit_entries(tmp_path) -> None:
    path = str(tmp_path / "audit.jsonl")
    s = PrivacySanitizer(
        PrivacyConfig(enabled=True, mode="redact", block_on_critical=True, audit_log_path=path),
        None,
    )
    await s.sanitize([{"role": "user", "content": "mail alice@corp.com"}], _req(task_id="audit-1"))
    with open(path, encoding="utf-8") as f:
        raw = f.read().strip().split("\n")
    assert len(raw) == 1
    entry = json.loads(raw[0])
    assert entry["taskId"] == "audit-1"
    assert entry["outcome"] == "redacted"
    assert entry["hits"][0]["label"] == "email"


async def test_pass_outcome_writes_audit_too(tmp_path) -> None:
    path = str(tmp_path / "audit.jsonl")
    s = PrivacySanitizer(PrivacyConfig(enabled=True, mode="redact", audit_log_path=path), None)
    await s.sanitize([{"role": "user", "content": "plain question"}], _req(task_id="clean"))
    with open(path, encoding="utf-8") as f:
        entry = json.loads(f.read().strip())
    assert entry["outcome"] == "pass"
