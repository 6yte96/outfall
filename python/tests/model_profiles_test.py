"""Remote model profiles: router-side fit ordering, with no prompt tokens."""

from __future__ import annotations

from outfall.providers.model_profiles import profile_for, rank_models, score_model


def test_unknown_model_scores_zero_and_keeps_configured_order() -> None:
    assert score_model("not/a-model", "fix this code") == 0
    models = ["unknown/a", "unknown/b", "unknown/c"]
    assert rank_models(models, "anything at all") == models


def test_a_code_task_prefers_the_code_model() -> None:
    ranked = rank_models(
        ["nvidia/nemotron-3.5-super-vl:free", "cohere/north-mini-code:free"],
        "fix this TypeScript component and its tests",
    )
    assert ranked[0] == "cohere/north-mini-code:free"


def test_a_writing_task_prefers_the_writing_model() -> None:
    ranked = rank_models(
        ["cohere/north-mini-code:free", "meta-llama/llama-3.3-70b-instruct"],
        "write a product article for the front page",
    )
    assert ranked[0] == "meta-llama/llama-3.3-70b-instruct"


def test_a_profile_is_two_short_lists() -> None:
    profile = profile_for("cohere/north-mini-code:free")
    assert profile is not None
    assert "cod" in profile.strengths
    assert set(profile.to_dict()) == {"strengths", "weaknesses"}
