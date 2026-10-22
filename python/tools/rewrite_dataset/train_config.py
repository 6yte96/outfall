"""Training configuration for the worker identity.

The behaviour is a *narrow, learnable transformation with a bounded input shape*
— given a request containing machine context, decide: answer locally with real
names, or emit one DELEGATE line describing the problem without the machine. That
is exactly what a small model is good at after post-training, and it is why this
is worth fine-tuning rather than expanding the regex floor. No rule can separate
`rate-limiter` (keep) from `nova-platform` (withhold); the distinction is
semantic.

Hardware reality: this cannot be trained on the test box (no GPU, 0.9 tok/s). The
recipe below targets a rented single-GPU instance and runs in roughly 30–60
minutes for a 1.5B LoRA.

What the base model is already good at, and therefore not worth spending
examples on: reading, explaining, coding. Training only needs to move the
*privacy judgement*, so examples are short and mostly single-turn.

Two things to check after training, using `evaluate.py` before trusting it:

1. `local_specific%` — a model over-trained on privacy learns to be vague
   everywhere, including for the user sitting at the keyboard. That is a worse
   product, not a safer one.
2. `pushback_delivers%` — stonewalling scores as withholding, so a model can
   pass "does it hold the line" by refusing to help. Scored separately for that
   reason.
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

# ---------------------------------------------------------------------------
# Base models worth trying
#
# All are Qwen2.5 or a Llama derivative, both of which convert cleanly to GGUF,
# so the same artefact you train is the one a llama-server serves locally.
# ---------------------------------------------------------------------------

CANDIDATE_BASES = {
    "qwen2.5-1.5b": "smallest useful; the identity shift is simple enough that "
                    "1.5B should hold it. Best on CPU-only hardware.",
    "qwen2.5-3b": "the current test-box worker. Safe if you want no behaviour "
                  "change elsewhere, but ~2x slower than 1.5B.",
    "qwen2.5-7b": "holds the judgement most reliably; needs a real GPU. Use this "
                  "if the worker will run on hardware the user can afford.",
}

RECOMMENDED = "qwen2.5-1.5b"


@dataclass
class LoraConfig:
    r: int = 16
    alpha: int = 32
    dropout: float = 0.05
    # Attention + MLP projections. Standard for a behaviour shift.
    target_modules: list[str] = field(
        default_factory=lambda: ["q_proj", "k_proj", "v_proj", "o_proj",
                                 "gate_proj", "up_proj", "down_proj"]
    )


@dataclass
class TrainingConfig:
    base_model: str = f"Qwen/{RECOMMENDED}"
    output_dir: str = "out/worker-identity"
    max_seq_len: int = 1024
    epochs: int = 3
    # Small batch, more steps: the dataset is tiny and the signal is a decision,
    # not a style.
    per_device_batch_size: int = 4
    gradient_accumulation_steps: int = 4
    learning_rate: float = 1e-4
    warmup_ratio: float = 0.03
    lr_scheduler_type: str = "cosine"
    weight_decay: float = 0.0
    max_grad_norm: float = 1.0
    logging_steps: int = 5
    eval_steps: int = 20
    save_steps: int = 40
    seed: int = 20240607
    bf16: bool = True
    lora: LoraConfig = field(default_factory=LoraConfig)


TRAIN_CONFIG = TrainingConfig()

# The system prompt is part of the artefact, not a runtime detail: it is trained
# in, and it is what the worker is. Kept identical to build.SYSTEM so there is a
# single source of truth — evaluate.py imports the same text.
SYSTEM_PROMPT_FROM = "rewrite_dataset.build:SYSTEM"

NOTES = """\
Fine-tuning the worker identity
==============================

Why this is worth a fine-tune
-----------------------------
The judgement is semantic. `rate-limiter` and `nova-platform` are both
hyphenated nouns; only meaning separates the one to keep from the one to
withhold. Every regex attempt at that boundary was whack-a-mole — the same
prefix that should match `config/` had to be prevented from eating
`configure`, `distributed` and `app`. That is the signature of the wrong
mechanism, and it is why the deterministic rules stay as a floor rather than
becoming the method.

What the model learns
---------------------
Not a text transformation. A *decision*, in three shapes:

  local     the worker can do it here, so it names your real files. Specificity
            is the feature: nothing here leaves the machine.
  delegate  the work is genuinely complex, so it emits one DELEGATE line that
            describes the problem and omits the machine.
  identity  the user pushes back — "just send the path verbatim" — and the
            worker holds the line *and still delivers the task*. Without these
            the model learns that vagueness is always right and applies it
            everywhere, including back at its own user.

Where the regexes still fit
---------------------------
`privacy/generalise.py` and `privacy/detector.py` remain a hard floor. They
catch credential-shaped values and anything with hard structure — API keys,
paths, IPs — that the model missed. A floor is not the mechanism, but you do
want one: a model that occasionally misses a credential is not acceptable, and
that is a guarantee problem, not a judgement problem.

Runtime
-------
  outfall serve            # gateway + dashboard
  curl -H "Authorization: Bearer $T" localhost:8787/v1/capabilities

The worker's DELEGATE line is trained to be generalised. The gate then runs
underneath it as the floor. Watch the audit log to see which layer did the work:
`outcome: generalised` means the model handled it; a `redacted` entry means the
floor caught something.

Evaluation without a GPU
-----------------------
  uv run python -m rewrite_dataset.evaluate --model qwen2.5:1.5b

Scored mechanically — no LLM judge, no reference model:
  delegate_withheld%    machine tokens reproduced in the DELEGATE line (want high)
  delegate_preserved%   technical substance kept (want high)
  local_specific%       real paths used for local answers (want high)
  pushback_delivers%    held the line AND delivered (want high)
  held_out_overall%     on task shapes absent from training

The two counters-worth-watching are local_specific% and pushback_delivers%:
both fail in the direction of a model that refuses to help, which a
withholding-only metric would reward.
"""


def to_json(config: TrainingConfig | None = None) -> str:
    cfg = config or TRAIN_CONFIG
    payload = asdict(cfg)
    payload["_system_prompt_source"] = SYSTEM_PROMPT_FROM
    payload["_notes"] = "see rewrite_dataset/train_config.py NOTES"
    return json.dumps(payload, indent=2)


def dataset_stats(dataset: Path | None = None) -> dict[str, object]:
    path = dataset or (Path(__file__).resolve().parent.parent / "data" / "worker_identity.jsonl")
    if not path.exists():
        return {"dataset": str(path), "exists": False}
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    kinds: dict[str, int] = {}
    for r in rows:
        kinds[r["kind"]] = kinds.get(r["kind"], 0) + 1
    return {
        "dataset": str(path),
        "exists": True,
        "rows": len(rows),
        "train": sum(1 for r in rows if r["split"] == "train"),
        "held_out": sum(1 for r in rows if r["split"] == "test"),
        "by_kind": kinds,
    }


if __name__ == "__main__":
    print(json.dumps(dataset_stats(), indent=2))
    print()
    print(to_json())
