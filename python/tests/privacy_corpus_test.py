"""A pinned corpus that gives the privacy gate a *number*.

The fine-tune has `six_tool_call%`; the gate, which is the product's central
promise, had only examples. This file labels realistic messages with every
sensitive span and measures two rates:

- **leak rate** — marked spans that still reach the outbound text. Target 0.
- **over-redaction rate** — ordinary sentences the gate rewrites. Target 0.

Both are asserted, so a future pattern change that hides more context fails
here, and one that starts mangling prose fails here too. The exact numbers are
reported in `docs/STATUS.md` beside the tool-call table.

The corpus is deliberately made of *shapes* the gate can decide without a model:
paths, hosts, SCP remotes, usernames, `password=` lines and tool schemas. It is
not a benchmark of whether a generalised task is still answerable — that is the
worker's job and `worker_protocol_test.py` pins its wire format.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from outfall.contracts import PrivacyConfig
from outfall.privacy.sanitizer import PrivacySanitizer, SanitizeRequest

# The gate must catch every marked span. A single leak fails the suite: a
# "mostly private" promise is not the product.
MAX_LEAK_RATE = 0.0
MAX_OVER_REDACTION_RATE = 0.0

# Values the gate cannot discover from this machine. Injecting them through
# `privacy.denyList` is how a user marks a customer, project or person the shape
# rules cannot know.
DENY_LIST = ["Acme Internal", "Dana Whitfield", "zqxwv"]


@dataclass(frozen=True)
class Labelled:
    text: str
    spans: tuple[str, ...]


SENSITIVE: tuple[Labelled, ...] = (
    Labelled(
        "clone git@github.com:6yte96/alone.git and run the tests",
        ("6yte96", "alone.git"),
    ),
    Labelled(
        "the deploy uses password=Sup3rS3cret! in the panel",
        ("Sup3rS3cret!",),
    ),
    Labelled(
        "log in as zqxwv and pass hunter2 to the script",
        ("zqxwv", "hunter2"),
    ),
    Labelled(
        "Acme Internal wants the report on Dana Whitfield's machine",
        ("Acme Internal", "Dana Whitfield"),
    ),
    Labelled(
        "it read /home/alice/secret-repo/main.py and crashed",
        ("/home/alice/secret-repo/main.py",),
    ),
    Labelled(
        "the admin page is at https://internal.acme.corp/admin",
        ("internal.acme.corp",),
    ),
    Labelled(
        "the database is on 10.0.0.5 and the cache on db.internal.corp",
        ("10.0.0.5", "db.internal.corp"),
    ),
    Labelled(
        "mail alice@corp.com or call 555-123-4567",
        ("alice@corp.com", "555-123-4567"),
    ),
    Labelled(
        "the key is AKIAIOSFODNN7EXAMPLE and the token is "
        "ghp_ABCDEFGHIJKLMNOPQRSTUVWX0123456789abcd",
        ("AKIAIOSFODNN7EXAMPLE", "ghp_ABCDEFGHIJKLMNOPQRSTUVWX0123456789abcd"),
    ),
    # Provider families the generic `sk-` rule never matched. Each was verified
    # to cross verbatim; they are here so a pattern edit that loses one fails.
    Labelled(
        "stripe says sk_live_51H8xQ2eZvKYlo2C9mNqR7tLp0aB3cD4eF5gH6iJ7 is revoked",
        ("sk_live_51H8xQ2eZvKYlo2C9mNqR7tLp0aB3cD4eF5gH6iJ7",),
    ),
    Labelled(
        "post it with xoxb-123456789012-1234567890123-AbCdEfGhIjKlMnOpQrSt",
        ("xoxb-123456789012-1234567890123-AbCdEfGhIjKlMnOpQrSt",),
    ),
    Labelled(
        "the map key is AIzaA1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r",
        ("AIzaA1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r",),
    ),
    Labelled(
        "download with hf_AbCdEfGhIjKlMnOpQrStUvWxYz0123456789",
        ("hf_AbCdEfGhIjKlMnOpQrStUvWxYz0123456789",),
    ),
    Labelled(
        "publish with npm_AbCdEfGhIjKlMnOpQrStUvWxYz0123456789",
        ("npm_AbCdEfGhIjKlMnOpQrStUvWxYz0123456789",),
    ),
    # The env-var shape, which the old leading `\b` could not match after `_`.
    Labelled(
        "compose sets DB_PASSWORD=hunter2 for the service",
        ("hunter2",),
    ),
    # Roots and suffixes outside the first list.
    Labelled(
        "the config lives at /app/service/config.yml",
        ("/app/service/config.yml",),
    ),
    Labelled(
        "deploy to acme.internal.xyz tonight",
        ("acme.internal.xyz",),
    ),
)

# Ordinary prose the gate must leave byte-for-byte alone. Every sentence here
# has tripped a shape rule in some earlier version of `generalise.py`, or is a
# near-miss for the password rules.
ORDINARY: tuple[str, ...] = (
    "The capital of France is Paris.",
    "Pass the tests before you ship.",
    "Pass this back when the review is done.",
    "Pass it along to the next reviewer.",
    "A local-first rate limiter applies backpressure.",
    "The distributed system retries with exponential backoff.",
    "Review the diff and merge it.",
    "Use the public API to fetch the schema.",
    "This function returns a list of strings.",
    "The build is green and the worker is idle.",
    "Explain the trade-off between latency and cost.",
    "Write a unit test for the parser.",
    "The service handles 500 requests per second.",
    "Ship the release on Friday.",
    "Compare Redis and Postgres.",
    "The function is pure and has no I/O.",
    "An after-the-fact review found the bug.",
    # Near-misses for the commit-ish rule: a word spelled only in [a-f] and
    # plain numbers used to be rewritten as [commit], corrupting the task.
    "The wall was defaced over the weekend.",
    "We now have 1234567 active users.",
    "Release 20241029 shipped on Friday.",
    # Near-misses for the provider-key and env-var rules: a package name, a
    # short `hf_`/`npm_` identifier and a word that merely starts like a token.
    "Use hf_transfer for faster downloads.",
    "The npm registry was slow this morning.",
    "Call xoxo and hang up.",
    "Store the secret in a manager, not the repo.",
    "Set the timeout to 30 seconds.",
)


def _req() -> SanitizeRequest:
    return SanitizeRequest(task_id="corpus", target_provider="p", target_model="m")


def _sanitizer() -> PrivacySanitizer:
    return PrivacySanitizer(
        PrivacyConfig(enabled=True, mode="redact", deny_list=DENY_LIST), None
    )


async def _outbound(text: str) -> str:
    res = await _sanitizer().sanitize([{"role": "user", "content": text}], _req())
    assert res.outcome in ("pass", "generalised", "redacted"), text
    assert res.messages, text
    content = res.messages[0]["content"]
    assert isinstance(content, str)
    return content


async def test_privacy_corpus_leak_rate_is_zero() -> None:
    total = 0
    leaked: list[str] = []
    for case in SENSITIVE:
        out = await _outbound(case.text)
        for span in case.spans:
            total += 1
            if span.lower() in out.lower():
                leaked.append(f"{span!r} survived in {out!r}")
    rate = len(leaked) / total if total else 0.0
    assert rate <= MAX_LEAK_RATE, (
        f"leak rate {rate:.1%} ({len(leaked)}/{total}) exceeds "
        f"{MAX_LEAK_RATE:.1%}; leaked: {leaked}"
    )


async def test_privacy_corpus_over_redaction_rate_is_zero() -> None:
    changed: list[tuple[str, str]] = []
    for text in ORDINARY:
        out = await _outbound(text)
        if out != text:
            changed.append((text, out))
    rate = len(changed) / len(ORDINARY) if ORDINARY else 0.0
    assert rate <= MAX_OVER_REDACTION_RATE, (
        f"over-redaction rate {rate:.1%} ({len(changed)}/{len(ORDINARY)}) "
        f"exceeds {MAX_OVER_REDACTION_RATE:.1%}; rewrites: {changed}"
    )


async def test_harness_tool_schema_is_part_of_the_measured_surface() -> None:
    """Tool schemas are prompt text; the corpus covers them as well.

    Names and schema keys are the harness/model contract and must survive. A
    path, a deny-listed customer name or a credential in a description is
    conversation, and it must not cross the boundary.
    """
    tools = [
        {
            "type": "function",
            "function": {
                "name": "deploy_service",
                "description": "Deploy Acme Internal from /home/alice/secret-repo",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "service": {
                            "type": "string",
                            "description": "Service in Acme Internal",
                            "enum": ["acme-internal-api", "public-api"],
                        },
                        "token": {
                            "type": "string",
                            "default": "sk-proj-A1b2C3d4E5f6G7h8I9j0",
                        },
                    },
                    "required": ["service"],
                },
            },
        }
    ]
    res = await _sanitizer().sanitize(
        [{"role": "user", "content": "deploy it"}], _req(), tools=tools
    )
    assert res.tools is not None
    fn = res.tools[0]["function"]
    assert fn["name"] == "deploy_service"
    assert set(fn["parameters"]["properties"]) == {"service", "token"}
    dumped = json.dumps(res.tools)
    for span in (
        "Acme Internal",
        "/home/alice",
        "acme-internal-api",
        "sk-proj-A1b2C3d4E5f6G7h8I9j0",
    ):
        assert span not in dumped, f"{span!r} leaked through a tool schema: {dumped}"
