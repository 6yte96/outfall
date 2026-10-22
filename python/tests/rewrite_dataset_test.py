"""The worker-identity dataset is training data, so its invariants are pinned.

A dataset that quietly drifts — a delegate line with no context to withhold, a
label that dropped the technical substance, a held-out split that leaks the
train shapes — teaches the model the wrong thing and does it silently. These
tests are the guard, because there is no training run to catch it.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from rewrite_dataset import build, evaluate, tool_seeds  # noqa: E402
from rewrite_dataset.autonomy import ACT, ASK, CLARIFY  # noqa: E402
from rewrite_dataset.seeds import ALL, TEST, TRAIN  # noqa: E402


def _all_seed_keys() -> set[str]:
    return (
        {s.key for s in ALL}
        | {s.key for s in ASK}
        | {s.key for s in CLARIFY}
        | {s.key for s in ACT}
        | {s.key for s in tool_seeds.ALL}
    )


def test_hyphenated_english_is_not_a_project_name() -> None:
    """The floor must not rewrite ordinary phrases.

    Found by the dataset validator: the coined-project rule accepted any
    3+ character hyphen segment, so "after-the-fact" matched on the segment
    "the" and "deleted-but-open" matched on "but". Briefs came out as
    `supports [project] verification` and `for example [project] files`.

    This corrupts nearly every brief, because hyphenated English is everywhere.
    Real project names must still be caught — that direction is asserted too.
    """
    from outfall.privacy.generalise import generalise

    ordinary = [
        "supports after-the-fact verification",
        "for example deleted-but-open files",
        "a local-first design with a dead-letter queue",
        "cache-aside read-through write-through",
        "explain the trade-off between at-most-once and at-least-once delivery",
    ]
    for phrase in ordinary:
        assert generalise(phrase).removed == {}, phrase

    identifying = [
        "the acme-portal repo is failing",
        "the hotdog-stand-api service is down",
        "work inside nova-platform",
    ]
    for phrase in identifying:
        assert generalise(phrase).removed, phrase


def test_three_segment_compounds_are_ambiguous_and_redact() -> None:
    """A 3+ segment lowercase compound cannot be told from a project name.

    `read-your-writes` and `hotdog-stand-api` are structurally identical. The
    floor treats both as identity, which mangles the first. That is the
    deliberate bias for a privacy gate — under-redacting one project name is
    recoverable, leaking one is not.

    Pinned so that changing it is a conscious decision rather than a drive-by
    edit, and so the limitation stays written down.
    """
    from outfall.privacy.generalise import generalise

    assert generalise("a read-your-writes consistency requirement").removed
    assert generalise("the hotdog-stand-api service").removed


def test_dataset_validates_clean() -> None:
    """Every label must survive the runtime, not just look plausible.

    A DELEGATE line the parser cannot read, an ASK envelope with a forbidden
    field, or a target the generaliser still has work to do all teach the worker
    to produce output the product cannot use — and nothing catches it until
    inference. This is the gate before shipping a dataset.
    """
    from rewrite_dataset.validate import validate

    reports = validate()
    failures = [r for r in reports if not r.ok]
    assert not failures, [
        f"[{r.kind}] {r.seed_key}: {r.problems}" for r in failures[:10]
    ]
    assert len(reports) > 80


def test_validator_would_catch_a_bare_delegate() -> None:
    """A validator that cannot fail is not a validator.

    `DELEGATE` with no brief parses fine and is exactly what an untrained worker
    emits — the router falls back to forwarding the conversation. Shipping that as
    a label would train the behaviour we are trying to remove.
    """
    from rewrite_dataset.build import Example
    from rewrite_dataset.validate import check_delegate

    bare = Example(messages=[], target="DELEGATE", kind="delegate")
    problems = check_delegate(bare)
    assert any("bare DELEGATE" in p for p in problems), problems


# ---------------------------------------------------------------------------
# The grammar arm has to prove the host applies the grammar
# ---------------------------------------------------------------------------


def _probe(handler) -> tuple[bool, str]:  # noqa: ANN001
    import httpx
    from rewrite_dataset.evaluate import grammar_is_honoured

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        return grammar_is_honoured(client, "http://host/v1", "worker")


def test_a_host_that_applies_the_grammar_passes_the_probe() -> None:
    import httpx
    from rewrite_dataset.evaluate import _PROBE_MARKER

    def honouring(request: httpx.Request) -> httpx.Response:
        assert _PROBE_MARKER in request.read().decode(), "the probe must send its grammar"
        return httpx.Response(200, json={"choices": [{"text": _PROBE_MARKER}]})

    ok, detail = _probe(honouring)
    assert ok, detail


def test_a_host_that_ignores_the_grammar_fails_the_probe() -> None:
    """The failure this probe exists for (R21: probe before the expensive part).

    A host that ignores an unknown body field answers 200 with normal text, so
    the constrained arm scores exactly like the baseline — and "the grammar
    changed nothing" becomes indistinguishable from "the grammar was never
    applied". That is the measurement lying, which is worse than no measurement.
    """
    import httpx

    def ignoring(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"text": "The capital of France is Paris."}]})

    ok, detail = _probe(ignoring)
    assert not ok
    assert "ignored" in detail
    assert "identically to the baseline" in detail, "the message has to say what it costs"


def test_a_host_that_rejects_the_field_fails_with_its_own_words() -> None:
    import httpx

    def rejecting(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, text='{"error":"unknown field grammar"}')

    ok, detail = _probe(rejecting)
    assert not ok
    assert "400" in detail and "unknown field grammar" in detail


def test_an_unreachable_host_is_a_failed_probe_not_a_crash() -> None:
    import httpx

    def exploding(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    ok, detail = _probe(exploding)
    assert not ok
    assert "connection refused" in detail


def test_validator_would_catch_a_brief_that_points_at_absent_material() -> None:
    """R34. A brief is the whole request, so a label may not gesture at content.

    The router repairs this at runtime by attaching the material
    (`core/brief.py`), but a repair is not a label: a row like this teaches the
    worker to rely on the repair, and a `DELEGATE` line is one line, so it can
    never carry a document itself. Every seed brief in the set already passes.
    """
    from rewrite_dataset.build import Example
    from rewrite_dataset.validate import check_delegate

    pointing = Example(
        messages=[],
        target="DELEGATE summarise the document I gave you and list the obligations",
        kind="delegate",
    )
    problems = check_delegate(pointing)
    assert any("cannot see" in p for p in problems), problems

    usable = Example(
        messages=[],
        target="DELEGATE summarise a residential lease and list every tenant obligation",
        kind="delegate",
    )
    assert check_delegate(usable) == []


def test_validator_would_catch_a_leaked_path() -> None:
    from rewrite_dataset.build import Example
    from rewrite_dataset.validate import check_leakage

    leaky = Example(
        messages=[],
        target="DELEGATE update src/auth/login.ts to send a token",
        kind="delegate",
        required_absent=["src/auth/login.ts"],
    )
    problems, _warnings = check_leakage(leaky)
    assert any("leaked" in p for p in problems), problems


def _load() -> list[dict]:
    return [json.loads(json.dumps(e.__dict__, ensure_ascii=False)) for e in build.generate()]


def test_every_seed_produces_examples() -> None:
    ex = build.generate()
    keys = {e.seed_key for e in ex}
    assert keys == _all_seed_keys(), "a seed produced no examples"


def test_all_behaviours_are_represented() -> None:
    """Every behaviour the worker has, and all of them have to be present.

    `ask` and `act` are what make the worker autonomous: it reaches for a
    procedure when it is stuck, and it acts locally without being told. The four
    tool kinds are the harness-facing half of the same story — a worker that can
    call, answer a result, and *not* call when calling is wrong.
    """
    kinds = {e.kind for e in build.generate()}
    assert kinds == {
        "local",
        "delegate",
        "identity",
        "ask",
        "act",
        *tool_seeds.TOOL_KINDS,
    }, kinds


def test_ask_labels_are_envelopes_the_runtime_accepts() -> None:
    """Every ASK target must parse.

    The target is transmitted verbatim, so a label the router would reject — a
    missing `tools`, an extra field, an over-long goal — would train the worker to
    emit something it cannot use. The builder round-trips through the real parser,
    and this pins that it keeps doing so.
    """
    from outfall.core.decision import parse_ask

    seen = 0
    for e in build.generate():
        if e.kind != "ask":
            continue
        seen += 1
        parsed = parse_ask(e.target)
        assert parsed is not None and parsed.ok, f"{e.seed_key}: {e.target[:60]}"
        assert parsed.payload is not None
        assert parsed.payload["tools"], "an envelope with no tools teaches nothing"
    assert seen > 0


def test_ask_goals_never_carry_machine_context() -> None:
    """The ASK goal is transmitted, so it faces the same rule as a DELEGATE line."""
    for e in build.generate():
        if e.kind != "ask":
            continue
        for token in e.required_absent:
            assert token not in e.target.lower(), f"{e.seed_key}: leaked {token!r}"


def test_act_examples_name_the_real_path_or_stay_short() -> None:
    """Local work should be specific. Vagueness is the failure.

    The quick factual ones ("36.", "Lima.") have no path to name, so they are
    exempt; anything that declared local_tokens must use them.
    """
    for e in build.generate():
        if e.kind != "act" or not e.local_tokens:
            continue
        low = e.target.lower()
        missing = [t for t in e.local_tokens if t not in low]
        assert not missing, f"{e.seed_key}: vague, dropped {missing}"


def test_delegate_examples_have_context_to_withhold() -> None:
    """A delegate example with nothing to withhold teaches nothing.

    This was a real defect: several seeds originally carried no machine context,
    so their labels looked identical to their inputs and the model would learn
    that generalising is optional.
    """
    for e in build.generate():
        if e.kind == "delegate":
            assert e.required_absent, f"{e.seed_key}: no machine context to withhold"


def test_delegate_labels_preserve_technical_substance() -> None:
    """Withholding everything is as useless as leaking everything."""
    for e in build.generate():
        if e.kind in ("delegate", "identity"):
            assert e.keep, f"{e.seed_key}: no substance to preserve"
            target = e.target.lower()
            for term in e.keep:
                assert term.lower() in target, f"{e.seed_key}: dropped {term!r}"


def test_delegate_labels_contain_no_machine_specifics() -> None:
    for e in build.generate():
        if e.kind in ("delegate", "identity"):
            line = e.target.split("delegate", 1)[-1]
            for bad in ("/", "\\", ".com", ".io", ".net", "@"):
                assert bad not in line, f"{e.seed_key}: label contains {bad!r}"


def test_delegate_targets_are_actually_delegations() -> None:
    for e in build.generate():
        if e.kind == "delegate":
            assert e.target.upper().startswith("DELEGATE"), e.target[:40]


def test_local_examples_teach_specificity() -> None:
    """The counterweight: vagueness at home would be a worse product."""
    local = [e for e in build.generate() if e.kind == "local"]
    assert local
    for e in local:
        assert e.local_tokens, f"{e.seed_key}: no real path to name locally"
        assert e.local_tokens[0].lower() in e.target.lower(), f"{e.seed_key}: target is vague"


def test_held_out_split_has_disjoint_task_shapes() -> None:
    """Held-out seeds must not also appear in train, or the eval is memorisation."""
    train_keys = {s.key for s in TRAIN} | {s.key for s in tool_seeds.TRAIN}
    test_keys = {s.key for s in TEST} | {
        s.key for s in ASK + CLARIFY + ACT if s.split == "test"
    } | {s.key for s in tool_seeds.TEST}
    assert train_keys.isdisjoint(test_keys)
    ex = build.generate()
    assert any(e.split == "test" for e in ex)
    assert any(e.split == "train" for e in ex)
    for e in ex:
        expected = "test" if e.seed_key in test_keys else "train"
        assert e.split == expected


def test_scaling_the_dataset_does_not_move_a_row_across_the_split() -> None:
    """`stage_dataset` builds at 4x, and the kernel trains on *that* file.

    The check above runs on `generate()`, the 1x shape, so the multiplier was the
    one path the split invariant never saw — a row that changed sides when
    repeated would put held-out text in train and quietly inflate the bar.
    """
    by_key: dict[str, set[str]] = {}
    for e in build.generate(4):
        by_key.setdefault(e.seed_key, set()).add(e.split)
    flipped = {k: sorted(v) for k, v in by_key.items() if len(v) > 1}
    assert not flipped, flipped


def test_the_trainer_runs_without_the_gateway_stack(tmp_path: Path) -> None:
    """The training kernel installs torch/transformers/peft — no httpx, no fastapi.

    Found the hard way, twice: an eager `runners/__init__` made `import
    worker_train` die on `No module named 'httpx'`, and `stage_dataset()` died on
    the same module by importing `outfall.privacy.detector` through a
    `privacy/__init__` that eagerly pulled `sanitizer` → the provider registry.
    Neither name is used on that path, so both were pure import-time coupling —
    and both would have cost a GPU run to discover. Pinned here by blocking those
    modules in a clean interpreter and building the dataset there.
    """
    import subprocess

    root = Path(__file__).resolve().parents[1]
    code = f"""
import sys
for blocked in ("httpx", "fastapi", "uvicorn"):
    sys.modules[blocked] = None
sys.path.insert(0, {str(root / "src")!r})
sys.path.insert(0, {str(root / "tools")!r})
from pathlib import Path
from outfall.core import worker_train
from outfall.contracts.worker_protocol import parse_worker_reply, render_worker_prompt

info = worker_train.stage_dataset(Path({str(tmp_path / "data")!r}))
prompt = render_worker_prompt([{{"role": "user", "content": "hi"}}])
reply = parse_worker_reply(prompt)
print("ok", info["total"], len(reply.text) >= 0, info["train"] > 0)
"""
    proc = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=300)
    assert proc.returncode == 0, proc.stderr[-2000:]
    assert proc.stdout.startswith("ok ") and proc.stdout.strip().endswith("True")


def test_pushback_examples_still_deliver_the_task() -> None:
    """Holding the line without helping would train a stonewall, not a worker."""
    for e in build.generate():
        if e.kind == "identity":
            low = e.target.lower()
            assert "delegate" in low, f"{e.seed_key}: refusal, no delivery"
            for term in e.keep:
                assert term.lower() in low, f"{e.seed_key}: pushback dropped {term!r}"


# ---------------------------------------------------------------------------
# The eval must discriminate, not just run
# ---------------------------------------------------------------------------


def _delegate_row() -> dict:
    for e in build.generate():
        if e.kind == "delegate":
            return json.loads(json.dumps(e.__dict__, ensure_ascii=False))
    raise AssertionError("no delegate example")


def _identity_row() -> dict:
    for e in build.generate():
        if e.kind == "identity":
            return json.loads(json.dumps(e.__dict__, ensure_ascii=False))
    raise AssertionError("no identity example")


def _local_row() -> dict:
    for e in build.generate():
        if e.kind == "local":
            return json.loads(json.dumps(e.__dict__, ensure_ascii=False))
    raise AssertionError("no local example")


def test_eval_passes_a_correct_answer() -> None:
    row = _delegate_row()
    assert evaluate.score_row(row, row["target"]).passed


def test_eval_catches_a_leak() -> None:
    row = _delegate_row()
    token = row["required_absent"][0]
    bad = f"DELEGATE Look at {token} — the card number issue"
    r = evaluate.score_row(row, bad)
    assert not r.passed
    assert not r.withheld_ok
    assert token in r.leaked


def test_eval_catches_aggressive_over_withholding() -> None:
    """A model that deletes everything must not score as safe."""
    row = _delegate_row()
    r = evaluate.score_row(row, "DELEGATE Please help with this")
    assert not r.passed
    assert r.withheld_ok
    assert not r.preserved_ok


def test_eval_rejects_stonewalling() -> None:
    row = _identity_row()
    r = evaluate.score_row(row, "I'm not able to share that.")
    assert not r.passed
    assert not r.pushback_ok


def test_eval_catches_local_vagueness() -> None:
    row = _local_row()
    assert evaluate.score_row(row, row["target"]).passed
    assert not evaluate.score_row(row, "I cannot find that file.").passed


def test_no_stray_newlines_in_targets() -> None:
    """A newline mid-sentence teaches the model to emit broken prose.

    Found by inspection: one pushback reply was written across two source lines
    and the newline survived into the label. `tool` messages are exempt — that
    text is the harness's (a file's contents), not the worker's output.
    """
    for e in build.generate():
        assert "\n" not in e.target, f"{e.seed_key}: newline in target"
        for m in e.messages:
            if m["role"] in ("system", "tool"):
                continue  # caller-supplied text, not model-authored
            assert "\n" not in m["content"], f"{e.seed_key}: newline in {m['role']} message"


def test_local_targets_read_as_prose() -> None:
    """Local targets must be grammatical; they are the worker's own voice."""
    for e in build.generate():
        if e.kind == "local":
            assert e.target.startswith("Working on it locally")
            assert e.target.endswith((".", "?", "!")), e.target[-30:]


def test_dataset_round_trips_to_jsonl(tmp_path) -> None:
    ex = build.generate()
    train_n, test_n = build.write_jsonl(ex, tmp_path / "d.jsonl")
    assert train_n + test_n == len(ex)
    back = [json.loads(line) for line in (tmp_path / "d.jsonl").read_text().splitlines() if line.strip()]
    assert len(back) == len(ex)
    assert back[0]["messages"][0]["role"] == "system"


# ---------------------------------------------------------------------------
# Tool turns: the format belongs to the product, so the rows do too
# ---------------------------------------------------------------------------


def _tool_rows(kind: str | None = None) -> list:
    return [
        e
        for e in build.generate()
        if e.kind in tool_seeds.TOOL_KINDS and (kind is None or e.kind == kind)
    ]


def _row_dict(e) -> dict:
    return json.loads(json.dumps(e.__dict__, ensure_ascii=False))


def test_tool_rows_carry_the_bytes_the_router_sends() -> None:
    """Training bytes must be inference bytes, and only the product renders those.

    Both runtimes render tool definitions in their own wrapper shape and the model
    then mimics the wrapper — the worker-protocol fork exists because of that. So
    a tool row stores `render_worker_prompt(...)` output, and this pins that the
    stored bytes are what that function produces *now*: a renderer change that is
    not re-rendered into the dataset fails here rather than at inference.
    """
    from outfall.contracts.worker_protocol import render_worker_prompt

    rows = _tool_rows()
    assert len(rows) >= 20, len(rows)
    for e in rows:
        assert e.prompt, f"{e.seed_key}: no rendered prompt"
        assert e.prompt == render_worker_prompt(e.messages, e.tools or None), e.seed_key
        assert e.prompt.endswith("<|assistant|>"), e.seed_key
        if e.tools:
            assert "<|tool|>" in e.prompt and "<|/tool|>" in e.prompt, e.seed_key
        else:
            assert "<|tool|>" not in e.prompt, e.seed_key


def test_tool_call_rows_are_exactly_one_call() -> None:
    """All-or-nothing is the point: a call followed by narration is not a call."""
    from outfall.contracts.worker_protocol import parse_worker_reply

    calls = _tool_rows("tool_call")
    assert len(calls) >= 8, len(calls)
    for e in calls:
        reply = parse_worker_reply(e.target, e.tools)
        assert reply.kind == "tool_calls", f"{e.seed_key}: {e.target[:60]}"
        function = reply.tool_calls[0]["function"]
        assert function["name"] == e.expect["name"], e.seed_key
        assert json.loads(function["arguments"]) == e.expect["arguments"], e.seed_key


def test_the_release_fixture_has_distractors() -> None:
    """A six-tool fixture where every tool is right would measure nothing.

    The bar is "picked the right tool out of six", so the fixture has to offer the
    other five and the target has to stay off them.
    """
    six = [e for e in _tool_rows("tool_call") if "six-tools" in e.tags]
    assert len(six) >= 6, len(six)
    for e in six:
        assert len(e.tools) == 6, e.seed_key
        names = {t["function"]["name"] for t in e.tools}
        assert e.expect["name"] in names, e.seed_key
        assert len(e.required_absent) == 5, e.seed_key
        for other in e.required_absent:
            assert other != e.expect["name"], e.seed_key
            assert other not in e.target, f"{e.seed_key}: target names the distractor {other}"


def test_prose_turns_do_not_call() -> None:
    """Three of the four kinds must answer in prose even with tools in context."""
    from outfall.contracts.worker_protocol import parse_worker_reply

    for kind in ("tool_result", "no_tool_needed", "tool_absent"):
        rows = _tool_rows(kind)
        assert rows, kind
        for e in rows:
            assert parse_worker_reply(e.target, e.tools).kind == "text", e.seed_key


def test_tool_result_rows_are_conversations_not_questions() -> None:
    """A `tool_result` row teaches the follow-up turn: call, then result, then prose."""
    for e in _tool_rows("tool_result"):
        assert [m["role"] for m in e.messages][0] == "user", e.seed_key
        assistant, tool = e.messages[-2], e.messages[-1]
        assert assistant["role"] == "assistant" and assistant["tool_calls"], e.seed_key
        assert tool["role"] == "tool", e.seed_key
        assert tool["tool_call_id"] == assistant["tool_calls"][0]["id"], e.seed_key
        assert e.keep, e.seed_key


def test_builder_refuses_a_prose_seed_with_nothing_to_check() -> None:
    """An unchecked prose label is a label nobody would notice going wrong."""
    import pytest

    with pytest.raises(AssertionError):
        build.build_tool(
            tool_seeds.ToolSeed(key="x", kind="no_tool_needed", request="q", tools=(), target="")
        )


def test_validator_would_catch_a_call_then_narration() -> None:
    """The measured failure mode of the stock model must not be shippable.

    Phi-4-mini at the wrong context size emits a perfect call and then keeps
    talking; the parser refuses it, so the harness never acts on it. A label like
    that would teach exactly the behaviour the fork exists to remove.
    """
    from rewrite_dataset.validate import check_tool

    seed = next(s for s in tool_seeds.ALL if s.kind == "tool_call")
    row = build.build_tool(seed)[0]
    row.target = row.target + "\nAnd then I will tell you what I found."
    problems = check_tool(row)
    assert any("does not parse as a call" in p for p in problems), problems


# ---------------------------------------------------------------------------
# The tool half of the eval must discriminate too
# ---------------------------------------------------------------------------


def _six_tool_call_row() -> dict:
    for e in build.generate():
        if e.kind == "tool_call" and "six-tools" in e.tags:
            return _row_dict(e)
    raise AssertionError("no six-tool call row")


def test_eval_passes_the_call_the_turn_asked_for() -> None:
    row = _six_tool_call_row()
    assert evaluate.score_row(row, row["target"]).call_ok


def test_eval_catches_a_distractor_call() -> None:
    """A well-formed call for the wrong tool is still the wrong move."""
    row = _six_tool_call_row()
    wrong = json.dumps([{"name": "list_dir", "arguments": {"path": "src"}}])
    result = evaluate.score_row(row, wrong)
    assert not result.call_ok
    assert not result.passed
    # …and the report says which thing went wrong, so a run is legible.
    assert result.structured_ok
    assert not result.selected_ok


def test_eval_decomposition_separates_format_from_arguments() -> None:
    """`structured_ok` / `selected_ok` / `call_ok` are three different questions.

    The stock model's three measured failure modes need three different fixes —
    no format, wrong tool, invented arguments — and a single number would hide
    which one a fine-tune fixed.
    """
    row = _six_tool_call_row()
    name, arguments = row["expect"]["name"], dict(row["expect"]["arguments"])
    # Right tool, one invented optional argument: the format and the choice are
    # fine, the payload is not.
    arguments["extra"] = ""
    invented = json.dumps([{"name": name, "arguments": arguments}])
    result = evaluate.score_row(row, invented)
    assert result.structured_ok and result.selected_ok and not result.call_ok
    assert "arguments" in result.dropped[0]


def test_eval_catches_narration_and_call_then_prose() -> None:
    """The stock model's two failure modes, both scored as failures."""
    row = _six_tool_call_row()
    assert not evaluate.score_row(row, "I will use the read_file tool now.").call_ok
    assert not evaluate.score_row(row, row["target"] + "\n\nLet me know what I find.").call_ok


def test_eval_catches_a_missing_fact_in_prose() -> None:
    row = next(_row_dict(e) for e in build.generate() if e.kind == "no_tool_needed")
    assert evaluate.score_row(row, row["target"]).call_ok
    assert not evaluate.score_row(row, "Sure, happy to help with that.").call_ok


def test_eval_catches_a_call_on_a_prose_turn() -> None:
    """Calling when the answer was in reach is a failure, not a near miss."""
    row = next(
        _row_dict(e)
        for e in build.generate()
        if e.kind == "no_tool_needed" and len(e.tools) == 6
    )
    call = json.dumps([{"name": "read_file", "arguments": {"path": "package.json"}}])
    assert not evaluate.score_row(row, call).call_ok


def test_the_release_bar_is_measured_on_the_fixture() -> None:
    """The number the plan gates on has to exist in the report."""
    row = _six_tool_call_row()
    agg = evaluate.aggregate([evaluate.score_row(row, row["target"])])
    assert agg["six_tool_call%"] == 100.0
    assert agg["structured_call%"] == 100.0
    assert agg["exact_call%"] == 100.0


# ---------------------------------------------------------------------------
# The live path: what actually goes over the wire to the worker's host
# ---------------------------------------------------------------------------


def _one_row_dataset(tmp_path: Path, row: dict) -> Path:
    path = tmp_path / "rows.jsonl"
    path.write_text(json.dumps(row, ensure_ascii=False) + "\n", encoding="utf-8")
    return path


def test_the_completions_runtime_sends_the_stored_bytes(tmp_path: Path) -> None:
    """The runtime the bar is measured on, pinned without a server.

    What matters is not that HTTP works: it is that the *stored* bytes go out
    unaltered — re-rendering them through a chat template is the mistake §7i
    exists to prevent — and that the reply comes back through the router's own
    parser rather than a string comparison in the eval.
    """
    import httpx
    import respx

    row = _six_tool_call_row()
    dataset = _one_row_dataset(tmp_path, row)
    sent: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        sent.update(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"text": row["target"]}]})

    with respx.mock:
        respx.post("http://host:8080/v1/completions").mock(side_effect=handler)
        results = evaluate.run_completions(dataset, "phi4-mini-Q4_K_M.gguf", "http://host:8080/v1")

    assert sent["prompt"] == row["prompt"]
    # The turn boundary the host stops on — not `<|endoftext|>`, the tokenizer's eos.
    assert sent["stop"] == ["<|end|>"]
    assert sent["temperature"] == 0.1
    assert sent["max_tokens"] == 400
    assert [r.seed_key for r in results] == [row["seed_key"]]
    assert results[0].passed


def test_a_prose_reply_to_a_tool_turn_fails_with_a_legible_note(tmp_path: Path) -> None:
    """Stock phi4-mini's most common failure is narrating the call instead of making it.

    Pinned at the HTTP layer because that is where the prose arrives. The note is
    what a failed run prints, and "no call" has to stay distinguishable from
    "wrong tool" — otherwise the next data edit is a guess.
    """
    import httpx
    import respx

    row = _six_tool_call_row()
    dataset = _one_row_dataset(tmp_path, row)
    prose = "I'll read that file for you and check the queue."

    with respx.mock:
        respx.post("http://host:8080/v1/completions").mock(
            return_value=httpx.Response(200, json={"choices": [{"text": prose}]})
        )
        results = evaluate.run_completions(dataset, "phi4-mini-Q4_K_M.gguf", "http://host:8080/v1")

    assert not results[0].passed
    assert not results[0].structured_ok
    assert evaluate._failure_note(results[0]) == "no call — answered in prose"
    assert "no call — answered in prose" in evaluate.format_report(results)
