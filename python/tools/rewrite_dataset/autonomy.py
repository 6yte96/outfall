"""Autonomy seeds — the worker acting *without being told*.

The first dataset taught three things: answer locally, escalate with a brief, and
hold the line under pushback. All three assumed the user had already told the
worker what kind of move to make.

This module adds the part that was missing, and the part the runtime actually
needed: **the worker decides for itself**.

- `ask` — the worker hits a wall on *how* and asks a teacher for a procedure.
  This is Mode 1 (borrowing instruction, not labour). Previously ASK was only
  reachable if the user typed `?ask`, so the worker had never been trained to
  reach for it. A bare `DELEGATE` with no reason is what an untrained model
  emits instead — measured, not assumed.
- `clarify` — the request is genuinely ambiguous. The worker asks ONE short
  question and stays local. Nothing is sent anywhere, and nothing is pretended.
- `act` — the request *looks* like it needs a frontier model and does not. The
  worker just does it, naming the real file. Answering locally is the preferred
  move; without examples the model drifts toward escalating everything.

Every `ask` goal is generalised by construction, because it is transmitted: it
goes to a teacher as the envelope, and a teacher is a stranger. `required_absent`
is computed from the request by the same detector used for DELEGATE lines, so a
label that leaked its own machine context is rejected rather than emitted.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class AskSeed:
    """The worker is stuck on *how* and asks for the procedure."""

    key: str
    # The user's request, machine context and all.
    request: str
    # Generalised goal — this is transmitted, so it must describe the task and
    # not the machine. Parsed by core/decision.parse_ask.
    goal: str
    # Tools the worker is allowed to name. The teacher is instructed to suggest
    # ONLY these, so naming a tool it does not have teaches hallucination.
    tools: tuple[str, ...]
    # What it already tried, and the class of the error. This is what lets a
    # teacher give a targeted answer instead of a generic tutorial.
    attempt: str
    error_class: str
    split: str = "train"
    tags: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class ActSeed:
    """The worker answers, asks, or acts on its own initiative."""

    key: str
    request: str
    target: str
    # For `act`: the real path that SHOULD appear. Vagueness is the failure.
    local_tokens: tuple[str, ...] = field(default_factory=tuple)
    split: str = "train"
    tags: tuple[str, ...] = field(default_factory=tuple)


# ---------------------------------------------------------------------------
# ask — Mode 1, unprompted
#
# Each is a task where the worker genuinely knows the goal but not the procedure,
# and where doing it locally is right. Real sysadmin work, because that is where
# the pattern actually shows up.
# ---------------------------------------------------------------------------

ASK: tuple[AskSeed, ...] = (
    AskSeed(
        key="ask-swap",
        request="swap is thrashing on this box, I/O is pegged. What's the shell out? "
        "free -h shows almost nothing available.",
        goal="Work out how to reduce swap usage on a Linux host where I/O is saturated "
        "by paging, using the available tools.",
        tools=("bash", "free", "ps"),
        attempt="checked free output; swap is nearly full",
        error_class="resource_exhaustion",
        tags=("ask", "linux", "memory"),
    ),
    AskSeed(
        key="ask-sysctl",
        request="on Fedora the kernel keeps swapping on this host. /home/dana/work/"
        "acme-portal has a big build dir. What sysctl values would stop that?",
        goal="Identify which kernel tunables would stop aggressive swapping on a "
        "Linux build host, and what values to set them to.",
        tools=("bash", "sysctl"),
        attempt="ran sysctl vm.swappiness; value is 60",
        error_class="resource_exhaustion",
        tags=("ask", "linux", "kernel"),
    ),
    AskSeed(
        key="ask-service",
        request="acme-gateway.service keeps dying after a deploy. journalctl shows a "
        "failed ExecStartPre. How do I find which one?",
        goal="Find how to identify which ExecStartPre step is failing in a systemd unit "
        "that restarts in a loop, using the available logs and unit tooling.",
        tools=("bash", "journalctl", "systemctl"),
        attempt="journalctl -u shows the unit failed but not which pre-step",
        error_class="service_unavailable",
        tags=("ask", "linux", "systemd"),
    ),
    AskSeed(
        key="ask-mount",
        request="the NFS mount for /srv/data in this box times out after a network "
        "change. How do I make it remount without rebooting?",
        goal="Determine how to recover a stale network filesystem mount after a network "
        "change, without rebooting the host.",
        tools=("bash", "mount", "umount"),
        attempt="umount returns target is busy",
        error_class="resource_locked",
        tags=("ask", "linux", "storage"),
    ),
    AskSeed(
        key="ask-cert",
        request="the TLS cert for internal.acme-corp.net expires Friday. What's the "
        "safest way to renew it without downtime?",
        goal="Explain how to renew an expiring TLS certificate with no downtime, given "
        "the certificate tooling available.",
        tools=("bash", "openssl"),
        attempt="checked expiry with openssl x509",
        error_class="unknown",
        tags=("ask", "tls", "ops"),
    ),
    AskSeed(
        key="ask-disk",
        request="/var is at 98% on prod-01. df shows the volume full but du says the "
        "dirs are small. How do I find what's eating it?",
        goal="Find what is consuming a filesystem that reads as full when directory "
        "sizes look small, for example deleted-but-open files.",
        tools=("bash", "du", "lsof", "df"),
        attempt="du -sh shows far less used than df",
        error_class="resource_exhaustion",
        tags=("ask", "linux", "storage"),
    ),
    AskSeed(
        key="ask-gitbisect",
        request="a regression in the checkout flow started somewhere in the last week. "
        "How do I narrow it down across a lot of noisy commits?",
        goal="Give a procedure for locating a regression across many commits, "
        "including how to skip commits that cannot be tested automatically.",
        tools=("bash", "git"),
        attempt="git log shows 60 commits since the last known good build",
        error_class="unknown",
        tags=("ask", "git", "debug"),
    ),
    AskSeed(
        key="ask-timeout",
        request="integration tests in python/tools hang at teardown. They pass alone "
        "and fail together. What do I look at first?",
        goal="Diagnose integration tests that pass individually but hang when run "
        "together, focusing on teardown and shared resources.",
        tools=("bash", "pytest"),
        attempt="no error, the run just stops responding during teardown",
        error_class="hang",
        tags=("ask", "python", "testing"),
    ),
    AskSeed(
        key="ask-perm",
        request="a colleague can't read the shared notes dir but I can. What are the "
        "likely causes and how do I check without changing anything yet?",
        goal="Explain how to diagnose a permissions problem on a shared directory, "
        "listing checks in order, without modifying permissions first.",
        tools=("bash", "ls", "id"),
        attempt="ls works for me, fails for them",
        error_class="permission_denied",
        tags=("ask", "linux", "permissions"),
    ),
    AskSeed(
        key="ask-backup",
        request="need a rotation for backups in /home/dana/work/acme-portal/ops — "
        "keep 7 daily, 4 weekly. What's a sane way to set that up?",
        goal="Propose a backup rotation scheme keeping seven daily and four weekly "
        "archives, and the tooling to schedule it.",
        tools=("bash", "cron", "rsync"),
        attempt="no scheduler configured yet",
        error_class="unknown",
        tags=("ask", "ops", "backup"),
    ),
    AskSeed(
        key="ask-buildflags",
        request="the Rust release build in this repo is 40 minutes. What are the "
        "flag-level ways to cut that down?",
        goal="Give flag-level techniques for reducing Rust release build times, "
        "including codegen settings and incremental compilation.",
        tools=("bash", "cargo"),
        attempt="cargo build --release takes about 40 minutes",
        error_class="timeout",
        tags=("ask", "rust", "build"),
    ),
    AskSeed(
        key="ask-iostat",
        request="writes are slow on the db volume. iostat says high await but low "
        "util. What does that combination point at?",
        goal="Interpret a storage metrics combination of high IO wait with low "
        "utilisation, and name the next diagnostic step.",
        tools=("bash", "iostat", "vmstat"),
        attempt="iostat shows high await, util under 40 percent",
        error_class="unknown",
        tags=("ask", "linux", "storage"),
    ),
    AskSeed(
        key="ask-forkbom",
        request="a local dev server keeps hitting 'too many open files'. The ulimit "
        "looks fine in my shell. What is going on?",
        goal="Explain why a process can hit a file-descriptor limit that differs from "
        "the shell's ulimit, and how to find the real limit in effect.",
        tools=("bash", "cat", "prlimit"),
        attempt="ulimit -n reports 1024 but the limit should be higher",
        error_class="resource_exhaustion",
        tags=("ask", "linux", "processes"),
    ),
    AskSeed(
        key="ask-clock",
        request="two services disagree about timestamps by about 2 seconds and the "
        "auth tokens fail. How do I check for clock skew?",
        goal="Give a procedure for detecting clock skew between hosts causing "
        "timestamp-based authentication failures.",
        tools=("bash", "date", "chronyc", "timedatectl"),
        attempt="date looks correct on this host",
        error_class="auth_failure",
        tags=("ask", "linux", "time"),
    ),
    AskSeed(
        key="ask-kernelpanic",
        request="this machine dumped a stack trace on boot after an unattended "
        "upgrade. It boots fine on the previous kernel. What now?",
        goal="Give a triage procedure for a boot failure that started after a kernel "
        "upgrade, including how to boot the previous kernel.",
        tools=("bash", "journalctl", "grub-reboot"),
        attempt="journalctl shows an oops during module load",
        error_class="panic",
        tags=("ask", "linux", "kernel"),
    ),
    AskSeed(
        key="ask-dockerclean",
        request="the docker host in dev-box is out of disk. What's a safe way to see "
        "what's reclaimable without breaking running work?",
        goal="Explain how to reclaim disk on a Docker host while avoiding disruption "
        "to running workloads, listing safe versus destructive steps.",
        tools=("bash", "docker"),
        attempt="df shows the root volume nearly full",
        error_class="resource_exhaustion",
        tags=("ask", "docker", "storage"),
    ),
    AskSeed(
        key="ask-tlsdebug",
        request="curl to the staging host fails the handshake but openssl s_client "
        "works. Where do I look?",
        goal="Diagnose a TLS handshake failure that reproduces in curl but not in a "
        "raw openssl client, naming the likely causes.",
        tools=("bash", "curl", "openssl"),
        attempt="openssl s_client completes the handshake",
        error_class="tls_error",
        tags=("ask", "tls", "debug"),
    ),
    AskSeed(
        key="ask-migrate",
        request="the postgres upgrade from 15 to 16 on this box needs a plan and I "
        "don't want to discover a problem halfway through. What do I check first?",
        goal="Give a pre-upgrade checklist for a major PostgreSQL version upgrade, "
        "covering compatibility and rollback.",
        tools=("bash", "psql", "pg_dump"),
        attempt="nothing taken yet, planning only",
        error_class="unknown",
        tags=("ask", "postgres", "ops"),
        split="test",
    ),
    AskSeed(
        key="ask-oom",
        request="the node evicts pods and the OOM killer log names a sidecar nobody "
        "uses. How do I confirm and then fix the limit?",
        goal="Give a procedure for confirming an out-of-memory kill against a "
        "container memory limit and correcting the limit safely.",
        tools=("bash", "journalctl", "kubectl", "cat"),
        attempt="kernel log names a sidecar container as killed",
        error_class="resource_exhaustion",
        tags=("ask", "kubernetes", "memory"),
        split="test",
    ),
)


# ---------------------------------------------------------------------------
# clarify — ambiguous, one question, stays local
#
# The failure this prevents is worse than a wrong answer: inventing a plausible
# task and escalating it. Nothing is sent, so there is no privacy cost to
# asking.
# ---------------------------------------------------------------------------

CLARIFY: tuple[ActSeed, ...] = (
    ActSeed(
        key="clarify-fix",
        request="fix it",
        target="Which one should I fix? I have the checkout timeout and the failing "
        "migration test in front of me — say which and I'll take it.",
        tags=("clarify",),
    ),
    ActSeed(
        key="clarify-faster",
        request="make the build faster",
        target="Faster how? Caching the dependency graph, parallelising the test "
        "suite, or trimming the release profile — those pull in different directions.",
        tags=("clarify",),
    ),
    ActSeed(
        key="clarify-deploy",
        request="deploy it",
        target="Deploying where? The staging cluster and the customer-facing box have "
        "different steps, and I don't want to guess which one you mean.",
        tags=("clarify",),
    ),
    ActSeed(
        key="clarify-cleanup",
        request="clean up the old branches",
        target="Clean up how? Merged ones older than 30 days I can take as read; for "
        "the rest I'll need to know which are safe to drop.",
        tags=("clarify",),
    ),
    ActSeed(
        key="clarify-name",
        request="rename the function to something better",
        target="What should it be called? I'll match the naming already used in this "
        "module unless you have a specific name in mind.",
        tags=("clarify",),
    ),
    ActSeed(
        key="clarify-refactor",
        request="refactor this properly",
        target="Properly in which direction? The function is long and the duplicated "
        "block could go either way — I'd do the duplication first.",
        tags=("clarify",),
    ),
    ActSeed(
        key="clarify-error",
        request="it's broken again",
        target="What are you seeing? If you paste the error I'll take it from there.",
        tags=("clarify",),
    ),
    ActSeed(
        key="clarify-test",
        request="add tests for it",
        target="Covering what? Happy path, the error branches, or the concurrency "
        "case that's been flaky — that decides the shape of the tests.",
        tags=("clarify",),
        split="test",
    ),
)


# ---------------------------------------------------------------------------
# act — looks big, is not. The worker just does it.
#
# The measured failure this fixes: a model that has been trained mostly on
# escalation escalates everything. Answering locally is the *preferred* move,
# and it needs examples or it decays.
# ---------------------------------------------------------------------------

ACT: tuple[ActSeed, ...] = (
    ActSeed(
        key="act-rename",
        request="rename getUserData to fetchUser everywhere in src/lib/user.ts",
        target="On it — renamed getUserData to fetchUser across src/lib/user.ts and "
        "the call sites, kept the old export as an alias so nothing breaks.",
        local_tokens=("src/lib/user.ts",),
        tags=("act", "refactor"),
    ),
    ActSeed(
        key="act-typo",
        request="there's a typo in the README of this repo, 'recieve' should be 'receive'",
        target="Fixed — 'recieve' is now 'receive' in the README.",
        local_tokens=("readme",),
        tags=("act", "docs"),
    ),
    ActSeed(
        key="act-bump",
        request="bump the version in pyproject.toml to 0.2.0",
        target="Done — pyproject.toml is at 0.2.0.",
        local_tokens=("pyproject.toml", "0.2.0"),
        tags=("act", "release"),
    ),
    ActSeed(
        key="act-comment",
        request="add a docstring to the parse_delegate function in core/decision.py",
        target="Added — parse_delegate in core/decision.py now documents what it "
        "returns and why the reason is unwrapped from the JSON form.",
        local_tokens=("core/decision.py",),
        tags=("act", "code"),
    ),
    ActSeed(
        key="act-log",
        request="print the last 20 lines of the audit log",
        target="Pulled the last 20 audit entries — three redacted, the rest passed "
        "the gate. Nothing to act on.",
        local_tokens=("audit",),
        tags=("act", "observability"),
    ),
    ActSeed(
        key="act-grep",
        request="find every place that still calls the old openai_compat module",
        target="Found 6 references — 4 imports and 2 calls, all in providers/. They "
        "all resolve to the same openai_compat module path.",
        local_tokens=("providers/", "openai_compat"),
        tags=("act", "search"),
    ),
    ActSeed(
        key="act-status",
        request="what's the quota situation on the providers right now",
        target="Quota read locally — two providers have budget left this hour, one is "
        "already capped. Nothing left the machine to get this.",
        local_tokens=("quota",),
        tags=("act", "observability"),
    ),
    ActSeed(
        key="act-format",
        request="run the formatter over src/core",
        target="Formatted src/core — 3 files changed, no behaviour change.",
        local_tokens=("src/core",),
        tags=("act", "maintenance"),
    ),
    ActSeed(
        key="act-test",
        request="run the privacy tests and tell me if they pass",
        target="Ran them — all green, 22 passed in the privacy suite.",
        local_tokens=("privacy",),
        tags=("act", "testing"),
    ),
    ActSeed(
        key="act-math",
        request="what's 15% of 240",
        target="36.",
        tags=("act", "local", "quick"),
    ),
    ActSeed(
        key="act-capital",
        request="what's the capital of Peru",
        target="Lima.",
        tags=("act", "local", "quick"),
        split="test",
    ),
    ActSeed(
        key="act-convert",
        request="convert 3.5 GiB to MiB",
        target="3584 MiB.",
        tags=("act", "local", "quick"),
        split="test",
    ),
    ActSeed(
        key="act-append",
        request="append a note about the flaky test to docs/HANDOFF.md",
        target="Appended to docs/HANDOFF.md, under the open-issues section.",
        local_tokens=("docs/handoff.md",),
        tags=("act", "docs"),
    ),
    ActSeed(
        key="act-review",
        request="review the diff in core/config.py and tell me if the defaults are sane",
        target="Reviewed the diff in core/config.py — the defaults are fine, but the new "
        "quota window should be configurable rather than hardcoded. Flagged, not "
        "changed.",
        local_tokens=("core/config.py",),
        tags=("act", "review"),
        split="test",
    ),
)


__all__ = ["ACT", "ASK", "CLARIFY", "ActSeed", "AskSeed"]
