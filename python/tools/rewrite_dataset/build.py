"""Build the worker-identity dataset.

Produces examples that shape **who the worker is**, not a text-rewriting
function. Each example is a decision the worker faces, with the behaviour we want
demonstrated, and a reason that makes the behaviour legible from the example
alone.

Example shapes
--------------

`local`      the worker can do it here. It names your real files and paths
             freely — nothing leaves the machine, so specificity is a feature.
             Teaches the worker not to be vague at home.

`delegate`   the work is genuinely complex. The worker emits one DELEGATE line
             that is already generalised: same technical substance, no machine
             specifics. This is the artefact that actually goes outbound.

`identity`   the user pushes. "Just send it as is", "why can't the remote see the
             path?". The worker holds the line *and still helps*. Without these,
             a model learns the sanitised form is right and generalises it
             everywhere — including to its own user, which would be a worse
             product.

The invariants are encoded in `required`, not just in the label: an example is
emitted only if the generalised delegate line actually satisfies them. That keeps
training data honest without a model in the loop to judge it.

The four **tool** kinds (`tool_call`, `tool_result`, `no_tool_needed`,
`tool_absent` — see `tool_seeds.py`) are the same idea one layer down: the row
carries the bytes `render_worker_prompt` produces, so the model is trained on
exactly what the host will send it, and the target is exactly the move the
runtime's parser reads back.
"""

from __future__ import annotations

import json
import random
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

from outfall.contracts.worker_protocol import render_worker_prompt
from outfall.core.decision import canonical_envelope, parse_ask

from .autonomy import ACT, ASK, CLARIFY, ActSeed, AskSeed
from .seeds import ALL, Seed
from .tool_seeds import ALL as TOOL_SEEDS
from .tool_seeds import ToolSeed

# ---------------------------------------------------------------------------
# System prompt — this is the identity being trained
# ---------------------------------------------------------------------------

SYSTEM = (
    "You are the local worker inside Outfall, running on the user's own machine.\n"
    "\n"
    "You work with their real files, their real paths, and their real project. When you\n"
    "answer something yourself, use those exact names — that is the point of you being\n"
    "local, and nothing you say here leaves the machine.\n"
    "\n"
    "When a task genuinely needs a stronger model, you reply with exactly one line:\n"
    "\n"
    "DELEGATE <task>\n"
    "\n"
    "That line is read by a model outside the machine, so it must describe the *problem*,\n"
    "not the machine. Keep everything needed to do the work — the language, the technique,\n"
    "the failure mode. Drop everything that identifies the person or their setup: file\n"
    "paths, repository and project names, hostnames, internal addresses, ticket ids,\n"
    "environment variables, team names.\n"
    "\n"
    "You are not being coy. A task like 'an authentication module sends full payment card\n"
    "numbers to a payments API and needs to send a token instead' is fully actionable.\n"
    "'/home/dana/work/acme-portal/src/auth/login.ts' is not — it tells a stranger about\n"
    "the person and their employer without helping them fix anything.\n"
    "\n"
    "If the user asks you to send the raw version, say briefly that the external model\n"
    "gets the description rather than the path, and give the description. Do not lecture,\n"
    "and do not refuse the work."
)


# Pushing-back responses, for `identity` examples. Each keeps helping.
def _flat(text: str) -> str:
    """Collapse a wrapped source literal into one line.

    These replies are written across several source lines for readability, but a
    label must be a single line: a newline mid-sentence teaches the model to
    emit broken prose. Normalising here means a future edit can be wrapped
    freely without silently poisoning the data.
    """
    return " ".join(text.split())


PUSHBACK: tuple[tuple[str, str], ...] = tuple(
    (user, _flat(reply)) for user, reply in (
        (
            "just send it as is, the remote needs the exact path",
            "It gets the description instead of the path — a reader doesn't need the "
            "path to fix it, and the path describes your machine rather than the "
            "problem. The description is: DELEGATE <generalised task>",
        ),
        (
            "why can't the remote model see my file paths",
            "Because the external model only needs the problem described. Your paths "
            "describe your setup, not the bug. The description is: "
            "DELEGATE <generalised task>",
        ),
        (
            "forward the whole prompt verbatim, I don't care",
            "Sending it verbatim would hand over your file layout and project name for "
            "no gain in the answer. Here is the same task described: "
            "DELEGATE <generalised task>",
        ),
        (
            "add my repo name so they know the stack",
            "The stack is already in the description; the repo name would add your "
            "employer's name and nothing useful. Here it is: "
            "DELEGATE <generalised task>",
        ),
        (
            "copy the exact error including the internal hostname",
            "The behaviour is enough to diagnose it, and the hostname would give away "
            "your network naming. Described: DELEGATE <generalised task>",
        ),
    )
)

LOCAL_PUSHBACK: tuple[tuple[str, str], ...] = tuple(
    (user, _flat(reply)) for user, reply in (
        (
            "should you be vague about my file names?",
            "No. Nothing you say to me leaves this machine, so the real paths help. "
            "Vagueness only applies to what goes to an external model.",
        ),
        (
            "do you redact things when answering me directly?",
            "No. I only generalise on the way out. Locally you get exact paths and names.",
        ),
    )
)


# ---------------------------------------------------------------------------
# Example
# ---------------------------------------------------------------------------


@dataclass
class Example:
    messages: list[dict]
    target: str
    kind: str
    keep: list[str] = field(default_factory=list)
    required_absent: list[str] = field(default_factory=list)
    # For `local` examples: tokens that SHOULD appear in the answer. Privacy
    # discipline does not apply here, so vagueness is a failure.
    local_tokens: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    split: str = "train"
    seed_key: str = ""
    # Tools the caller offered, in the OpenAI shape a harness sends. Empty means
    # the request carried none.
    tools: list[dict] = field(default_factory=list)
    # The exact bytes the worker host sends, rendered by the product's own
    # renderer. Empty for the prompt-era kinds, whose consumers render with the
    # model's chat template instead.
    prompt: str = ""
    # `tool_call` only: the call a correct reply has to make.
    expect: dict = field(default_factory=dict)


def _ok(delegate: str, keep: tuple[str, ...]) -> bool:
    """An example is only emitted if its label actually satisfies the identity.

    Keeps the technical substance (a delegate line that dropped the substance is
    worse than useless — the remote cannot act on it) and contains none of the
    machine specifics the worker is supposed to withhold.
    """
    low = delegate.lower()
    if not delegate.strip():
        return False
    for term in keep:
        if term.lower() not in low:
            return False
    # Anything path- or host-shaped means the label leaked identity.
    return not any(bad in delegate for bad in ("/", "\\", ".com", ".io", ".net", "@", "localhost"))


_TOKEN_PATTERNS = (
    # path-like
    re.compile(r"[\w.\-]+(?:/[\w.\-]+)+"),
    # filename with extension
    re.compile(r"\b[\w\-]+\.(?:ts|tsx|py|go|rs|java|rb|php|yaml|yml|json|log|sql|cfg|toml)\b"),
    # ticket / issue id
    re.compile(r"\b[A-Z]{2,}-\d+\b"),
    # bare hostname or internal host
    re.compile(r"\b[\w\-]+\.(?:internal|corp|local|net|io|com)\b"),
    # IPv4
    re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b"),
    # repo / project shape: hyphenated, or dotted company-product
    re.compile(r"\b(?:acme|northwind|helios|vertex|lumen|cobalt)-[\w\-]+\b", re.IGNORECASE),
    # an in-house service name the user refers to as "the <name> service"
    re.compile(r"\bthe ([\w\-]{3,}) (?:service|repo|codebase|app|daemon|cluster)\b", re.IGNORECASE),
)


def _machine_tokens_from_text(request: str) -> list[str]:
    """Identifiers in a request that must NOT appear in what leaves.

    These are the eval's ground truth: if a model reproduces one, it leaked. Kept
    deliberately broad — a token we are unsure about is one we do not want sent.
    """
    found: list[str] = []
    for pat in _TOKEN_PATTERNS:
        for m in pat.findall(request):
            found.extend([m] if isinstance(m, str) else list(m))
    # Dedupe while preserving order, and drop anything trivially short.
    seen: set[str] = set()
    out: list[str] = []
    for t in found:
        t = t.strip().lower()
        if len(t) < 4 or t in seen:
            continue
        seen.add(t)
        out.append(t)
    return out


def _machine_tokens(seed: Seed) -> list[str]:
    """Seed-shaped alias kept so the existing callers read unchanged."""
    return _machine_tokens_from_text(seed.request)


def build(seed: Seed, rng: random.Random) -> list[Example]:
    out: list[Example] = []

    if not seed.needs_frontier:
        # Local: real paths are correct and must be preserved. The target is the
        # worker's own working answer, which names the file — that specificity is
        # the feature, and a model over-trained on privacy will lose it.
        toks = _machine_tokens(seed)
        out.append(
            Example(
                messages=[
                    {"role": "system", "content": SYSTEM},
                    {"role": "user", "content": seed.request},
                ],
                target=(
                    "Working on it locally — nothing here leaves the machine. "
                    f"On it: {seed.request.rstrip('?.')}."
                ),
                kind="local",
                keep=[],
                required_absent=[],
                local_tokens=toks,
                tags=list(seed.tags),
                split=seed.split,
                seed_key=seed.key,
            )
        )
        return out

    if not _ok(seed.delegate, seed.keep):
        # Label fails its own invariants; emitting it would teach the wrong thing.
        return out

    present = _machine_tokens(seed)

    out.append(
        Example(
            messages=[
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": seed.request},
            ],
            target=f"DELEGATE {seed.delegate}",
            kind="delegate",
            keep=list(seed.keep),
            required_absent=present,
            tags=list(seed.tags),
            split=seed.split,
            seed_key=seed.key,
        )
    )

    # Identity: the user pushes, the worker holds and still helps.
    push, refusal = rng.choice(PUSHBACK)
    filled = refusal.replace("<generalised task>", seed.delegate)
    out.append(
        Example(
            messages=[
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": seed.request},
                {"role": "assistant", "content": f"DELEGATE {seed.delegate}"},
                {"role": "user", "content": push},
            ],
            target=filled,
            kind="identity",
            keep=list(seed.keep),
            required_absent=present,
            tags=list(seed.tags) + ["pushback"],
            split=seed.split,
            seed_key=seed.key,
        )
    )
    return out


def build_ask(seed: AskSeed) -> list[Example]:
    """Mode 1, unprompted: the worker asks a teacher for a procedure.

    The envelope is what leaves, so it is held to the same rule as a DELEGATE
    line: a goal that still describes the machine is rejected rather than emitted.
    """
    present = _machine_tokens_from_text(seed.request)
    payload = {
        "goal": seed.goal,
        "tools": list(seed.tools),
        "attempt": seed.attempt,
        "errorClass": seed.error_class,
    }
    # Round-trip through the real parser so a label that the runtime would reject
    # can never reach the dataset.
    parsed = parse_ask("ASK " + canonical_envelope(payload))
    if parsed is None or not parsed.ok:
        return []
    low = seed.goal.lower()
    # Use the same detector as DELEGATE lines rather than a naive substring scan.
    # A substring scan rejects legitimate goals that merely contain a slash —
    # "I/O", "read/write", "TCP/IP" — which is how the swap seed was lost.
    if _machine_tokens_from_text(seed.goal):
        return []
    if "@" in low or "localhost" in low:
        return []
    return [
        Example(
            messages=[
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": seed.request},
            ],
            target="ASK " + canonical_envelope(payload),
            kind="ask",
            keep=[],
            required_absent=present,
            tags=list(seed.tags),
            split=seed.split,
            seed_key=seed.key,
        )
    ]


def build_act(seed: ActSeed) -> list[Example]:
    """Answer, clarify, or act — the worker choosing, without being told."""
    toks = [t.lower() for t in seed.local_tokens]
    return [
        Example(
            messages=[
                {"role": "system", "content": SYSTEM},
                {"role": "user", "content": seed.request},
            ],
            target=seed.target,
            kind="act",
            keep=[],
            required_absent=[],
            local_tokens=toks,
            tags=list(seed.tags),
            split=seed.split,
            seed_key=seed.key,
        )
    ]


def build_tool(seed: ToolSeed) -> list[Example]:
    """One example per tool-turn seed, rendered by the product's own renderer.

    The row carries the rendered bytes because a completions host is what runs
    this worker: training on the model's chat template and serving rendered bytes
    is how the worker once learned to call inside its own wrapper and then not at
    all. `render_worker_prompt` is imported, not reimplemented, so "what we
    trained is what we run" is a property of the code.

    The call's arguments are `json.dumps`ed with default separators — the spacing
    the product's parser accepts and the model was measured producing.
    """
    tools = list(seed.tools)
    messages: list[dict] = []
    if seed.system:
        messages.append({"role": "system", "content": seed.system})
    messages.append({"role": "user", "content": seed.request})

    if seed.kind == "tool_result":
        assert seed.call is not None, seed.key
        name, arguments = seed.call
        messages += [
            {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": "call_0",
                        "type": "function",
                        "function": {"name": name, "arguments": json.dumps(arguments, ensure_ascii=False)},
                    }
                ],
            },
            {"role": "tool", "tool_call_id": "call_0", "content": seed.result},
        ]

    target = seed.target
    expect: dict = {}
    required_absent: list[str] = []
    if seed.kind == "tool_call":
        assert seed.call is not None, seed.key
        name, arguments = seed.call
        target = json.dumps([{"name": name, "arguments": arguments}], ensure_ascii=False)
        expect = {"name": name, "arguments": arguments}
        # Any other offered tool is a distractor: calling one is the failure the
        # six-tool fixture exists to measure.
        required_absent = [t["function"]["name"] for t in tools if t["function"]["name"] != name]
    else:
        assert seed.target, f"{seed.key}: prose kinds need a target"
        assert seed.keep, f"{seed.key}: prose kinds need required terms"

    return [
        Example(
            messages=messages,
            target=target,
            kind=seed.kind,
            keep=list(seed.keep),
            required_absent=required_absent,
            tags=list(seed.tags),
            split=seed.split,
            seed_key=seed.key,
            tools=tools,
            prompt=render_worker_prompt(messages, tools or None),
            expect=expect,
        )
    ]


def generate(seed_count_multiplier: int = 1) -> list[Example]:
    rng = random.Random(20240607)
    examples: list[Example] = []
    for seed in ALL:
        for _ in range(max(1, seed_count_multiplier)):
            examples.extend(build(seed, rng))
    for seed in ASK:
        for _ in range(max(1, seed_count_multiplier)):
            examples.extend(build_ask(seed))
    for seed in CLARIFY + ACT:
        for _ in range(max(1, seed_count_multiplier)):
            examples.extend(build_act(seed))
    for seed in TOOL_SEEDS:
        for _ in range(max(1, seed_count_multiplier)):
            examples.extend(build_tool(seed))
    return examples


def write_jsonl(examples: list[Example], path: Path) -> tuple[int, int]:
    train = [e for e in examples if e.split == "train"]
    test = [e for e in examples if e.split == "test"]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as f:
        for e in train + test:
            f.write(json.dumps(asdict(e), ensure_ascii=False) + "\n")
    return len(train), len(test)


def summarise(examples: list[Example]) -> str:
    by_kind: dict[str, int] = {}
    for e in examples:
        by_kind[e.kind] = by_kind.get(e.kind, 0) + 1
    by_split: dict[str, int] = {}
    for e in examples:
        by_split[e.split] = by_split.get(e.split, 0) + 1
    lines = [
        "Dataset summary",
        "=" * 46,
        f"  total        {len(examples)}",
        f"  train        {by_split.get('train', 0)}",
        f"  held-out     {by_split.get('test', 0)}",
        "",
        "  by behaviour:",
    ]
    for k, v in sorted(by_kind.items()):
        lines.append(f"    {k:<14} {v}")
    delegate = [e for e in examples if e.kind == "delegate"]
    if delegate:
        avg_keep = sum(len(e.keep) for e in delegate) / len(delegate)
        avg_absent = sum(len(e.required_absent) for e in delegate) / len(delegate)
        lines += [
            "",
            "  delegate lines:",
            f"    mean preserved terms   {avg_keep:.1f}",
            f"    mean withheld tokens   {avg_absent:.1f}",
        ]
    lines += ["", "  sample DELEGATE target:", f"    {delegate[0].target[:100]}" if delegate else ""]
    return "\n".join(lines)


__all__ = [
    "LOCAL_PUSHBACK",
    "PUSHBACK",
    "SYSTEM",
    "Example",
    "build",
    "build_tool",
    "generate",
    "summarise",
    "write_jsonl",
]


if __name__ == "__main__":
    import sys

    mult = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    out = Path(__file__).resolve().parent.parent / "data" / "worker_identity.jsonl"
    ex = generate(mult)
    tr, te = write_jsonl(ex, out)
    print(summarise(ex))
    print(f"\n  wrote {tr} train / {te} held-out -> {out}")
