"""Fine-tune the worker — the whole pipeline, one command.

This is the piece that used to be a notebook and a Colab tab. A user should be
able to type `outfall train` and get a worker that writes good briefs, without
knowing what a LoRA is, which base model fits their machine, or how to get from
safetensors to a GGUF a llama-server can serve.

Stages, each skippable:

    plan -> dataset -> train -> eval -> export -> register

Design notes worth knowing before changing anything here:

**Model choice is made from the machine, not from taste.** `plan_model()` reads
the same hardware probe the dashboard uses and picks the largest base that fits,
then says so. A user on a 4GB laptop and a user on a 24GB GPU should not be told
to run the same thing.

**Loss lands only on the assistant turn.** The prompt is masked to -100. TRL's
default (`assistant_only_loss=False`) puts loss on the whole sequence, so the
model learns to continue the *user's* words. Measured: that collapses the model
into repeating the first two characters of the target.

**Gradient checkpointing is enabled by the plan, not by a flag someone remembers to
pass.** It is only safe together with `enable_input_require_grads()`: a checkpointed
*frozen* base otherwise passes no gradient to the earlier LoRA layers. An earlier
version enabled the flag without that call, and the model emitted `DEARAB0000...`
with a falling loss (transformers 5.x). The measured runs that enable both — loss
3.3714 and 3.3830, `never leaks machine 75.0 -> 91.7` — do not repeat it, and
`TrainPlan.gradient_checkpointing` prints which of the two runs this is.

**Generation always passes `pad_token_id`.** Without it the trained model
degenerates even when training and the label mask are both correct.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from outfall.core.errors import SourceCheckoutRequired
from outfall.core.runners import hardware

DEFAULT_BASE = "Qwen/Qwen2.5-1.5B-Instruct"

#: The assistant turn's terminator: what `render_worker_prompt` writes and what
#: the host stops on (`providers/local/completion_host.py::STOP_SEQUENCES`). It is
#: deliberately **not** the tokenizer's `eos_token` — Phi's eos is `<|endoftext|>`
#: (199999) while every chat turn closes with `<|end|>` (200020). Appending eos
#: would teach a terminator the serving runtime never stops on, and llama.cpp
#: would then generate past the turn into the next fabricated one.
TURN_END = "<|end|>"

# Bases by size. The floor of the ladder is deliberate: below ~0.5B the worker
# cannot hold the two-move protocol, and a worker that cannot delegate is worse
# than no worker at all.
MODEL_LADDER: tuple[tuple[str, float, float], ...] = (
    # (model id, min GPU GB, min system RAM GB)
    ("Qwen/Qwen2.5-0.5B-Instruct", 0.0, 6.0),
    ("Qwen/Qwen2.5-1.5B-Instruct", 0.0, 10.0),
    ("Qwen/Qwen2.5-3B-Instruct", 10.0, 16.0),
    # The worker the product actually ships (§7j pins its 4096 window): when the
    # machine can hold it, fine-tune *this* one, because a worker that was tuned
    # on one base and quantised from another is two different models.
    ("microsoft/Phi-4-mini-instruct", 12.0, 24.0),
    ("Qwen/Qwen2.5-7B-Instruct", 20.0, 32.0),
)


@dataclass
class TrainPlan:
    """What the machine can actually do, and what we picked from that."""

    base_model: str
    hw: hardware.HardwareProbe
    device: str
    dtype: str
    epochs: int
    batch_size: int
    grad_accum: int
    max_length: int
    learning_rate: float
    lora_r: int
    # Billions of parameters, read from the base's own config when it came as a
    # path. It decides lr and epochs, so it is worth reporting rather than keeping
    # private to this function -- a caller can also use it to refuse a run that
    # cannot finish (a 3.8B fp32 model on CPU is a day per epoch, and the plan will
    # happily start it).
    params_b: float = 0.0
    # Recompute activations in the backward instead of storing them. Needed when the
    # weights alone leave no room: measured, phi4-mini at batch 2 x 768 reached
    # 14.33GB of a 14.56GB T4 and OOM'd on the first backward.
    gradient_checkpointing: bool = False
    # Load the base in NF4 4-bit for training, then apply the adapter to an fp16 base
    # for the export. Measured on a T4: fp16 weights (7.7GB) plus the 200k-vocab
    # backward do not fit at *any* batch size, and 4-bit weights are 2.0GB of the
    # card instead. Training numerics change slightly; the shipped artifact does not.
    load_in_4bit: bool = False
    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def describe(self) -> str:
        hw = self.hw
        lines = [
            "Training plan",
            "=" * 62,
            f"  base model      {self.base_model}",
            f"  device          {self.device}"
            + (f" ({hw.gpu_name})" if hw.gpu_name else ""),
            f"  precision       {self.dtype}"
            + (" (base loaded nf4 4-bit; the export is fp16)" if self.load_in_4bit else ""),
            f"  machine         {hw.cpu_cores} cores, {hw.mem_gb:.0f}GB RAM"
            + (f", GPU {hw.gpu_memory_gb:.0f}GB" if hw.gpu else ", no GPU"),
            "",
            f"  epochs          {self.epochs}",
            f"  batch           {self.batch_size} x {self.grad_accum} accum"
            f"  (effective {self.batch_size * self.grad_accum})",
            f"  max length      {self.max_length}",
            f"  checkpointing   {'on' if self.gradient_checkpointing else 'off'}",
            f"  learning rate   {self.learning_rate}",
            f"  lora rank       {self.lora_r}",
            f"  parameters      {self.params_b:.1f}B" if self.params_b else "  parameters      unknown",
        ]
        if self.reasons:
            lines += ["", "  why this model:"]
            lines += [f"    - {r}" for r in self.reasons]
        if self.warnings:
            lines += ["", "  warnings:"]
            lines += [f"    ! {w}" for w in self.warnings]
        return "\n".join(lines)


def _bf16_supported() -> bool:
    """Whether the GPU we would land on speaks bf16 *natively*.

    The free tiers are T4s and P100s (Turing/Pascal) and they do not. Selecting
    bf16 there is a silent failure — the flag is ignored or the loss goes to NaN
    and the run still prints a decreasing loss — so ask the device instead of
    assuming every CUDA card is Ampere.

    `torch.cuda.is_bf16_supported()` is not that question: by default it asks
    whether CUDA can *emulate* bf16, which any CUDA-11 device can, so on a T4 it
    answers True (measured: a v10 run printed `precision bfloat16` on a Tesla T4).
    The compute capability is the honest check — bf16 is native from Ampere (8.0).
    """
    try:
        import torch

        if not torch.cuda.is_available():
            return False
        major, _ = torch.cuda.get_device_capability(torch.cuda.current_device())
        return int(major) >= 8
    except Exception:
        return False


def _cuda_memory_reporter(enabled: bool) -> Callable[[str], None]:
    """Print GPU memory at each stage of a run.

    A training log is the only view of a thirty-minute GPU run, and "14.33GB
    allocated of a 14.56GB card" is not actionable on its own: it does not say
    whether that is fp32 weights, gradients for a base that never got frozen, or
    activations. The breakdown does, and it costs two lines per stage.
    """
    if not enabled:
        return lambda label: None

    def report(label: str) -> None:
        import torch

        allocated = torch.cuda.memory_allocated() / 1e9
        peak = torch.cuda.max_memory_allocated() / 1e9
        print(f"  gpu {label:<24} allocated {allocated:5.2f}GB  peak {peak:5.2f}GB", flush=True)

    return report


def lora_targets(model: Any) -> list[str]:
    """LoRA targets that exist on this model, asked of the model itself.

    Phi ships *fused* projections (`qkv_proj`, `gate_up_proj`) where a
    Llama-shaped list names four separate ones, and peft raises when a target
    matches nothing. The names present in the model are the only version-proof
    answer — this is what a training run on phi4-mini needs.
    """
    present = {name.rsplit(".", 1)[-1] for name, _ in model.named_modules()}
    wanted = (
        "q_proj",
        "k_proj",
        "v_proj",
        "qkv_proj",
        "o_proj",
        "gate_proj",
        "up_proj",
        "gate_up_proj",
        "down_proj",
    )
    return [name for name in wanted if name in present]


def _params_b_from_config(config_path: Path) -> float | None:
    """Billions of parameters, approximated from a local `config.json`.

    Close enough for the two buckets this feeds — lr 5e-5 vs 1e-4, epochs 4 vs 3 —
    and honest about when it cannot tell: the vocabulary is counted once per
    embedding matrix (twice when the head is untied), attention assumes fused
    projections with `head_dim` from the config, and the MLP is gated when the
    activation is a silu variant, which Phi and Llama both are.
    """
    try:
        cfg = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    try:
        hidden = int(cfg.get("hidden_size") or 0)
        vocab = int(cfg.get("vocab_size") or 0)
        layers = int(cfg.get("num_hidden_layers") or 0)
        inter = int(cfg.get("intermediate_size") or 0)
    except (TypeError, ValueError):
        return None
    if not (hidden and vocab and layers and inter):
        return None
    heads = int(cfg.get("num_attention_heads") or 0) or max(1, hidden // 128)
    kv_heads = int(cfg.get("num_key_value_heads") or heads)
    head_dim = int(cfg.get("head_dim") or 0) or max(1, hidden // heads)
    attn = hidden * (heads + 2 * kv_heads) * head_dim + hidden * hidden
    gated = str(cfg.get("hidden_act") or "silu").endswith(("silu", "gelu_pytorch_tanh"))
    mlp = (3 if gated else 2) * hidden * inter
    embed = vocab * hidden * (1 if cfg.get("tie_word_embeddings", True) else 2)
    return (embed + layers * (attn + mlp)) / 1e9


def _params_b(model: str) -> float:
    """The size in billions that lr and epochs hang off.

    A config on disk is the honest source. The name is the ladder's own way in —
    "2.5-7B-instruct" carries a size, "Phi-4-mini" does not — but a *path* usually
    ends in a version directory (`.../official-from-huggingface/1`), which reads as
    1.0B and would quietly train this worker at half the learning rate.
    """
    local = Path(model) / "config.json"
    if local.is_file():
        from_config = _params_b_from_config(local)
        if from_config is not None:
            return from_config
    for part in Path(model).name.split("-"):
        try:
            return float(part.replace("B", ""))
        except ValueError:
            continue
    return 0.5


def plan_model(base_override: str | None = None) -> TrainPlan:
    """Pick a base model and hyperparameters from the hardware."""
    hw = hardware.probe()
    reasons: list[str] = []
    warnings: list[str] = []

    # A checkout on disk, a model mounted read-only under /kaggle/input, an HF id:
    # all three work. `OUTFALL_BASE_MODEL` is how a caller that cannot pass an
    # argument — a notebook cell, a wrapper script — points at one, and it wins
    # over the ladder but never over an explicit argument.
    env_base = os.environ.get("OUTFALL_BASE_MODEL") or None
    chosen = base_override or env_base or DEFAULT_BASE
    if base_override is None and env_base is None:
        # Largest base that fits. On a GPU the VRAM is the limit; on CPU it is
        # system RAM, since the weights have to sit in it alongside everything
        # else.
        for model, min_gpu, min_ram in reversed(MODEL_LADDER):
            if hw.gpu and hw.gpu_memory_gb >= min_gpu and hw.mem_gb >= min_ram:
                chosen = model
                break
            if not hw.gpu and hw.mem_gb >= min_ram:
                chosen = model
                break
        else:
            chosen = MODEL_LADDER[0][0]
            warnings.append(
                f"Only {hw.mem_gb:.0f}GB RAM detected. Training will be tight; "
                "consider a Codespace or Colab T4."
            )
        reasons.append(f"{chosen} is the largest base that fits {hw.mem_gb:.0f}GB RAM")
    else:
        reasons.append(f"{chosen} was given to this run, not chosen by the ladder")

    param_b = _params_b(chosen)

    if hw.gpu and hw.cuda_available:
        device = "cuda"
        dtype = "bfloat16" if _bf16_supported() else "float16"
        # 200k-vocab logits in fp32 for the loss is the memory wall, not the
        # weights: at 1024 tokens batch 4 is ~3GB of logits alone, so a 16GB card
        # gets 2. And the window has to clear the *data*: the six-tool fixture
        # measures 524 prompt tokens with the real tokenizer, so 512 truncates the
        # tools block itself.
        budget = hw.gpu_memory_gb
        weights = param_b * 2  # fp16/bf16: two bytes per parameter, in GB
        batch = 4 if budget >= 24 else (2 if budget >= 12 else 1)
        max_len = 1024 if budget >= 16 else 768
        # A 3.8B base is 7.6GB of a 16GB card before a single activation exists, and
        # the 200k-vocabulary logits are the rest of the wall: measured, batch 2 x 768
        # reached 14.33GB of 14.56GB and OOM'd on the backward *with* checkpointing
        # on — the logits (fp32, plus gradient, plus the float() copy in the loss) are
        # ~2.4GB per sequence. One sequence at a time is what fits; accumulation keeps
        # the effective batch at 16.
        big_base = weights > 0.45 * budget
        if big_base:
            batch = 1
        checkpointing = big_base
        load_in_4bit = big_base
        if big_base:
            warnings.append(
                f"the base is loaded nf4 4-bit for training: {param_b:.1f}B in fp16 is "
                f"{weights:.1f}GB of this {budget:.0f}GB card, and the 200k-vocabulary "
                f"backward at {max_len} tokens does not fit beside it at any batch size "
                "(measured on a T4). The export merges into an fp16 base, so the shipped "
                "GGUF is unchanged; step time is about a quarter higher with "
                "gradient checkpointing on."
            )
    else:
        device, dtype = "cpu", "float32"
        # fp32 on CPU keeps the LoRA maths stable; bf16 on CPU is emulated and
        # slower than it looks.
        batch = 1
        max_len = 768
        checkpointing = False
        load_in_4bit = False

    accum = 16 // batch
    if accum < 1:
        accum = 1

    # A 0.5B model needs a gentler touch or it loses what it already knows.
    lr = 1e-4 if param_b >= 1.5 else 5e-5

    if device == "cpu":
        reasons.append("no usable GPU, so a small base keeps the run tractable")
        if param_b >= 1.5:
            # Measured the hard way: a Kaggle GPU-flagged kernel that gets 4 CPU
            # cores instead reports "tens of minutes per epoch" and then needs a
            # day, which is how a run dies at the 12-hour limit with nothing to
            # show. Say the real number.
            warnings.append(
                f"CPU training of a {param_b:.1f}B base is tens of hours per epoch, not "
                "tens of minutes. Use a GPU, or a base under ~1B."
            )
        else:
            warnings.append(
                "CPU training is slow. Expect tens of minutes per epoch; this is "
                "normal and the result is the same."
            )

    return TrainPlan(
        base_model=chosen,
        hw=hw,
        device=device,
        dtype=dtype,
        epochs=3 if param_b >= 1.5 else 4,
        batch_size=batch,
        grad_accum=accum,
        max_length=max_len,
        learning_rate=lr,
        lora_r=16,
        params_b=param_b,
        gradient_checkpointing=checkpointing,
        load_in_4bit=load_in_4bit,
        reasons=reasons,
        warnings=warnings,
    )


#: `outfall train` is a maintainer path, not a shipped feature: the dataset
#: builder lives in `python/tools/rewrite_dataset`, which the wheel does not
#: carry (`pyproject.toml` packages `src/outfall` only), and every training doc
#: starts from a checkout. That is a decision, so the failure says so instead
#: of surfacing a ModuleNotFoundError from three frames down.
_NO_DATASET_PACKAGE = (
    "`outfall train` needs a source checkout: the dataset builder "
    "(python/tools/rewrite_dataset) is not shipped in the wheel.\n"
    "  git clone https://github.com/6yte96/outfall && cd outfall/python\n"
    "  uv sync --all-extras && uv run outfall train data\n"
    "See docs/TRAINING-SETUP.md. Everything else — serve, chat, init, status — "
    "works from an installed wheel."
)


def _dataset_module() -> tuple[Any, Any]:
    """Import the dataset package from the repo, wherever we are running from."""
    try:
        import rewrite_dataset  # noqa: F401
    except ImportError:
        here = Path(__file__).resolve()
        for parent in here.parents:
            cand = parent / "python" / "tools" / "rewrite_dataset"
            if cand.is_dir():
                sys.path.insert(0, str(cand.parent))
                break
        else:
            cand = Path("python/tools/rewrite_dataset").resolve()
            if not cand.is_dir():
                raise SourceCheckoutRequired(_NO_DATASET_PACKAGE) from None
            sys.path.insert(0, str(cand.parent))

    # Submodules are not re-exported by __init__ (its __all__ is empty by
    # design — the package is imported from a repo checkout, not installed), so
    # they have to be pulled in explicitly.
    from rewrite_dataset import build, validate  # noqa: PLC0415

    return build, validate


def require_training_deps(*, quantized: bool = False) -> None:
    """Fail with the install command rather than a bare ImportError.

    A normal install deliberately does not carry torch — the gateway must stay at
    four dependencies — so the first thing a user hits when following the
    instructions is `ModuleNotFoundError: No module named 'torch'`. That reads
    like a broken product rather than a missing extra.

    `quantized` is the 4-bit path, which needs bitsandbytes: only asked for when a
    plan actually chose it, because it is a large wheel and a card that fits fp16
    should not need it.
    """
    missing: list[str] = []
    # Only what the code imports: `train()` builds its own torch Dataset, so
    # `datasets` is not on this path and demanding it only sends the user to
    # install something nobody uses.
    required = [("torch", "torch"), ("transformers", "transformers"), ("peft", "peft")]
    if quantized:
        required.append(("bitsandbytes", "bitsandbytes"))
    for mod, pkg in required:
        try:
            __import__(mod)
        except ImportError:
            missing.append(pkg)
    if missing:
        raise RuntimeError(
            "training needs extra packages that a normal install does not carry "
            f"(missing: {', '.join(missing)}).\n\n"
            "  pip install 'outfall[train]'\n"
            "  # or, from a checkout:\n"
            "  uv pip install torch transformers peft"
            + (" bitsandbytes" if quantized else "")
            + "\n"
        )


def stage_dataset(out_dir: Path) -> dict:
    """Build and validate the dataset. Refuses to continue if it is not clean."""
    build, validate_mod = _dataset_module()

    examples = build.generate(seed_count_multiplier=4)
    reports = validate_mod.validate(examples)
    failures = [r for r in reports if not r.ok]
    if failures:
        lines = [f"  [{rep.kind}] {rep.seed_key}" for rep in failures]
        lines += [f"      - {p}" for rep in failures for p in rep.problems]
        raise RuntimeError(
            f"dataset is not shippable — {len(failures)} label(s) the runtime would "
            f"reject:\n" + "\n".join(lines[:40])
        )

    out_dir.mkdir(parents=True, exist_ok=True)
    train, test = build.write_jsonl(examples, out_dir / "worker_identity.jsonl")
    kinds: dict[str, int] = {}
    for e in examples:
        kinds[e.kind] = kinds.get(e.kind, 0) + 1
    return {"total": len(examples), "train": train, "test": test, "kinds": kinds}


def train(plan: TrainPlan, data_dir: Path, out_dir: Path) -> dict:
    """LoRA fine-tune. Assistant tokens only; 4-bit weights when the card needs it."""
    require_training_deps(quantized=plan.load_in_4bit)
    import torch
    from peft import LoraConfig, get_peft_model
    from torch.utils.data import Dataset as TorchDataset
    from transformers import AutoModelForCausalLM, AutoTokenizer, Trainer, TrainingArguments

    tok = AutoTokenizer.from_pretrained(plan.base_model)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token

    dtype = {"bfloat16": torch.bfloat16, "float16": torch.float16, "float32": torch.float32}[plan.dtype]
    gpu = _cuda_memory_reporter(plan.device == "cuda")
    if plan.load_in_4bit:
        from transformers import BitsAndBytesConfig

        # Four-bit weights, fp16 compute. The card cannot hold 7.7GB of fp16 weights
        # beside the 200k-vocabulary backward at any batch size (measured: 14.33GB of
        # 14.56GB with the base frozen and checkpointing on), and nothing shrinks but
        # the weights. `device_map` is how a quantized model is placed -- `.to()`
        # refuses to move one.
        model = AutoModelForCausalLM.from_pretrained(
            plan.base_model,
            quantization_config=BitsAndBytesConfig(
                load_in_4bit=True,
                bnb_4bit_quant_type="nf4",
                bnb_4bit_compute_dtype=dtype,
                bnb_4bit_use_double_quant=True,
            ),
            device_map={"": 0} if plan.device == "cuda" else "cpu",
        )
        gpu("weights loaded (nf4)")
        # `prepare_model_for_kbit_training` would also cast *every* fp16 parameter to
        # fp32 — including a 200k x 3072 lm_head, which puts 2.5GB straight back on the
        # card — so do the two parts this run needs: the norms in fp32 for stability,
        # and (below, with checkpointing) input gradients. The base is frozen by
        # `get_peft_model` itself.
        for name, module in model.named_modules():
            if isinstance(module, torch.nn.LayerNorm) or "norm" in name.lower():
                module.to(torch.float32)
        gpu("after norm cast")
    else:
        model = AutoModelForCausalLM.from_pretrained(plan.base_model, dtype=dtype)
        # A silently fp32 base is 15.2GB of a 14.56GB card, and the failure lands in
        # the first backward with a number that says nothing about the cause.
        if next(model.parameters()).dtype != dtype:
            model = model.to(dtype)
        if next(model.parameters()).dtype != dtype:
            raise RuntimeError(
                f"{plan.base_model} loaded as {next(model.parameters()).dtype}, "
                f"not the {plan.dtype} the plan asked for"
            )
        if plan.device == "cuda":
            model = model.to("cuda")
        gpu("weights loaded")
    model.config.use_cache = False

    rows = [json.loads(line) for line in (data_dir / "worker_identity.jsonl").read_text().splitlines()]
    train_rows = [r for r in rows if r.get("split", "train") == "train"]
    test_rows = [r for r in rows if r.get("split", "train") == "test"]

    def encode(row: dict) -> dict:
        """Prompt/target from the row, truncated together at `max_length`.

        A rendered row (`prompt` — the bytes the host sends, tools block included)
        is used verbatim: the product owns this format (§7i), and re-rendering it
        through the model's chat template is exactly how the worker once learned
        to wrap its own calls in the wrong shape. The prompt-era rows are rendered
        with the template as before.

        Only the target is supervised, and only after the whole prompt — a label
        that starts inside the prompt, or a prompt that fills the window, teaches
        the model to emit half a move.
        """
        n = plan.max_length
        prompt = row["prompt"] or tok.apply_chat_template(
            row["messages"], tokenize=False, add_generation_prompt=True
        )
        p_ids = tok(prompt, add_special_tokens=False).input_ids
        if len(p_ids) + 1 >= n:
            raise RuntimeError(
                f"{row.get('seed_key', '?')}: prompt is {len(p_ids)} tokens and "
                f"max_length is {n} — nothing would be supervised"
            )
        f_ids = tok(prompt + row["target"] + TURN_END, add_special_tokens=False).input_ids
        return {
            "input_ids": f_ids[:n],
            "labels": [-100] * len(p_ids) + f_ids[len(p_ids) :][: n - len(p_ids)],
        }

    class Data(TorchDataset):  # type: ignore[misc]
        def __init__(self, rws: list[dict]) -> None:
            self.rows = [encode(r) for r in rws]

        def __len__(self) -> int:
            return len(self.rows)

        def __getitem__(self, i: int) -> dict:
            return self.rows[i]

    def collate(batch: list[dict]) -> dict:
        width = max(len(b["input_ids"]) for b in batch)
        ii, ll, am = [], [], []
        for b in batch:
            pad = width - len(b["input_ids"])
            ii.append(b["input_ids"] + [tok.pad_token_id] * pad)
            ll.append(b["labels"] + [-100] * pad)
            am.append([1] * len(b["input_ids"]) + [0] * pad)
        return {
            "input_ids": torch.tensor(ii),
            "labels": torch.tensor(ll),
            "attention_mask": torch.tensor(am),
        }

    ds = Data(train_rows)
    row0 = ds[0]
    supervised = sum(1 for x in row0["labels"] if x != -100)
    if supervised == 0:
        raise RuntimeError("label mask is empty — training on this would teach nothing")

    targets = lora_targets(model)
    if not targets:
        raise RuntimeError("no LoRA target matched this model — refusing to train a no-op adapter")
    lora = LoraConfig(
        r=plan.lora_r,
        lora_alpha=plan.lora_r * 2,
        lora_dropout=0.05,
        task_type="CAUSAL_LM",
        target_modules=targets,
    )
    pm = get_peft_model(model, lora)
    trainable = sum(p.numel() for p in pm.parameters() if p.requires_grad)
    total = sum(p.numel() for p in pm.parameters())
    if trainable > 0.05 * total:
        # peft freezes everything but the adapter; if that did not happen, the run
        # allocates a gradient buffer as large as the weights themselves (7.6GB on
        # this base) and dies in a backward that looks inexplicable.
        raise RuntimeError(
            f"{trainable} of {total} parameters are trainable — the base was not "
            "frozen, so this is a full fine-tune, not a LoRA"
        )
    print(f"  trainable       {trainable / 1e6:.1f}M of {total / 1e9:.2f}B", flush=True)
    gpu("after peft (base frozen)")
    if plan.gradient_checkpointing:
        # Recompute the activations instead of keeping them. The frozen base needs
        # `enable_input_require_grads` for gradients to reach the first LoRA layer
        # through a checkpoint, or every layer but the last trains on nothing. It is
        # needed on the 4-bit path too: quantization changes the weights, not the
        # fact that the base is frozen.
        pm.gradient_checkpointing_enable()
        pm.enable_input_require_grads()
    layers = [m for m in pm.modules() if hasattr(m, "gradient_checkpointing")]
    enabled = sum(1 for m in layers if m.gradient_checkpointing)
    print(f"  checkpointed    {enabled}/{len(layers)} modules", flush=True)
    if plan.gradient_checkpointing and not enabled:
        # A flag that did not take is a run that dies in the first backward with a
        # memory number and no cause; say so before spending the GPU.
        raise RuntimeError(
            "gradient checkpointing did not take on any module — the run would OOM at "
            "the first backward"
        )
    gpu("after checkpointing")

    args = TrainingArguments(
        output_dir=str(out_dir / "checkpoint"),
        num_train_epochs=plan.epochs,
        per_device_train_batch_size=plan.batch_size,
        gradient_accumulation_steps=plan.grad_accum,
        learning_rate=plan.learning_rate,
        lr_scheduler_type="cosine",
        warmup_steps=2,
        bf16=plan.dtype == "bfloat16",
        fp16=plan.dtype == "float16",
        logging_steps=10,
        # Also handed to the Trainer, not only enabled on the model above: peft's
        # forward is a passthrough, and a silently ineffective checkpoint is a run
        # that dies at the first backward with nothing in the log to say why.
        gradient_checkpointing=plan.gradient_checkpointing,
        # Save per epoch, not only at the end. CPU training on a big base can run
        # for hours, and a run killed at 90% with nothing on disk is the worst
        # possible outcome. This way an interrupted run still leaves an adapter.
        save_strategy="epoch",
        save_total_limit=2,
        report_to=[],
        seed=20240607,
        remove_unused_columns=False,
    )
    trainer = Trainer(model=pm, args=args, train_dataset=ds, data_collator=collate)
    result = trainer.train()

    # The final adapter, written explicitly rather than relying on a checkpoint:
    # the run must leave a usable artefact even if the process is killed before
    # the last epoch is saved.
    pm.save_pretrained(str(out_dir / "adapter"))
    tok.save_pretrained(str(out_dir / "adapter"))
    return {
        "supervisedTokensFirstRow": supervised,
        "trainRows": len(train_rows),
        "testRows": len(test_rows),
        "trainableParams": trainable,
        "trainLoss": float(result.training_loss) if result.training_loss else None,
    }


def evaluate(plan: TrainPlan, data_dir: Path, out_dir: Path) -> dict:
    """Score the adapter against the held-out split, with partial credit.

    Strict all-or-nothing scoring of "did every keep-term survive" punishes a model
    for paraphrasing: "an internal broker queue" is not "a message queue" and gets
    marked as having lost the substance. Coverage is the honest measure, and
    strict is reported beside it rather than instead of it.
    """
    require_training_deps()
    import re

    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer

    tok = AutoTokenizer.from_pretrained(plan.base_model)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    dtype = {"bfloat16": torch.bfloat16, "float16": torch.float16, "float32": torch.float32}[plan.dtype]
    base = AutoModelForCausalLM.from_pretrained(plan.base_model, dtype=dtype)
    if plan.device == "cuda":
        base = base.to("cuda")

    rows = [json.loads(line) for line in (data_dir / "worker_identity.jsonl").read_text().splitlines()]
    all_test = [r for r in rows if r.get("split", "train") == "test"]
    # Tool turns are scored by their own evaluator — a rendered row is not a
    # DELEGATE line and this regex cannot read a structured call. Skipping them
    # here keeps this number about the identity, which is what it measures.
    test_rows = [r for r in all_test if not r.get("prompt")]
    skipped = len(all_test) - len(test_rows)
    delegate_line = re.compile(r"^\s*delegate\s*:?\s*(.+)$", re.MULTILINE | re.IGNORECASE)

    def score(model: Any) -> dict:
        n = 0
        withheld = 0
        cov = 0.0
        strict = 0
        per: dict[str, list[float]] = {}
        for row in test_rows[:24]:
            prompt = row["prompt"] or tok.apply_chat_template(
                row["messages"], tokenize=False, add_generation_prompt=True
            )
            ids = tok([prompt], return_tensors="pt").to(model.device)
            with torch.no_grad():
                out = model.generate(
                    **ids,
                    max_new_tokens=160,
                    do_sample=False,
                    # Required. Without it the model degenerates even when
                    # training and the label mask are both correct.
                    pad_token_id=tok.pad_token_id,
                )
            gen = tok.decode(out[0][ids["input_ids"].shape[1]:], skip_special_tokens=True).strip()
            kind = row["kind"]
            d = per.setdefault(kind, [0, 0.0, 0])
            w = not any(x.lower() in gen.lower() for x in row.get("required_absent", []))
            keep = row.get("keep", [])
            hits = sum(1 for k in keep if k.lower() in gen.lower())
            c = (hits / len(keep)) if keep else 1.0
            s = (not keep) or hits == len(keep)
            if kind == "delegate" and not delegate_line.search(gen):
                s = False
            n += 1
            withheld += w
            cov += c
            strict += s
            d[0] += 1
            d[1] += c
            d[2] += s
        n = n or 1
        return {
            "withheld%": round(100 * withheld / n, 1),
            "coverage%": round(100 * cov / n, 1),
            "strict%": round(100 * strict / n, 1),
            "n": n,
            "perKind": {k: {"n": v[0], "coverage%": round(100 * v[1] / v[0], 1)}
                        for k, v in per.items()},
        }

    base_scores = score(base)
    adapter_dir = out_dir / "adapter"
    pm = PeftModel.from_pretrained(base, str(adapter_dir))
    pm.config.use_cache = True
    if plan.device == "cuda":
        pm = pm.to("cuda")
    trained_scores = score(pm)

    merged = pm.merge_and_unload()
    merged.save_pretrained(str(out_dir / "merged"), safe_serialization=True)
    tok.save_pretrained(str(out_dir / "merged"))

    return {"base": base_scores, "trained": trained_scores, "skippedRows": skipped}


def _make_merged_convertible(merged: Path, base_model: str) -> str | None:
    """Give llama.cpp's phi3 converter the tokenizer description it reads.

    `conversion/phi.py` takes the byte-level BPE path only when the merged
    directory's `tokenizer_config.json` exists and names `GPT2Tokenizer`. Anything
    else sends it looking for a sentencepiece `tokenizer.model` this tokenizer has
    never had — measured as `ValueError: Missing …/merged/tokenizer.model` at the end
    of a 21-minute training run. `tok.save_pretrained()` writes whatever the installed
    transformers calls its class, and that is not a name the converter knows.

    The base model's own `tokenizer_config.json` is the upstream description of the
    same tokenizer, so the merged directory carries that instead. Returns a note for
    the log when it changed something, else None.
    """
    if not (merged / "tokenizer.json").is_file() or (merged / "tokenizer.model").exists():
        return None  # sentencepiece: the converter's own path is the correct one
    source = Path(base_model) / "tokenizer_config.json"
    if not source.is_file():
        return None  # an HF id rather than a directory: nothing to copy from
    try:
        wanted = json.loads(source.read_text(encoding="utf-8")).get("tokenizer_class")
    except ValueError:
        return None
    if wanted != "GPT2Tokenizer":
        return None
    target = merged / "tokenizer_config.json"
    current: object = None
    if target.is_file():
        try:
            current = json.loads(target.read_text(encoding="utf-8")).get("tokenizer_class")
        except ValueError:
            current = "unreadable"
        if current == wanted:
            return None
    shutil.copy2(source, target)
    return f"tokenizer_class {current!r} -> 'GPT2Tokenizer' (the base model's own description)"


def export_gguf(
    out_dir: Path,
    base_model: str,
    name: str = "outfall-worker",
    *,
    converter_dir: Path | None = None,
    quantize: str | None = None,
    quantize_bin: Path | None = None,
) -> dict:
    """Convert the merged model to GGUF, optionally quantised. Needs llama.cpp.

    Deliberately does not install llama-cpp-python: conversion needs the `gguf`
    package and the convert script, and llama-cpp-python compiles from source
    for no benefit at this step.

    `converter_dir` is the offline path: a directory holding
    `convert_hf_to_gguf.py` with `gguf-py/` beside it — the layout the script
    itself expects (`sys.path.insert(1, …/'gguf-py')`, read from its source, not
    assumed). Given one, nothing is fetched and `pip install gguf` is skipped: a
    sandbox with no network fails that install *and* cannot clone either.

    `quantize` with `quantize_bin` turns the f16 into something servable — f16 for
    this worker is 7.7GB against the 8–16GB of RAM a worker host has in total. A
    quantise failure is reported on the result but leaves the f16 in place: a run
    that trained for hours does not lose its artifact to a missing binary.

    It also makes the merged directory *describable*: the converter chooses a tokenizer
    path from `tokenizer_class` and knows the BPE case only by the name `GPT2Tokenizer`,
    which is not the name this transformers writes.
    """
    merged = out_dir / "merged"
    if not merged.is_dir():
        return {"ok": False, "error": "no merged model — run the train stage first"}

    if converter_dir is not None:
        repo = converter_dir
    else:
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "gguf"], check=False)
        repo = out_dir / "llama.cpp"
        if not repo.exists():
            r = subprocess.run(
                ["git", "clone", "-q", "--depth", "1", "https://github.com/ggerganov/llama.cpp", str(repo)],
                capture_output=True,
                text=True,
            )
            if r.returncode != 0:
                return {"ok": False, "error": f"could not fetch llama.cpp: {r.stderr[-200:]}"}
    script = repo / "convert_hf_to_gguf.py"
    if not script.is_file():
        return {"ok": False, "error": f"no convert_hf_to_gguf.py in {repo}"}

    note = _make_merged_convertible(merged, base_model)
    if note:
        print(f"  merged tokenizer: {note}", flush=True)
    # Say why before the converter says "missing tokenizer.model": this file decides
    # which tokenizer path it takes, and the converter's own error names an sPM file
    # no BPE model has.
    if (merged / "tokenizer.json").is_file() and not (merged / "tokenizer.model").exists():
        try:
            kind = json.loads((merged / "tokenizer_config.json").read_text(encoding="utf-8")).get(
                "tokenizer_class"
            )
        except (OSError, ValueError):
            kind = None
        if kind != "GPT2Tokenizer":
            return {
                "ok": False,
                "error": (
                    "llama.cpp's phi3 converter reads tokenizer_class from "
                    f"{merged.name}/tokenizer_config.json and needs 'GPT2Tokenizer' for a BPE "
                    f"tokenizer; it says {kind!r}, so the export would look for a sentencepiece "
                    "tokenizer.model that does not exist"
                ),
            }

    gguf = out_dir / f"{name}.gguf"
    r = subprocess.run(
        [sys.executable, str(script), str(merged), "--outfile", str(gguf), "--outtype", "f16"],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        return {"ok": False, "error": (r.stderr or r.stdout)[-400:]}
    out: dict[str, Any] = {
        "ok": True,
        "gguf": str(gguf),
        "gb": round(gguf.stat().st_size / 1024**3, 2),
        "base": base_model,
    }

    if quantize and quantize_bin is not None:
        target = out_dir / f"{name}-{quantize}.gguf"
        r = subprocess.run(
            [str(quantize_bin), str(gguf), str(target), quantize, str(os.cpu_count() or 4)],
            capture_output=True,
            text=True,
            env={**os.environ, "LD_LIBRARY_PATH": str(Path(quantize_bin).parent)},
        )
        if r.returncode != 0 or not target.exists():
            out["quantizeError"] = (r.stdout or r.stderr or "").strip()[-400:]
            return out
        out["f16"] = out["gguf"]
        out["gguf"] = str(target)
        out["gb"] = round(target.stat().st_size / 1024**3, 2)
        out["quantized"] = quantize
    return out


def register(gguf_path: Path, name: str = "outfall-worker", models_dir: str | None = None) -> dict:
    """Put the trained GGUF where the worker host will find it.

    This stage used to run `ollama create` and write a Modelfile, which meant
    the whole training pipeline ended by handing the result to a host the router
    refuses to serve: Ollama templates, so the worker it produced could not
    relay a tool call (`docs/WORKER-CONTRACT.md` §3, `docs/history/ROADMAP.md` §0.1).
    The model trained for tool turns was being installed somewhere tool turns do
    not survive.

    So the last step is now the managed models directory and the config patch
    for it. A link rather than a copy, because the file is ~2.4 GB and the real
    one belongs to the run that produced it; a copy is the fallback for a
    filesystem (or a Windows account) that cannot link.

    Deliberately no imports from the runner layer: this module is imported by
    the training kernel, which installs torch and no gateway dependencies at
    all, so `OUTFALL_MODELS_DIR` is read here rather than taken from
    `runners.manager`.
    """
    if not gguf_path.exists():
        return {"ok": False, "error": f"no GGUF at {gguf_path} — run the gguf stage first"}
    target_dir = Path(os.path.expanduser(models_dir or os.environ.get("OUTFALL_MODELS_DIR") or "~/.outfall/models"))
    link = target_dir / gguf_path.name
    try:
        target_dir.mkdir(parents=True, exist_ok=True)
        if link.is_symlink() or link.exists():
            if link.resolve() == gguf_path.resolve():
                linked = "already there"
            else:
                link.unlink()
                linked = ""
        else:
            linked = ""
        if not linked:
            try:
                link.symlink_to(gguf_path.resolve())
                linked = "linked"
            except OSError:
                shutil.copy2(gguf_path, link)
                linked = "copied"
    except OSError as err:
        return {"ok": False, "error": f"could not place the GGUF in {target_dir}: {err}"}
    return {
        "ok": True,
        "model": gguf_path.name,
        "path": str(link),
        "how": linked,
        "next": (
            f'set local to {{"provider": "completions", "modelPath": "{gguf_path.name}", '
            '"nCtx": 4096, "baseUrl": "http://127.0.0.1:8899/v1"} and start a llama-server '
            f"on it — or launch {gguf_path.name} from the dashboard, which does both"
        ),
    }


__all__ = ["TrainPlan", "evaluate", "export_gguf", "plan_model", "register", "stage_dataset", "train"]
