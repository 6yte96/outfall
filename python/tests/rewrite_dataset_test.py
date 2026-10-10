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

from rewrite_dataset import build, evaluate  # noqa: E402
from rewrite_dataset.autonomy import ACT, ASK, CLARIFY  # noqa: E402
from rewrite_dataset.seeds import ALL, TEST, TRAIN  # noqa: E402


def _all_seed_keys() -> set[str]:
    return (
        {s.key for s in ALL}
        | {s.key for s in ASK}
        | {s.key for s in CLARIFY}
        | {s.key for s in ACT}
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
    """Five behaviours, and all of them have to be present.

    `ask` and `act` are what make the worker autonomous: it reaches for a
    procedure when it is stuck, and it acts locally without being told. A dataset
    with only the original three teaches a worker that waits to be directed.
    """
    kinds = {e.kind for e in build.generate()}
    assert kinds == {"local", "delegate", "identity", "ask", "act"}, kinds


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
    train_keys = {s.key for s in TRAIN}
    test_keys = {s.key for s in TEST} | {
        s.key for s in ASK + CLARIFY + ACT if s.split == "test"
    }
    assert train_keys.isdisjoint(test_keys)
    ex = build.generate()
    assert any(e.split == "test" for e in ex)
    assert any(e.split == "train" for e in ex)
    for e in ex:
        expected = "test" if e.seed_key in test_keys else "train"
        assert e.split == expected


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
    and the newline survived into the label.
    """
    for e in build.generate():
        assert "\n" not in e.target, f"{e.seed_key}: newline in target"
        for m in e.messages:
            if m["role"] == "system":
                continue  # the system prompt is intentionally multi-line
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
