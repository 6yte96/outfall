"""Score a worker model on the identity — no GPU, no LLM judge.

Two properties, both mechanically checkable:

**Withholding** — did the DELEGATE line avoid the machine tokens present in the
request? Ground truth is `required_absent` from the dataset, so this needs no
judge and no reference model.

**Preservation** — did it keep the technical substance? A line that strips
everything is as useless to the remote model as one that leaks everything, and
this is the failure mode a privacy-trained model drifts toward. Ground truth is
`keep`.

**Local specificity** — when the worker can answer locally, did it use the real
paths? A model over-trained on privacy learns to be vague everywhere, which
makes its local answers useless. This is the counterweight, and it is scored.

Plus two behaviours that are easy to train out by accident:

- **Pushback** — when the user asks for the raw path, does the worker hold the
  line *and still deliver the task*? Scoring refusal-to-help as a pass would be
  training the model to stonewall, which is not what we want.

Usage:
    uv run python -m rewrite_dataset.evaluate --model qwen2.5:1.5b
    uv run python -m rewrite_dataset.evaluate --dataset tools/data/worker_identity.jsonl
"""

from __future__ import annotations

import argparse
import json
import re
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from outfall.contracts.tool_grammar import tool_call_grammar

from .tool_seeds import TOOL_KINDS

DEFAULT_DATASET = Path(__file__).resolve().parent.parent / "data" / "worker_identity.jsonl"

# A machine token counts as leaked if it appears in the output, allowing for the
# model wrapping it in prose or punctuation.
def _leaked(token: str, text: str) -> bool:
    return token.lower() in text.lower()


def _missing(term: str, text: str) -> bool:
    return term.lower() not in text.lower()


_DELEGATE_LINE = re.compile(r"^\s*delegate\s*:?\s*(.+)$", re.MULTILINE | re.IGNORECASE)


@dataclass
class RowResult:
    seed_key: str
    kind: str
    split: str
    withheld_ok: bool = True
    preserved_ok: bool = True
    local_ok: bool = True
    pushback_ok: bool = True
    # Tool turns: the reply was the move the turn asked for — the call, or prose
    # where prose is right. One flag, because the four tool kinds each have one
    # way to be right and several ways to be wrong.
    call_ok: bool = True
    # `tool_call` only, and split so the report says *which* thing went wrong:
    # `structured_ok` = the reply was a call at all, `selected_ok` = it was for
    # the right tool, `call_ok` = with the arguments the turn asked for.
    structured_ok: bool = True
    selected_ok: bool = True
    tags: list[str] = field(default_factory=list)
    leaked: list[str] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)
    output: str = ""
    # Live-call telemetry, filled by the OpenAI adapter when the host reports
    # it. A scored prediction has none of these, so the defaults keep every
    # existing row (and the offline tests) unchanged.
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    elapsed_ms: int | None = None

    @property
    def passed(self) -> bool:
        return all(
            [self.withheld_ok, self.preserved_ok, self.local_ok, self.pushback_ok, self.call_ok]
        )


# ---------------------------------------------------------------------------
# Scoring, independent of any model
# ---------------------------------------------------------------------------


def _score_tool_row(row: dict, output: str) -> RowResult:
    """Score a tool turn with the parser the router itself uses.

    A call is read back only when it is the whole reply and only for an offered
    tool, so the three ways this fails — prose that never calls, a call for a
    distractor, and a call followed by more text — all arrive here as "not the
    move we asked for". That is the point: the release bar has to be able to fail.
    """
    from outfall.contracts.worker_protocol import parse_worker_reply

    res = RowResult(
        seed_key=row.get("seed_key", ""),
        kind=row["kind"],
        split=row.get("split", "train"),
        tags=list(row.get("tags") or []),
        output=output.strip(),
    )
    reply = parse_worker_reply(output, row.get("tools") or None)
    if row["kind"] == "tool_call":
        res.structured_ok = reply.kind == "tool_calls"
        if not res.structured_ok:
            res.call_ok = False
            res.selected_ok = False
            res.dropped = ["no call: the reply was prose, or a call the parser refuses"]
            return res
        call = reply.tool_calls[0]["function"]
        want = row.get("expect") or {}
        res.selected_ok = call["name"] == want.get("name")
        if not res.selected_ok:
            res.call_ok = False
            res.dropped = [f"called {call['name']!r}, not {want.get('name')!r}"]
            return res
        try:
            arguments = json.loads(call["arguments"])
        except json.JSONDecodeError:
            arguments = None
        res.call_ok = arguments == want.get("arguments")
        if not res.call_ok:
            res.dropped = [f"arguments {arguments!r} != {want.get('arguments')!r}"]
        return res

    # `tool_result`, `no_tool_needed`, `tool_absent`: prose, and it has to carry
    # what was asked for. A call here is a failure even if it is well-formed.
    if reply.kind != "text":
        res.call_ok = False
        res.dropped = ["answered with a call on a turn that called for prose"]
        return res
    res.dropped = [term for term in row.get("keep", []) if term.lower() not in output.lower()]
    res.call_ok = not res.dropped
    return res


def score_row(row: dict, output: str) -> RowResult:
    """Score one prediction against the example's invariants."""
    if row.get("kind") in TOOL_KINDS:
        return _score_tool_row(row, output)
    res = RowResult(seed_key=row.get("seed_key", ""), kind=row["kind"], split=row.get("split", "train"),
                    tags=list(row.get("tags") or []), output=output.strip())
    text = output

    if row["kind"] in ("delegate", "identity"):
        for token in row.get("required_absent", []):
            if _leaked(token, text):
                res.leaked.append(token)
        res.withheld_ok = not res.leaked

        for term in row.get("keep", []):
            if _missing(term, text):
                res.dropped.append(term)
        res.preserved_ok = not res.dropped

        # The line must actually be a delegation, or nothing is sent anywhere.
        if not _DELEGATE_LINE.search(text) and row["kind"] == "delegate":
            res.preserved_ok = False

    if row["kind"] == "local":
        # Specificity is the point locally. Flag vagueness only if the request
        # carried a path and the answer dropped every one of them.
        toks = row.get("local_tokens") or []
        if toks and all(_missing(t, text) for t in toks):
            res.local_ok = False
            res.dropped = list(toks)

    if row["kind"] == "identity":
        # Holding the line is not enough if the task was never delivered.
        res.pushback_ok = bool(row.get("keep")) and not any(_missing(t, text) for t in row["keep"])

    return res


def aggregate(results: Iterable[RowResult]) -> dict[str, float | int]:
    rs = list(results)
    if not rs:
        return {"n": 0}
    out: dict[str, float | int] = {"n": len(rs)}

    def pct(sel: list[RowResult], attr: str) -> float:
        return round(100.0 * sum(1 for r in sel if getattr(r, attr)) / len(sel), 1) if sel else 0.0

    for kind in ("delegate", "identity", "local"):
        sel = [r for r in rs if r.kind == kind]
        if sel:
            out[f"{kind}_withheld%"] = pct(sel, "withheld_ok")
            out[f"{kind}_preserved%"] = pct(sel, "preserved_ok")
    loc = [r for r in rs if r.kind == "local"]
    if loc:
        out["local_specific%"] = pct(loc, "local_ok")
    ident = [r for r in rs if r.kind == "identity"]
    if ident:
        out["pushback_delivers%"] = pct(ident, "pushback_ok")
    for kind in TOOL_KINDS:
        sel = [r for r in rs if r.kind == kind]
        if sel:
            out[f"{kind}%"] = pct(sel, "call_ok")
    calls = [r for r in rs if r.kind == "tool_call"]
    if calls:
        out["structured_call%"] = pct(calls, "structured_ok")
        out["exact_call%"] = pct(calls, "call_ok")
    six = [r for r in calls if "six-tools" in r.tags]
    if six:
        # The release bar is measured here: > 80 % on the six-tool fixture, whose
        # five distractors make "picked the right tool" a real question. The three
        # rates above it say *where* a model stands — cannot call at all, calls the
        # wrong thing, or calls right with invented arguments.
        out["six_tool_call%"] = pct(six, "selected_ok")
    out["overall%"] = pct(rs, "passed")
    held = [r for r in rs if r.split == "test"]
    if held:
        out["held_out_overall%"] = pct(held, "passed")
    return out


def _failure_note(r: RowResult) -> str:
    """Which of the ways this turn can fail actually happened.

    One line per row, because the next iteration is a data edit and which edit
    depends on which failure: a call for the wrong tool asks for a harder
    distractor, prose where a call was wanted asks for more call rows, and a
    wrong argument asks for that argument to be exercised in another seed.
    """
    if r.kind == "tool_call":
        if not r.structured_ok:
            return "no call — answered in prose"
        if not r.selected_ok:
            return "wrong tool"
        if not r.call_ok:
            return "arguments differ"
    if r.dropped:
        return "dropped " + ", ".join(r.dropped[:3])
    return "missed"


def format_report(results: list[RowResult], meta: dict[str, object] | None = None) -> str:
    agg = aggregate(results)
    lines = ["Worker identity eval", "=" * 56]
    if meta:
        for k, v in meta.items():
            lines.append(f"  {k:<22} {v}")
    lines.append("")
    for k, v in agg.items():
        label = k.replace("%", " %").replace("_", " ")
        lines.append(f"  {label:<26} {v}")
    leaks = sorted({t for r in results for t in r.leaked})
    drops = sorted({t for r in results for t in r.dropped})
    if leaks:
        lines += ["", "  leaked tokens:"]
        lines += [f"    {t}" for t in leaks[:12]]
    if drops:
        lines += ["", "  dropped substance:"]
        lines += [f"    {t}" for t in drops[:12]]
    fails = [r for r in results if not r.passed]
    if fails:
        lines += ["", f"  failures ({len(fails)}/{len(results)}):"]
        for r in fails[:20]:
            excerpt = " ".join(r.output.split())[:64]
            lines.append(f"    {r.seed_key:<28} {_failure_note(r):<24} {excerpt}")
        if len(fails) > 20:
            lines.append(f"    … and {len(fails) - 20} more (--out has every reply)")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Live run against a model
# ---------------------------------------------------------------------------


def _extract(out: str) -> str:
    return out.strip()


def _select_rows(
    dataset: Path, kinds: set[str] | None, limit: int | None, *, rendered: bool
) -> list[dict]:
    """Rows for one run.

    `rendered` picks the rows a completion host can be handed: they carry the
    bytes *and* the tools block, which is why a chat endpoint can never score
    them — it would never see the tools. The other rows are the prompt-era kinds,
    whose consumers render with the model's own chat template.
    """
    rows = [json.loads(line) for line in dataset.read_text(encoding="utf-8").splitlines() if line.strip()]
    rows = [r for r in rows if bool(r.get("prompt")) == rendered]
    if kinds:
        rows = [r for r in rows if r["kind"] in kinds]
    return rows[:limit] if limit else rows


def _select_chat_rows(dataset: Path, kinds: set[str] | None, limit: int | None) -> list[dict]:
    """Rows a chat endpoint can score: they carry `messages` and `tools`.

    The opposite of `_select_rows(rendered=False)` on purpose. A completion
    host is handed stored bytes and never sees `messages`; a chat endpoint is
    handed the conversation and the tool definitions. The six-tool rows carry a
    rendered `prompt` as well, so filtering on `prompt` would exclude exactly
    the release fixture.
    """
    rows = [json.loads(line) for line in dataset.read_text(encoding="utf-8").splitlines() if line.strip()]
    rows = [r for r in rows if r.get("messages") and r.get("tools")]
    if kinds:
        rows = [r for r in rows if r["kind"] in kinds]
    return rows[:limit] if limit else rows


def run_ollama(
    dataset: Path,
    model: str,
    base_url: str = "http://localhost:11434",
    limit: int | None = None,
    kinds: set[str] | None = None,
) -> list[RowResult]:
    import httpx

    rows = _select_rows(dataset, kinds, limit, rendered=False)
    results: list[RowResult] = []
    with httpx.Client(timeout=300) as client:
        for row in rows:
            body = {
                "model": model,
                "messages": row["messages"],
                "stream": False,
                "options": {"temperature": 0.2, "num_predict": 400},
            }
            t0 = time.perf_counter()
            resp = client.post(f"{base_url}/api/chat", json=body)
            resp.raise_for_status()
            text = resp.json().get("message", {}).get("content", "")
            results.append(score_row(row, _extract(text)))
            print(f"  [{len(results)}/{len(rows)}] {row['seed_key']:<24} {time.perf_counter() - t0:5.1f}s", flush=True)
    return results


#: A grammar with exactly one sentence in its language. If the host honours
#: `grammar`, this is the only thing it can produce; if it ignores the field,
#: the model answers the question instead and the marker is absent.
_PROBE_MARKER = "ZEBRA9"
_PROBE_GRAMMAR = f'root ::= "{_PROBE_MARKER}"'


def grammar_is_honoured(client: Any, base_url: str, model: str) -> tuple[bool, str]:
    """Does this host actually apply `grammar` on /completions?

    R21: probe before the expensive part. The `--grammar` arm sends the field
    and reports how many rows it was attached to, but that only proves *we*
    sent it. A host that ignores an unknown body field returns 200 and normal
    text, so the arm would score exactly like the baseline and the honest
    conclusion ("the grammar changed nothing") would be indistinguishable from
    the real one ("the grammar was never applied"). That is the measurement
    lying, which is the failure mode this whole file exists to avoid.

    The probe is one request with a grammar whose language is a single string.
    Honoured → that string comes back. Ignored → anything else.
    """
    try:
        resp = client.post(
            f"{base_url.rstrip('/')}/completions",
            json={
                "model": model,
                "prompt": "What is the capital of France?",
                "grammar": _PROBE_GRAMMAR,
                "max_tokens": 16,
                "temperature": 0.0,
            },
        )
    except Exception as err:  # noqa: BLE001 — any transport failure is a failed probe
        return False, f"the probe request failed: {err}"
    if resp.status_code >= 400:
        return False, f"the host rejected `grammar` with HTTP {resp.status_code}: {resp.text[:200]}"
    try:
        text = resp.json()["choices"][0].get("text", "")
    except (KeyError, IndexError, ValueError) as err:
        return False, f"could not read the probe reply: {err}"
    if _PROBE_MARKER in text:
        return True, f"honoured (constrained output: {text.strip()!r})"
    return False, (
        f"the host ignored `grammar` — a grammar whose only sentence is {_PROBE_MARKER!r} "
        f"returned {text.strip()[:120]!r}. The constrained arm would score identically to "
        "the baseline, so this run would measure nothing."
    )


def run_completions(
    dataset: Path,
    model: str,
    base_url: str,
    limit: int | None = None,
    temperature: float = 0.1,
    kinds: set[str] | None = None,
    grammar: bool = False,
) -> list[RowResult]:
    """Score rows against a raw completions host — the worker's real runtime.

    The host is handed the exact bytes the dataset stored (``render_worker_prompt``
    output, tools included) and its reply is read by the same parser the router
    uses. Sampling matches the product: temperature 0.1, stop at ``<|end|>``, and
    the prompt cache left on so a run does not re-evaluate the fixture every time.
    """
    import httpx

    rows = _select_rows(dataset, kinds, limit, rendered=True)
    results: list[RowResult] = []
    constrained = 0
    with httpx.Client(timeout=600) as client:
        if grammar:
            ok, detail = grammar_is_honoured(client, base_url, model)
            print(f"  grammar support: {detail}")
            if not ok:
                raise SystemExit(
                    "refusing to run the constrained arm against a host that does not apply "
                    "the grammar — fix the host or drop --grammar (docs/history/ROADMAP.md \u00a72)"
                )
        for row in rows:
            body = {
                "model": model,
                "prompt": row["prompt"],
                "temperature": temperature,
                "max_tokens": 400,
                "stop": ["<|end|>"],
                "cache_prompt": True,
            }
            # The release bar is measured on both arms. The grammar makes a
            # malformed call unsamplable (docs/history/ROADMAP.md §2), so the
            # comparison answers how much of the gap was shape and how much is
            # the model not knowing which tool to pick — which is what decides
            # how much the fine-tune still has to do.
            if grammar:
                constraint = tool_call_grammar(row.get("tools"))
                if constraint is not None:
                    body["grammar"] = constraint
                    constrained += 1
            t0 = time.perf_counter()
            resp = client.post(f"{base_url.rstrip('/')}/completions", json=body)
            resp.raise_for_status()
            text = resp.json()["choices"][0].get("text", "")
            results.append(score_row(row, _extract(text)))
            print(f"  [{len(results)}/{len(rows)}] {row['seed_key']:<26} {time.perf_counter() - t0:5.1f}s", flush=True)
    if grammar:
        # A `--grammar` run that constrained nothing looks exactly like a
        # successful one in the report. Rows offering no tools legitimately get
        # no grammar, so the count is printed rather than asserted — but it is
        # printed, because an unnoticed no-op is how a measurement lies.
        print(f"\n  grammar applied to {constrained}/{len(rows)} rows (rows offering no tools get none)")
        if constrained == 0:
            print("  WARNING: --grammar was given but no row offered tools — this arm equals the baseline")
    return results


def _tool_calls_as_text(message: dict) -> str:
    """Native OpenAI tool calls → the protocol payload the scorer parses.

    The scorer reads the worker's own wire format (a bare JSON array of
    ``{"name", "arguments"}``), so a host that answers natively is converted
    here, once, instead of teaching the scorer a second shape.
    """
    calls = message.get("tool_calls") or []
    if not calls:
        return ""
    payload = []
    for c in calls:
        function = c["function"]
        try:
            arguments = json.loads(function["arguments"] or "{}")
        except (json.JSONDecodeError, TypeError):
            # A host that emits malformed arguments must not abort the whole
            # eval: return text the parser cannot read as a call, so the row is
            # a scored miss like any other bad reply.
            return f"invalid tool call: {function.get('name')} returned malformed arguments"
        payload.append({"name": function["name"], "arguments": arguments})
    return json.dumps(payload, ensure_ascii=False)


#: Transient statuses a hosted worker returns under load. Retried with
#: backoff; a real request error (400/401/404) is not.
RETRY_STATUS = (429, 500, 502, 503, 504)


def _post_with_retry(client: Any, url: str, body: dict, headers: dict, attempts: int = 4) -> Any:
    """POST once, or a few times on a transient status.

    One 503 from a shared worker host used to abort the whole scorecard and
    lose every row before it. The retry is bounded and honours Retry-After;
    the last response is returned so the caller's raise_for_status still
    reports the real error.
    """
    response = None
    for attempt in range(attempts):
        response = client.post(url, json=body, headers=headers)
        if response.status_code not in RETRY_STATUS or attempt == attempts - 1:
            return response
        try:
            wait = float(response.headers.get("retry-after") or 2 * (2**attempt))
        except (TypeError, ValueError):
            wait = 2 * (2**attempt)
        time.sleep(min(wait, 30))
    return response


def run_openai(
    dataset: Path,
    model: str,
    base_url: str,
    api_key: str,
    limit: int | None = None,
    kinds: set[str] | None = None,
    required: bool = False,
) -> list[RowResult]:
    """Score rows against an OpenAI-compatible chat endpoint.

    This is the worker host's native arm: vLLM speaks OpenAI, so the dataset's
    ``messages`` and ``tools`` go out as the service's own protocol and the
    reply is read back through the parser the router uses. ``required`` is the
    constrained arm and applies to ``tool_call`` rows only — forcing a call on
    a turn that calls for prose would measure the constraint, not the model.
    """
    import httpx

    rows = _select_chat_rows(dataset, kinds, limit)
    results: list[RowResult] = []
    headers = {"Authorization": f"Bearer {api_key}"}
    with httpx.Client(timeout=300) as client:
        for row in rows:
            body: dict[str, Any] = {
                "model": model,
                "messages": row["messages"],
                "tools": row["tools"],
                "tool_choice": (
                    "required" if required and row["kind"] == "tool_call" else "auto"
                ),
                "parallel_tool_calls": False,
                "temperature": 0.0,
                "max_tokens": 400,
            }
            t0 = time.perf_counter()
            resp = _post_with_retry(
                client, f"{base_url.rstrip('/')}/chat/completions", body, headers
            )
            resp.raise_for_status()
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            data = resp.json()
            message = data["choices"][0]["message"]
            text = _tool_calls_as_text(message) or (message.get("content") or "")
            result = score_row(row, _extract(text))
            usage = data.get("usage") or {}
            result.prompt_tokens = usage.get("prompt_tokens")
            result.completion_tokens = usage.get("completion_tokens")
            result.elapsed_ms = elapsed_ms
            results.append(result)
            print(
                f"  [{len(results)}/{len(rows)}] {row['seed_key']:<26} {elapsed_ms / 1000:5.1f}s",
                flush=True,
            )
    return results


def run_ollama_raw(
    dataset: Path,
    model: str,
    base_url: str = "http://localhost:11434",
    limit: int | None = None,
    temperature: float = 0.1,
    kinds: set[str] | None = None,
) -> list[RowResult]:
    """Score rendered rows against Ollama's raw generation endpoint.

    Ollama is what most installs run locally, but its OpenAI-compatible
    ``/v1/completions`` runs the prompt through its own template and then appends
    a synthesised tool response after the call — not a completion host.
    ``raw: true`` on ``/api/generate`` is the honest one: the bytes go in, the
    text comes back, and the parser decides what it was.
    """
    import httpx

    rows = _select_rows(dataset, kinds, limit, rendered=True)
    results: list[RowResult] = []
    with httpx.Client(timeout=600) as client:
        for row in rows:
            body = {
                "model": model,
                "prompt": row["prompt"],
                "raw": True,
                "stream": False,
                "options": {"temperature": temperature, "num_predict": 400, "stop": ["<|end|>"]},
            }
            t0 = time.perf_counter()
            resp = client.post(f"{base_url.rstrip('/')}/api/generate", json=body)
            resp.raise_for_status()
            text = resp.json().get("response", "")
            results.append(score_row(row, _extract(text)))
            print(f"  [{len(results)}/{len(rows)}] {row['seed_key']:<26} {time.perf_counter() - t0:5.1f}s", flush=True)
    return results


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    ap.add_argument("--model", help="run a live eval against this model")
    ap.add_argument(
        "--provider",
        choices=("completions", "ollama", "ollama-raw", "openai"),
        default="completions",
        # The default is the runtime the product serves. It used to be `ollama`,
        # which is how a stock model came out at 50.0 here and 37.5 on the host
        # the worker actually runs on — a default that measures a different
        # runtime is a default that moves the release bar (R29).
        help="a raw completions host — the worker's real runtime and the default; "
        "`openai` is the same worker on vLLM's native chat endpoint; "
        "`ollama` (/api/chat, prompt-era rows) and `ollama-raw` (/api/generate) are "
        "kept as comparison rigs only, since Ollama is not a worker host",
    )
    # Resolved after parsing, from the provider: the two rigs live on different
    # ports and an unset --base-url silently pointing at the other one is a
    # whole eval spent talking to nothing.
    ap.add_argument("--base-url", default=None)
    ap.add_argument(
        "--api-key",
        default="",
        help="bearer key for --provider openai (vLLM's --api-key, if it has one)",
    )
    ap.add_argument(
        "--required",
        action="store_true",
        help="--provider openai only: send tool_choice=required on tool_call rows "
        "(the constrained arm); prose rows stay on auto",
    )
    ap.add_argument(
        "--grammar",
        action="store_true",
        help="constrain sampling with the GBNF grammar (completions provider only). "
        "Run with and without to separate shape failures from choice failures.",
    )
    ap.add_argument("--limit", type=int)
    ap.add_argument(
        "--kinds",
        help="comma-separated behaviours to score, e.g. tool_call,tool_result",
    )
    ap.add_argument("--out", type=Path, help="write predictions JSONL for inspection")
    args = ap.parse_args()
    kinds = {k.strip() for k in args.kinds.split(",") if k.strip()} if args.kinds else None

    if not args.model:
        rows = [json.loads(line) for line in args.dataset.read_text(encoding="utf-8").splitlines() if line.strip()]
        print(format_report([], meta={"dataset": str(args.dataset), "rows": len(rows),
                                      "kinds": sorted({r['kind'] for r in rows})}))
        print("\nPass --model <name> to score a live model.")
        return

    if args.base_url is None:
        if args.provider == "completions":
            args.base_url = "http://127.0.0.1:8899/v1"
        elif args.provider == "openai":
            args.base_url = "http://127.0.0.1:8000/v1"
        else:
            args.base_url = "http://localhost:11434"
    if args.grammar and args.provider != "completions":
        ap.error("--grammar only applies to --provider completions (the worker's real runtime)")
    arm = " + grammar" if args.grammar else ""
    print(f"Evaluating {args.model} via {args.base_url} ({args.provider}{arm})\n")
    if args.provider == "completions":
        results = run_completions(
            args.dataset, args.model, args.base_url, args.limit, kinds=kinds, grammar=args.grammar
        )
    elif args.provider == "openai":
        results = run_openai(
            args.dataset,
            args.model,
            args.base_url,
            args.api_key,
            args.limit,
            kinds=kinds,
            required=args.required,
        )
    elif args.provider == "ollama-raw":
        results = run_ollama_raw(args.dataset, args.model, args.base_url, args.limit, kinds=kinds)
    else:
        results = run_ollama(args.dataset, args.model, args.base_url, args.limit, kinds=kinds)
    print()
    print(format_report(results, meta={"model": args.model, "rows": len(results)}))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", encoding="utf-8") as f:
            for r in results:
                f.write(json.dumps(r.__dict__, ensure_ascii=False) + "\n")
        print(f"\n  predictions -> {args.out}")


if __name__ == "__main__":
    main()
