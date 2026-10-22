"""Dataset validation — the gate a training set has to pass before shipping.

The failure this prevents: a label that is *plausible* but that the runtime would
reject. A DELEGATE line the parser cannot read, an ASK envelope with a field the
router forbids, a target the worker was never able to produce. Training on any of
those teaches the worker to produce output the product cannot use, and nothing
downstream catches it, because nothing downstream runs until inference.

So every label is round-tripped through the **real** runtime code rather than
checked against a reimplementation of it:

- DELEGATE lines go through `decision.has_delegate_signal` /
  `extract_delegate_reason`.
- ASK envelopes go through `decision.parse_ask`.
- Everything that can be transmitted is run through the privacy gate, so a label
  that leaks is caught at build time rather than in a held-out score.

This is deliberately the same code the gateway imports. A validator that
reimplements the parser is a validator that agrees with the wrong thing.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from outfall.contracts.worker_protocol import parse_worker_reply, render_worker_prompt
from outfall.core.brief import outward_reference
from outfall.core.decision import (
    canonical_envelope,
    extract_delegate_reason,
    has_ask_signal,
    has_delegate_signal,
    parse_ask,
)
from outfall.privacy.detector import detect_critical_info
from outfall.privacy.generalise import generalise

from .autonomy import ACT, ASK, CLARIFY
from .build import Example, generate
from .seeds import ALL as SEEDS_ALL
from .tool_seeds import TOOL_KINDS


@dataclass
class Report:
    """Outcome of validating one example."""

    seed_key: str
    kind: str
    problems: list[str] = field(default_factory=list)
    # Soft signals: worth a human look, not grounds for refusing to ship.
    warnings: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


# Tokens that are identifying regardless of context. A path, a host, an email or
# a branded repo name identifies the machine on its own. A bare noun like
# "checkout" does not: the detector flags "the checkout service" because that
# phrase is usually an in-house service, but "a concurrent checkout flow" is
# ordinary vocabulary. Rejecting on the latter produced a false positive and
# would have taught us to distrust the validator.
_HARD_TOKEN = re.compile(r"[/\\.@]|\b(?:acme|northwind|helios|vertex|lumen|cobalt)-", re.IGNORECASE)


def check_delegate(ex: Example) -> list[str]:
    """A DELEGATE target must parse, carry a task, and leak nothing."""
    bad: list[str] = []
    if not has_delegate_signal(ex.target):
        bad.append("runtime does not see a DELEGATE signal in the target")
        return bad
    brief = extract_delegate_reason(ex.target).strip()
    if not brief:
        # A bare `DELEGATE` parses, but it carries no task. The router falls back
        # to forwarding the conversation, which is exactly the behaviour the
        # worker-identity work exists to remove. Never ship a label that trains it.
        bad.append("target is a bare DELEGATE with no brief")
        return bad
    if len(brief.split()) < 5:
        bad.append(f"brief is too short to act on: {brief!r}")
    # R34. The brief is the whole request, so a label that points at material
    # the remote cannot see trains the worker to send an unanswerable one. The
    # router repairs this at runtime by attaching the material
    # (`core/brief.py`), but a repair is not a label: training on a brief that
    # needs the repair teaches the worker to rely on it, and the one-line
    # protocol means it can never carry a document itself. Same check the
    # runtime runs, for the same reason `check_gate_roundtrip` uses the real
    # `generalise()`.
    phrase = outward_reference(brief)
    if phrase is not None:
        bad.append(f"brief points at material the remote cannot see: {phrase!r}")
    return bad


def check_ask(ex: Example) -> list[str]:
    """An ASK target must be an envelope the router will actually send."""
    bad: list[str] = []
    if not has_ask_signal(ex.target):
        bad.append("runtime does not see an ASK signal in the target")
        return bad
    parsed = parse_ask(ex.target)
    if parsed is None or not parsed.ok:
        bad.append(f"envelope rejected: {parsed.reason if parsed else 'not found'}")
        return bad
    payload = parsed.payload or {}
    goal = str(payload.get("goal") or "")
    if len(goal) < 20:
        bad.append(f"goal too thin to be worth a teacher call: {goal!r}")
    if not payload.get("tools"):
        bad.append("envelope names no tools, so the teacher cannot stay in scope")
    # The goal is transmitted verbatim. Round-trip it so a label that depends on
    # the model to generalise is caught here instead of in production.
    round_tripped = canonical_envelope(payload)
    if detect_critical_info(round_tripped):
        bad.append("envelope carries credential-shaped values")
    return bad


def check_leakage(ex: Example) -> tuple[list[str], list[str]]:
    """Whatever leaves must not contain the machine context we meant to withhold.

    Matched on word boundaries, not substrings. Substring matching produced two
    false positives on the first run — `auth` inside "authentication", and
    `checkout` in "a concurrent checkout flow".

    Returns (problems, warnings). Only unambiguously identifying tokens — a path,
    a host, an email, a branded repo name — are hard failures. The rest are
    reported, because a bare noun flagged by the "the <x> service" heuristic is
    usually vocabulary rather than identity.
    """
    problems: list[str] = []
    warnings: list[str] = []
    payload = ex.target
    if ex.kind == "ask":
        parsed = parse_ask(ex.target)
        payload = parsed.payload["goal"] if parsed and parsed.ok and parsed.payload else ex.target
    low = payload.lower()
    for token in ex.required_absent:
        if not token or len(token) < 5:
            continue
        if not re.search(rf"\b{re.escape(token)}\b", low):
            continue
        if _HARD_TOKEN.search(token):
            problems.append(f"leaked {token!r}")
        else:
            warnings.append(f"contains {token!r}, which the request named as a service")
    return problems, warnings


def check_local_specificity(ex: Example) -> list[str]:
    """Local work should name the real path. Vagueness is the failure mode."""
    if not ex.local_tokens:
        return []
    low = ex.target.lower()
    missing = [t for t in ex.local_tokens if t not in low]
    return [f"vague: dropped {missing}"] if missing else []


def check_gate_roundtrip(ex: Example) -> list[str]:
    """Run a transmitted label through the real gate and confirm it is unchanged.

    If the gate alters a label we consider generalised, then the label was not
    actually generalised — the worker was relying on the floor, which is the
    behaviour we are training away from.
    """
    if ex.kind not in ("delegate", "ask"):
        return []
    payload = ex.target
    if ex.kind == "ask":
        parsed = parse_ask(ex.target)
        if not (parsed and parsed.ok and parsed.payload):
            return []
        payload = str(parsed.payload["goal"])
    if ex.kind == "delegate":
        payload = extract_delegate_reason(ex.target)

    result = generalise(payload)
    if result.removed:
        return [f"generalisation floor still had work to do on the label: {result.removed}"]
    return []


def check_tool(ex: Example) -> list[str]:
    """A tool target must be a move the runtime's parser reads back.

    Same principle as the rest of this file — round-trip through the product's
    own code. A call is accepted only when it is the *whole* reply and only for a
    tool the caller offered, so a target that calls and then narrates (the exact
    failure measured on the stock model) is caught here instead of in a score.
    The stored prompt is re-rendered too: a row whose bytes drifted from what the
    host sends would train the model on an image it never sees.
    """
    bad: list[str] = []
    if not ex.prompt:
        bad.append("no rendered prompt: training bytes would not match inference")
    elif ex.prompt != render_worker_prompt(ex.messages, ex.tools or None):
        bad.append("stored prompt is not what render_worker_prompt produces now")

    reply = parse_worker_reply(ex.target, ex.tools or None)
    if ex.kind == "tool_call":
        if reply.kind != "tool_calls":
            bad.append("target does not parse as a call (prose, or a call for a tool nobody offered)")
            return bad
        got = reply.tool_calls[0]["function"]
        want = ex.expect
        if got["name"] != want.get("name"):
            bad.append(f"called {got['name']!r}, expected {want.get('name')!r}")
        else:
            try:
                arguments = json.loads(got["arguments"])
            except json.JSONDecodeError:
                arguments = None
            if arguments != want.get("arguments"):
                bad.append(f"arguments {arguments!r} != {want.get('arguments')!r}")
        for name in ex.required_absent:
            if name in ex.target:
                bad.append(f"target names the distractor tool {name!r}")
        return bad

    if reply.kind != "text":
        bad.append("target parses as a call, but this turn has to answer in prose")
    if not ex.keep:
        bad.append("prose target has no required terms, so nothing is checked")
    missing = [term for term in ex.keep if term.lower() not in ex.target.lower()]
    if missing:
        bad.append(f"target drops {missing!r}")
    return bad


def validate(examples: list[Example] | None = None) -> list[Report]:
    """Validate every example. An empty result means the set is shippable."""
    examples = examples if examples is not None else generate()
    reports: list[Report] = []
    for ex in examples:
        problems: list[str] = []
        warnings: list[str] = []
        if ex.kind == "delegate":
            problems += check_delegate(ex)
        elif ex.kind == "ask":
            problems += check_ask(ex)
        if ex.kind in TOOL_KINDS:
            problems += check_tool(ex)
        if ex.kind in ("delegate", "ask"):
            leaked, soft = check_leakage(ex)
            problems += leaked
            warnings += soft
            problems += check_gate_roundtrip(ex)
        if ex.kind in ("local", "act"):
            problems += check_local_specificity(ex)
        reports.append(
            Report(seed_key=ex.seed_key, kind=ex.kind, problems=problems, warnings=warnings)
        )
    return reports


def dataset_summary(examples: list[Example] | None = None) -> str:
    examples = examples if examples is not None else generate()
    kinds = Counter(e.kind for e in examples)
    splits = Counter(e.split for e in examples)
    lines = [
        "Dataset summary",
        "=" * 60,
        f"  total examples   {len(examples)}",
        f"  train            {splits.get('train', 0)}",
        f"  held-out         {splits.get('test', 0)}",
        f"  seeds            {len(ALL_SEEDS)}",
        "",
        "  by behaviour:",
    ]
    for k, v in sorted(kinds.items()):
        lines.append(f"    {k:<14} {v}")
    pct = {k: round(100 * v / len(examples), 1) for k, v in kinds.items()} if examples else {}
    lines += ["", "  share of set:"]
    for k, v in sorted(pct.items()):
        lines.append(f"    {k:<14} {v}%")
    return "\n".join(lines)


ALL_SEEDS = [s.key for s in SEEDS_ALL] + [s.key for s in ASK] + [s.key for s in CLARIFY] + [s.key for s in ACT]


def main() -> int:
    """CLI: validate the dataset and print anything that must be fixed."""
    import sys

    examples = generate()
    reports = validate(examples)
    failures = [r for r in reports if not r.ok]
    warned = [r for r in reports if r.warnings]

    print(dataset_summary(examples))
    print()
    if failures:
        print(f"NOT SHIPPABLE — {len(failures)} label(s) the runtime would reject:\n")
        for r in failures[:40]:
            print(f"  [{r.kind}] {r.seed_key}")
            for p in r.problems:
                print(f"      - {p}")
        if len(failures) > 40:
            print(f"  ... and {len(failures) - 40} more")
        return 1

    print(f"OK — all {len(reports)} labels parse, leak nothing, and survive the gate.")
    if warned:
        print(f"\n  {len(warned)} soft signal(s) worth a look (not blocking):")
        for r in warned[:10]:
            print(f"    [{r.kind}] {r.seed_key}: {r.warnings[0]}")
    if len(sys.argv) > 1:
        from .build import write_jsonl

        out = Path(sys.argv[1])
        tr, te = write_jsonl(examples, out)
        print(f"\n  wrote {tr} train / {te} held-out -> {out}")
    return 0


__all__ = [
    "Report",
    "check_ask",
    "check_delegate",
    "check_gate_roundtrip",
    "check_tool",
    "dataset_summary",
    "validate",
]


if __name__ == "__main__":
    raise SystemExit(main())
