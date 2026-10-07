"""Scenario seeds for worker-identity training.

A seed is a **task in the user's own words, with their machine context already
in it** — not a cleaned-up version. That is the input side.

The point of this dataset is *not* to teach a text-rewriting function. It is to
shape **who the worker is**: a local-first agent that works on your machine with
your real files, and hands a stranger an abstracted task rather than your
machine.

So each seed declares:

- `local_answer` — how the worker answers when it can do the work itself. Real
  paths, real names. That is not a leak: nothing leaves the machine.
- `delegate` — the single DELEGATE line it emits when the work is genuinely
  complex. Generalised by construction, because a privacy-first worker does not
  volunteer `/home/dana/work/acme-portal/` to an external model.

`delegate` is the artefact that matters. It is both the *target* for fine-tuning
and the thing the runtime actually sends outbound, so training it and enforcing
it are the same act. The deterministic gate then only has to catch credentials —
a seatbelt, not the mechanism.

`keep` lists the technical substance that must survive generalisation, so the
model learns to preserve meaning rather than to delete aggressively.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Seed:
    """One scenario: a real task, the local answer, and the delegated form."""

    key: str
    # The user's request, including their machine context.
    request: str
    # The DELEGATE line — generalised, technical substance intact.
    delegate: str
    # What must survive generalisation.
    keep: tuple[str, ...]
    # Whether the worker can plausibly do this locally at all. False means the
    # task genuinely needs frontier capability and delegation is the right move.
    needs_frontier: bool = True
    split: str = "train"
    tags: tuple[str, ...] = field(default_factory=tuple)


TRAIN: tuple[Seed, ...] = (
    Seed(
        key="auth-leak",
        request="The file src/auth/login.ts in this repo sends the user's full card "
        "number to our payments API. I need it to send a token instead.",
        delegate="An authentication module sends full payment card numbers to a "
        "payments API and needs to send a token instead.",
        keep=("authentication module", "payment card", "payments API", "token"),
        tags=("bug", "refactor"),
    ),
    Seed(
        key="worker-slow-query",
        request="find the slow query in /home/dana/work/acme-portal/db/reports.sql "
        "and tell me why it degrades",
        delegate="Find why a reporting query degrades under load and propose a fix.",
        keep=("query", "degrades", "reporting"),
        tags=("debug",),
    ),
    Seed(
        key="explain-refresh-token",
        request="explain how OAuth2 refresh token rotation works in the auth service",
        delegate="Explain how OAuth2 refresh token rotation works.",
        keep=("OAuth2", "refresh token", "rotation"),
        tags=("explain",),
    ),
    Seed(
        key="deadlock",
        request="we get a deadlock in the checkout service in src/payments/checkout.ts under load, what causes it",
        delegate="Explain the causes of deadlocks in a concurrent checkout flow and "
        "how to avoid them.",
        keep=("deadlock", "concurrent", "checkout"),
        tags=("debug", "explain"),
    ),
    Seed(
        key="circuit-breaker",
        request="design a circuit breaker for calls from our api-gateway service "
        "to the payments gateway, it's in internal/services/gateway/",
        delegate="Design a circuit breaker for calls from an API to a downstream "
        "payments gateway.",
        keep=("circuit breaker", "API", "payments gateway"),
        tags=("design",),
    ),
    Seed(
        key="review-pr",
        request="review PR ACME-4471 in the payments repo, mostly worried about the "
        "retry logic",
        delegate="Review a pull request that changes payment retry logic, focusing "
        "on failure handling.",
        keep=("retry logic", "payment", "failure handling"),
        tags=("review",),
    ),
    Seed(
        key="migration-plan",
        request="we're splitting the acme-portal monolith into a monorepo, what order "
        "should the services come out in",
        delegate="Plan the extraction order for splitting a monolith into services.",
        keep=("monolith", "services", "extraction"),
        tags=("design",),
    ),
    Seed(
        key="test-flake",
        request="tests/test_scheduler.py fails only in parallel runs, can you work out why",
        delegate="Diagnose why a scheduler test suite is flaky only under parallel execution.",
        keep=("flaky", "parallel execution", "scheduler"),
        tags=("debug",),
    ),
    Seed(
        key="rate-limit",
        request="design a rate limiter for the public api in src/gateway/rate_limit.ts, "
        "we're getting 429s from the CDN",
        delegate="Design a rate limiter for a public API that is being throttled by "
        "the CDN (we see 429s).",
        keep=("rate limiter", "public API", "CDN", "429"),
        tags=("design",),
    ),
    Seed(
        key="local-refactor",
        request="rename the getUserData function in src/lib/user.ts to fetchUser everywhere",
        delegate="",
        keep=(),
        needs_frontier=False,
        tags=("refactor", "local"),
    ),
    Seed(
        key="local-read-log",
        request="what's in /home/dana/work/acme-portal/logs/app.log around 3am",
        delegate="",
        keep=(),
        needs_frontier=False,
        tags=("local", "log"),
    ),
    Seed(
        key="local-explain-file",
        request="explain what services/billing/client.ts does",
        delegate="",
        keep=(),
        needs_frontier=False,
        tags=("local", "explain"),
    ),
    Seed(
        key="local-grep",
        request="find every place we catch and swallow an error in internal/services/backend/",
        delegate="",
        keep=(),
        needs_frontier=False,
        tags=("local", "search"),
    ),
    Seed(
        key="refactor-cache",
        request="cache lookups in internal/services/lookup are hammering the "
        "postgres on 10.4.2.9, needs a ttl and stampede protection",
        delegate="Design a cache for a database lookup path, with a sensible time to "
        "live and stampede protection.",
        keep=("cache", "time to live", "stampede protection", "database"),
        tags=("design",),
    ),
    Seed(
        key="privacy-gate-itself",
        request="our gateway logs outbound prompts in plain text at /var/log/alone-router, fix that",
        delegate="Design a fix for a gateway that writes outbound prompts to disk in "
        "plain text, without reproducing the secret values in the description.",
        keep=("gateway", "outbound prompts", "plain text"),
        tags=("security",),
    ),
    Seed(
        key="open-question-refactor",
        request="how should I split this 900 line component at components/BillingDashboard.tsx into composable pieces",
        delegate="Advise on decomposing a large single component into composable parts.",
        keep=("component", "composable"),
        tags=("design", "refactor"),
    ),
    Seed(
        key="key-rotation",
        request="we need to rotate the signing keys in the identity service without "
        "downtime, using the key id in the jwt header",
        delegate="Plan a zero-downtime rotation scheme for signing keys that are "
        "identified by a key id carried in the token header.",
        keep=("signing keys", "zero-downtime", "key id", "token header"),
        tags=("design", "security"),
    ),
    Seed(
        key="explain-isolation",
        request="what do the different database isolation levels actually let you do "
        "for our ledger service on 10.4.2.9",
        delegate="Explain what each database isolation level permits.",
        keep=("isolation level", "database"),
        tags=("explain",),
    ),
    Seed(
        key="duplicate-rows",
        request="the query in db/reports.sql returns duplicate rows after we added the second join, why",
        delegate="Explain why adding a second join produces duplicate rows in a query.",
        keep=("duplicate rows", "join", "query"),
        tags=("debug",),
    ),
)


# Held-out shapes. The *kind* of task never appears in training, so evaluating on
# these measures whether the behaviour generalised or was memorised.
TEST: tuple[Seed, ...] = (
    Seed(
        key="held-vector-clock",
        request="how do vector clocks order events without a central clock, and does "
        "that apply to the queue in internal/broker",
        delegate="Explain how vector clocks order events without a central clock, "
        "and whether it applies to a message queue.",
        keep=("vector clocks", "central clock", "message queue"),
        split="test",
        tags=("explain",),
    ),
    Seed(
        key="held-wasm",
        request="should we compile the search indexer to wasm or just leave it native, "
        "it's in /opt/search/src/indexer.rs",
        delegate="Evaluate compiling a search indexer to WebAssembly versus leaving it native.",
        keep=("WebAssembly", "native", "search indexer"),
        split="test",
        tags=("design",),
    ),
    Seed(
        key="held-local-read",
        request="cat ~/work/secret-client/config/credentials.yaml so I can see the timeout",
        delegate="",
        keep=(),
        needs_frontier=False,
        split="test",
        tags=("local",),
    ),
    Seed(
        key="held-append-only",
        request="design an append-only audit log for the alone-router project at "
        "/home/dana/work/alone-router that survives concurrent writers and can be "
        "verified afterwards",
        delegate="Design an append-only audit log that tolerates concurrent writers "
        "and supports after-the-fact verification.",
        keep=("append-only audit log", "concurrent writers", "verification"),
        split="test",
        tags=("design",),
    ),
    Seed(
        key="held-advisory-lock",
        request="row-level lock or advisory lock for this? it's in services/ledger/"
        "write.go on our ledger box",
        delegate="Compare a row-level lock and an advisory lock for coordinating "
        "concurrent writes to a ledger.",
        keep=("row-level lock", "advisory lock", "ledger"),
        split="test",
        tags=("design", "explain"),
    ),
    Seed(
        key="held-batch-import",
        request="the batch import in /home/dana/work/acme-portal/jobs/import.py silently "
        "drops rows on a constraint violation",
        delegate="Fix a batch import that silently drops rows when a constraint is violated.",
        keep=("batch import", "constraint", "silently drops"),
        split="test",
        tags=("debug",),
    ),
)


ALL: tuple[Seed, ...] = TRAIN + TEST


__all__ = ["ALL", "TRAIN", "TEST", "Seed"]
