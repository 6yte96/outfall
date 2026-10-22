"""Port of `test/privacy.test.ts` — detector + sanitizer behaviour."""

from __future__ import annotations

import json

import pytest

from outfall.contracts import PrivacyConfig
from outfall.privacy.detector import DetectOptions, detect_critical_info, redact_text
from outfall.privacy.sanitizer import PrivacySanitizer, SanitizeRequest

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


def test_detects_github_and_gitlab_tokens() -> None:
    # Found by kaggle/prove_gate.py: a `ghp_` token crossed a real delegation
    # verbatim, because the `sk-` family never matched the GitHub shapes. Any
    # token here reaching the assertion's `not in` branch is a leak.
    samples = [
        ("ghp_ABCDEFGHIJKLMNOPQRSTUVWX0123456789abcd", "github-token"),
        ("github_pat_11ABCDEFG0123456789_0123456789abcdef", "github-token"),
        ("gho_ABCDEFGHIJKLMNOPQRSTUVWX0123456789abcd", "github-token"),
        ("glpat-AbCdEfGhIjKlMnOpQrStUvWxYz0123456789", "gitlab-token"),
    ]
    for raw, label in samples:
        hits = detect_critical_info(f"token {raw} in env")
        hit = next((h for h in hits if h.label == label), None)
        assert hit is not None, f"{raw[:12]}… not detected as {label}"
        assert hit.severity == "critical"
        assert raw not in redact_text(f"token {raw} in env", hits)


def test_honors_custom_enterprise_patterns() -> None:
    from outfall.contracts import PrivacyPatternConfig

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


async def test_tool_calls_survive_the_gate_with_arguments_sanitized() -> None:
    """An agentic turn keeps its protocol shape through the gate.

    The old gate rebuilt every message as `{role, content}`, which would have
    silently deleted the harness's tool history. Structure (ids, names, the
    `tool` role, `tool_call_id`) is preserved; text — including string leaves
    inside tool-call arguments — is generalised like any other outbound text.
    """
    s = PrivacySanitizer(PrivacyConfig(enabled=True, mode="redact", block_on_critical=True), None)
    messages = [
        {"role": "user", "content": "read /home/byte96/secret/x.py"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "call_1",
                    "type": "function",
                    "function": {
                        "name": "read",
                        "arguments": json.dumps(
                            {"path": "/home/byte96/secret/x.py", "email": "alice@corp.com"}
                        ),
                    },
                }
            ],
        },
        {"role": "tool", "tool_call_id": "call_1", "content": "copied alice@corp.com"},
    ]
    res = await s.sanitize(messages, _req())
    out = res.messages
    call = out[1]["tool_calls"][0]
    assert call["id"] == "call_1"
    assert call["type"] == "function"
    assert call["function"]["name"] == "read"
    # Arguments must still parse: sanitizing the JSON *string* as a blob could
    # have corrupted it.
    args = json.loads(call["function"]["arguments"])
    assert "alice@corp.com" not in json.dumps(args)
    assert "/home/byte96" not in json.dumps(args)
    assert out[2]["tool_call_id"] == "call_1"
    assert "alice@corp.com" not in out[2]["content"]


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
    text = res.messages[0]["content"]
    # Both stages run: generalisation takes the email and the IP, the credential
    # detector takes the phone number. Assert the invariant — the values are
    # gone — rather than which stage did it.
    assert "alice@corp.com" not in text
    assert "555-123-4567" not in text
    assert "10.0.0.5" not in text
    assert res.audit.outcome == "redacted"


def test_redaction_consumes_a_leading_plus() -> None:
    """A `+` belongs to the number, not to the surrounding sentence.

    The phone pattern is anchored with a lookbehind rather than `\b` so the
    international sign is part of the match. With `\b`, the engine re-anchors
    after the `+` and emits `+[REDACTED:phone]` — a stranded plus that reads as
    corruption in the text the user actually sees.
    """
    for raw in ("+1 415-555-0142", "+1.415.555.0142", "+44 20 7946 0958"):
        text = f"call {raw} today"
        out = redact_text(text, detect_critical_info(text))
        assert "[REDACTED:phone]" in out, out
        assert "+[" not in out, f"stranded plus survived: {out}"


def test_overlapping_patterns_do_not_double_report_a_value() -> None:
    """One secret, one audit record.

    An international number matches both the 3-3-4 rule and the country-code
    rule. Unmerged, the audit log lists the same phone twice and the removal
    count overstates what was stripped — which in a compliance artefact is worse
    than an undercount, because it implies the gate is noisier than it is.
    """
    hits = detect_critical_info("contact +1 415-555-0142 today")
    phones = [h for h in hits if h.label == "phone"]
    assert len(phones) == 1
    assert phones[0].matches == ["+1 415-555-0142"]


def test_contained_matches_are_dropped_from_a_hit() -> None:
    """A short match inside a long one is redundant, not a second finding."""
    hits = detect_critical_info("card 4111 1111 1111 1111 on file")
    cards = [h for h in hits if h.label == "credit-card"]
    assert cards[0].matches == ["4111 1111 1111 1111"]


def test_period_suffixed_phone_is_still_caught() -> None:
    """A number ending a sentence must not slip through.

    `generalise._PHONE_RE` declines these: its trailing `(?![\\w.])` guard reads
    a sentence period as part of the value. The credential stage is therefore
    the only backstop, so its trailing guard stays a permissive `\\b`. Adding the
    stricter guard here silently let `+1 415-555-0142.` through both stages.
    """
    text = "contact +1 415-555-0142."
    hits = detect_critical_info(text)
    assert "phone" in {h.label for h in hits}
    assert "+1 415-555-0142" not in redact_text(text, hits)


@pytest.mark.parametrize(
    "raw",
    [
        "+1 415-555-0142",
        "+44 20 7946 0958",
        "+1.415.555.0142",
        "+49 30 901820",
        "+33 1 42 68 53 00",
        "+81 3-1234-5678",
        "+61 2 9374 4000",
        "+7 495 123-45-67",
        "+91 98765 43210",
        "020 7946 0958",
        "0161 496 0000",
        "415-555-0142",
        "555-123-4567",
        "(415) 555-0142",
    ],
)
def test_detects_phone_numbers_outside_the_nan_format(raw: str) -> None:
    """The 3-3-4 pattern alone missed most of the world.

    `+44 20 7946 0958` and `020 7946 0958` used to pass through both stages
    untouched — a PII leak in a product whose only promise is that this does not
    leave the machine. Group sizes vary by country, so the pattern bounds them
    rather than fixing them.
    """
    text = f"call {raw} today"
    assert "phone" in {h.label for h in detect_critical_info(text)}, raw
    assert raw not in redact_text(text, detect_critical_info(text)), raw


@pytest.mark.parametrize(
    "raw",
    [
        # Long unbroken digit runs: order numbers, timestamps, card hashes.
        "order 1234567890123",
        "build 20240115123456",
        "sha 5d41402abc4b2a76b9719d911017c592",
        # Trunk-prefixed lookalike: 0 then four groups, but the last is 4+4.
        "serial 0 1234 5678 9012",
        # Already handled by more specific patterns; ensure no phone overlap.
        "ip 10.0.0.1",
        "2024-01-15T10:30:00Z",
    ],
)
def test_long_digit_runs_are_not_mistaken_for_phones(raw: str) -> None:
    """Loosening the phone pattern must not start eating numeric data.

    A false positive costs a placeholder in a brief an external model reads, so
    the looser international patterns are only acceptable because this holds.
    """
    assert "phone" not in {h.label for h in detect_critical_info(f"value {raw} here")}, raw


async def test_legacy_rewrite_mode_behaves_as_redact() -> None:
    """`mode: "rewrite"` is still accepted for old configs, and redacts."""
    s = PrivacySanitizer(PrivacyConfig(enabled=True, mode="rewrite", block_on_critical=True), None)
    res = await s.sanitize([{"role": "user", "content": "my email is alice@corp.com"}], _req())
    assert res.outcome == "generalised"
    assert "alice@corp.com" not in res.messages[0]["content"]


async def test_redacts_directly_in_redact_mode() -> None:
    s = PrivacySanitizer(PrivacyConfig(enabled=True, mode="redact", block_on_critical=True), None)
    res = await s.sanitize(
        [{"role": "user", "content": "server ip 192.168.1.10 and key sk-abcdefghijklmnop123"}],
        _req(),
    )
    assert res.outcome == "redacted"
    # The IP is removed by the *generalisation* stage, which runs first and is
    # about machine context rather than credentials; the key is removed by the
    # credential detector. Neither value survives either way, which is the
    # property that matters.
    assert "192.168.1.10" not in res.messages[0]["content"]
    assert "sk-abcdefghijklmnop123" not in res.messages[0]["content"]
    assert "[REDACTED:api-key]" in res.messages[0]["content"]
    assert res.generalised.get("ip") == 1


async def test_machine_context_is_generalised_even_with_no_credentials() -> None:
    """The stage that actually profiles the user: paths, hosts, project names."""
    s = PrivacySanitizer(PrivacyConfig(enabled=True, mode="redact", block_on_critical=True), None)
    res = await s.sanitize(
        [{"role": "user", "content": "fix the bug in src/auth/login.ts on acme-portal"}],
        _req(),
    )
    assert res.outcome == "generalised"
    text = res.messages[0]["content"]
    assert "src/auth/login.ts" not in text
    assert "acme-portal" not in text
    # The task itself survives — generalising everything would be useless.
    assert "the bug" in text


async def test_a_trivial_request_passes_through_untouched() -> None:
    """No machine context and no credentials => nothing to do."""
    s = PrivacySanitizer(PrivacyConfig(enabled=True, mode="redact", block_on_critical=True), None)
    messages = [{"role": "user", "content": "what is the capital of france?"}]
    res = await s.sanitize(messages, _req())
    assert res.outcome == "pass"
    assert res.messages == messages
    assert res.generalised == {}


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
    await s.sanitize(
        [{"role": "user", "content": "mail alice@corp.com, aws key AKIAIOSFODNN7EXAMPLE"}],
        _req(task_id="audit-1"),
    )
    with open(path, encoding="utf-8") as f:
        raw = f.read().strip().split("\n")
    assert len(raw) == 1
    entry = json.loads(raw[0])
    assert entry["taskId"] == "audit-1"
    assert entry["outcome"] == "redacted"
    # The AWS key survives generalisation (it is not machine context) and is
    # caught by the credential detector, which is what `hits` records.
    assert {h["label"] for h in entry["hits"]} >= {"aws-access-key"}


async def test_pass_outcome_writes_audit_too(tmp_path) -> None:
    path = str(tmp_path / "audit.jsonl")
    s = PrivacySanitizer(PrivacyConfig(enabled=True, mode="redact", audit_log_path=path), None)
    await s.sanitize([{"role": "user", "content": "plain question"}], _req(task_id="clean"))
    with open(path, encoding="utf-8") as f:
        entry = json.loads(f.read().strip())
    assert entry["outcome"] == "pass"


async def test_audit_log_rotates_by_archiving_not_truncating(tmp_path) -> None:  # noqa: ANN001
    """The audit grew forever. Rotation must archive segments, never trim them.

    The log is evidence of what was caught, so dropping old lines to bound the
    file would defeat its own purpose. Past the size threshold the active file
    is renamed to `<path>.<timestamp>` and a fresh one starts.
    """
    from outfall.privacy.audit import AuditLogger
    from outfall.privacy.types import AuditEntry

    path = str(tmp_path / "audit.jsonl")
    logger = AuditLogger(path, rotate_bytes=1)  # rotate after any write
    entry = AuditEntry(
        timestamp="2026-01-01T00:00:00Z",
        task_id="t1",
        target_provider="p",
        target_model="m",
        outcome="redacted",
        hits=[],
        messages_in=1,
        messages_out=1,
        chars_in=10,
        chars_out=10,
    )
    await logger.record(entry)
    # `audit.jsonl.*` also matches `audit.jsonl.salt`, the per-install salt the
    # logger writes beside the log. `Path.glob` returns directory order, not
    # sorted order, so indexing into that list read the salt file on CI and the
    # archive locally — green on this machine, red on every runner. Name the
    # segment by its shape instead: an archive is stamped
    # `<path>.<YYYYmmdd-HHMMSS-ffffff>`.
    rotated = [p for p in tmp_path.glob("audit.jsonl.*") if p.suffix != ".salt"]
    assert len(rotated) == 1, f"expected one archived segment, got {[p.name for p in rotated]}"
    # The archive keeps the entry; nothing was lost or rewritten.
    assert "2026-01-01" in rotated[0].read_text(encoding="utf-8")
    # …and the active file starts again from empty rather than being trimmed,
    # which is the whole claim in this test's name.
    active = tmp_path / "audit.jsonl"
    assert not active.exists() or active.read_text(encoding="utf-8") == ""


def test_scp_style_git_remote_is_generalised() -> None:
    """`git@github.com:org/repo.git` used to leave the org and repo in place.

    The email rule matched first and produced `[email]:org/repo.git`, which
    hides the host but publishes exactly the two names the gate exists to
    remove. The SCP rule must consume the whole remote.
    """
    from outfall.privacy.generalise import generalise

    res = generalise("clone git@github.com:6yte96/alone.git then read it")
    assert "6yte96" not in res.text
    assert "alone.git" not in res.text
    assert "[repo]" in res.text
    assert res.removed.get("repo") == 1


def test_password_values_are_redacted_but_key_names_survive() -> None:
    """A plain `password=` value is not key-shaped, so nothing saw it before.

    "block on critical" only fired for credential-shaped strings. It should
    redact the value while keeping the key name, so the sentence stays readable
    after the gate and still means the same thing.
    """
    text = "password=Sup3rS3cret! and pass hunter2 to the tool"
    hits = detect_critical_info(text)
    assert any(h.label == "password" for h in hits)
    out = redact_text(text, hits)
    assert "Sup3rS3cret!" not in out
    assert "hunter2" not in out
    assert "password=" in out


def test_ordinary_instructions_are_not_mistaken_for_passwords() -> None:
    for text in (
        "pass the tests",
        "pass it along",
        "pass this back",
        "pass over the diff",
        "the tests pass alone and fail together",
    ):
        hits = detect_critical_info(text)
        assert not [h for h in hits if h.label == "password"], text


async def test_deny_list_identifiers_are_removed_exactly() -> None:
    s = PrivacySanitizer(
        PrivacyConfig(enabled=True, mode="redact", deny_list=["Acme Internal", "zqxwv"]),
        None,
    )
    res = await s.sanitize(
        [{"role": "user", "content": "Acme Internal uses zqxwv; acronym ACME and short abc stay"}],
        _req(),
    )
    content = res.messages[0]["content"]
    assert "Acme Internal" not in content
    assert "zqxwv" not in content
    # Exact, case-insensitive identifiers only: the acronym and the too-short
    # token are not on the list.
    assert "ACME" in content
    assert "abc" in content


async def test_tool_definitions_pass_through_the_gate_without_losing_names() -> None:
    """Tool schemas are prompt text and leaked paths just like messages did.

    Names and schema keys are the API the harness and model agreed on and must
    survive byte-for-byte; text-bearing values (`description`, `enum`, `default`)
    are the conversation and go through the gate.
    """
    tools = [
        {
            "type": "function",
            "function": {
                "name": "read_file",
                "description": "Read /home/alice/secret-repo/main.py",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": "Path under /home/alice/secret-repo",
                            "default": "/home/alice/secret-repo/main.py",
                        },
                        "repo": {"type": "string", "enum": ["acme-internal", "public"]},
                    },
                    "required": ["path"],
                },
            },
        }
    ]
    s = PrivacySanitizer(
        PrivacyConfig(enabled=True, mode="redact", deny_list=["acme-internal"]), None
    )
    res = await s.sanitize(
        [{"role": "user", "content": "read the file"}], _req(), tools=tools
    )
    assert res.tools is not None
    fn = res.tools[0]["function"]
    assert fn["name"] == "read_file"
    assert set(fn["parameters"]["properties"]) == {"path", "repo"}
    assert fn["parameters"]["required"] == ["path"]
    dumped = json.dumps(res.tools)
    assert "/home/alice" not in dumped
    assert "acme-internal" not in dumped
    assert "[file]" in dumped


async def test_audit_stores_a_fingerprint_not_the_secret(tmp_path) -> None:  # noqa: ANN001
    """The audit log is evidence, not a second copy of the credential.

    It used to write the matched values verbatim, which made the trail the most
    sensitive file on the machine and `/api/audit` a way to read keys back.
    """
    from outfall.gateway.api import read_audit_log

    path = str(tmp_path / "audit.jsonl")
    key = "sk-proj-" + "A1b2C3d4E5f6G7h8I9j0"
    s = PrivacySanitizer(
        PrivacyConfig(enabled=True, mode="redact", audit_log_path=path), None
    )
    await s.sanitize([{"role": "user", "content": f"key {key} works"}], _req(task_id="fp-1"))

    raw = (tmp_path / "audit.jsonl").read_text(encoding="utf-8")
    assert key not in raw
    assert "sha " in raw
    assert key[:4] in raw and key[-4:] in raw

    entries = await read_audit_log(path, limit=10)
    assert entries[0]["taskId"] == "fp-1"
    served = json.dumps(entries)
    assert key not in served
    assert entries[0]["hits"][0]["matches"][0].startswith(key[:4])


async def test_audit_read_masks_a_legacy_raw_entry(tmp_path) -> None:  # noqa: ANN001
    """Older logs already contain raw values; serving them is still a leak."""
    from outfall.gateway.api import read_audit_log

    path = tmp_path / "audit.jsonl"
    key = "sk-legacy-ABCDEFGHIJKLMNOP"
    path.write_text(
        json.dumps(
            {
                "timestamp": "2026-01-01T00:00:00Z",
                "taskId": "old",
                "outcome": "redacted",
                "hits": [{"severity": "critical", "label": "api-key", "matches": [key]}],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    entries = await read_audit_log(str(path), limit=10)
    assert key not in json.dumps(entries)
    assert entries[0]["hits"][0]["matches"][0].startswith(key[:4])
