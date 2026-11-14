"""What each remote model is good at, for choosing one — router-side only.

Two short lists per model: `strengths` and `weaknesses`. The router scores a task
string against them to order a delegation chain; nothing here is added to a
prompt, so a profile costs zero context tokens.

These are hand-written judgements, not benchmark claims. Unknown models score
zero, and equal scores keep the configured order.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelProfile:
    strengths: tuple[str, ...]
    weaknesses: tuple[str, ...]

    def to_dict(self) -> dict[str, list[str]]:
        return {"strengths": list(self.strengths), "weaknesses": list(self.weaknesses)}


#: Lowercase model id -> profile. Keys are matched exactly.
PROFILES: dict[str, ModelProfile] = {
    "nvidia/nemotron-3.5-super-vl:free": ModelProfile(
        strengths=("reason", "analys", "vision", "long context", "research"),
        weaknesses=("3d", "design", "latency"),
    ),
    "nvidia/nemotron-3-ultra-550b-a55b:free": ModelProfile(
        strengths=("reason", "analys", "planning", "long context"),
        weaknesses=("3d", "design", "latency"),
    ),
    "cohere/north-mini-code:free": ModelProfile(
        strengths=("cod", "refactor", "test", "typescript", "python"),
        weaknesses=("prose", "design", "3d"),
    ),
    "liquid/lfm-3-1.7b:free": ModelProfile(
        strengths=("short", "classif", "latency"),
        weaknesses=("cod", "long context", "3d", "design"),
    ),
    "openai/gpt-4o-mini": ModelProfile(
        strengths=("cod", "structured", "tools", "general"),
        weaknesses=("deep reason", "very long context"),
    ),
    "anthropic/claude-sonnet-4": ModelProfile(
        strengths=("writ", "cod", "design", "long context", "instruction"),
        weaknesses=("cheap",),
    ),
    "meta-llama/llama-3.3-70b-instruct": ModelProfile(
        strengths=("writ", "general", "multilingual"),
        weaknesses=("precise cod", "tools"),
    ),
    "deepseek/deepseek-chat": ModelProfile(
        strengths=("cod", "math", "reason"),
        weaknesses=("vision", "design"),
    ),
}


def profile_for(model: str) -> ModelProfile | None:
    return PROFILES.get(model.strip().lower())


def score_model(model: str, task: str) -> int:
    """How well a model fits a task: strengths minus weaknesses, by substring.

    Deliberately crude. It only has to break ties between configured models, so
    an unknown model (0) is not penalised and the configured order still wins.
    """
    profile = profile_for(model)
    if profile is None:
        return 0
    text = task.lower()
    return sum(1 for s in profile.strengths if s in text) - sum(
        1 for w in profile.weaknesses if w in text
    )


def rank_models(models: list[str], task: str) -> list[str]:
    """Models ordered by fit for `task`; ties keep their configured order."""
    return [model for _, model in sorted(enumerate(models), key=lambda p: (-score_model(p[1], task), p[0]))]


__all__ = ["ModelProfile", "PROFILES", "profile_for", "rank_models", "score_model"]
