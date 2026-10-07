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
from rewrite_dataset.seeds import ALL, TEST, TRAIN  # noqa: E402


def _load() -> list[dict]:
    return [json.loads(json.dumps(e.__dict__, ensure_ascii=False)) for e in build.generate()]


def test_every_seed_produces_examples() -> None:
    ex = build.generate()
    assert len(ex) >= len(ALL)
    keys = {e.seed_key for e in ex}
    assert keys == {s.key for s in ALL}, "a seed produced no examples"


def test_all_three_behaviours_are_represented() -> None:
    kinds = {e.kind for e in build.generate()}
    assert kinds == {"local", "delegate", "identity"}, kinds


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
    test_keys = {s.key for s in TEST}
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
