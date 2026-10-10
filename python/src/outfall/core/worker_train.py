"""Fine-tune the worker — the whole pipeline, one command.

This is the piece that used to be a notebook and a Colab tab. A user should be
able to type `outfall train` and get a worker that writes good briefs, without
knowing what a LoRA is, which base model fits their machine, or how to get from
safetensors to something Ollama will load.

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

**No gradient checkpointing.** It silently produces wrong gradients for LoRA on
transformers 5.x — training loss falls and the model emits `DEARAB0000...`. Found
by an experiment that was identical except for that flag. It costs memory, so
this is noted rather than silently fixed.

**Generation always passes `pad_token_id`.** Without it the trained model
degenerates even when training and the label mask are both correct.
"""

from __future__ import annotations

import json
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from outfall.core.runners import hardware

DEFAULT_BASE = "Qwen/Qwen2.5-1.5B-Instruct"

# Bases by size. The floor of the ladder is deliberate: below ~0.5B the worker
# cannot hold the two-move protocol, and a worker that cannot delegate is worse
# than no worker at all.
MODEL_LADDER: tuple[tuple[str, float, float], ...] = (
    # (model id, min GPU GB, min system RAM GB)
    ("Qwen/Qwen2.5-0.5B-Instruct", 0.0, 6.0),
    ("Qwen/Qwen2.5-1.5B-Instruct", 0.0, 10.0),
    ("Qwen/Qwen2.5-3B-Instruct", 10.0, 16.0),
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
            f"  precision       {self.dtype}",
            f"  machine         {hw.cpu_cores} cores, {hw.mem_gb:.0f}GB RAM"
            + (f", GPU {hw.gpu_memory_gb:.0f}GB" if hw.gpu else ", no GPU"),
            "",
            f"  epochs          {self.epochs}",
            f"  batch           {self.batch_size} x {self.grad_accum} accum"
            f"  (effective {self.batch_size * self.grad_accum})",
            f"  max length      {self.max_length}",
            f"  learning rate   {self.learning_rate}",
            f"  lora rank       {self.lora_r}",
        ]
        if self.reasons:
            lines += ["", "  why this model:"]
            lines += [f"    - {r}" for r in self.reasons]
        if self.warnings:
            lines += ["", "  warnings:"]
            lines += [f"    ! {w}" for w in self.warnings]
        return "\n".join(lines)


def plan_model(base_override: str | None = None) -> TrainPlan:
    """Pick a base model and hyperparameters from the hardware."""
    hw = hardware.probe()
    reasons: list[str] = []
    warnings: list[str] = []

    chosen = base_override or DEFAULT_BASE
    if base_override is None:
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

    param_b = 0.5
    for part in chosen.split("/")[-1].split("-"):
        try:
            param_b = float(part.replace("B", ""))
            break
        except ValueError:
            continue

    if hw.gpu and hw.cuda_available:
        device, dtype = "cuda", "bfloat16"
        # 151k vocab in fp32 for the loss is the memory wall, not the weights.
        budget = hw.gpu_memory_gb
        batch = 4 if budget >= 16 else (2 if budget >= 10 else 1)
        max_len = 1024 if budget >= 16 else 512
    else:
        device, dtype = "cpu", "float32"
        # fp32 on CPU keeps the LoRA maths stable; bf16 on CPU is emulated and
        # slower than it looks.
        batch = 1
        max_len = 384 if param_b >= 1.5 else 512
        if not hw.gpu:
            warnings.append(
                "CPU training is slow. Expect tens of minutes per epoch; this is "
                "normal and the result is the same."
            )

    accum = 16 // batch
    if accum < 1:
        accum = 1

    # A 0.5B model needs a gentler touch or it loses what it already knows.
    lr = 1e-4 if param_b >= 1.5 else 5e-5

    reasons.append(f"{chosen} is the largest base that fits {hw.mem_gb:.0f}GB RAM")
    if device == "cpu":
        reasons.append("no usable GPU, so a small base keeps the run tractable")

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
        reasons=reasons,
        warnings=warnings,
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
                raise
            sys.path.insert(0, str(cand.parent))

    # Submodules are not re-exported by __init__ (its __all__ is empty by
    # design — the package is imported from a repo checkout, not installed), so
    # they have to be pulled in explicitly.
    from rewrite_dataset import build, validate  # noqa: PLC0415

    return build, validate


def require_training_deps() -> None:
    """Fail with the install command rather than a bare ImportError.

    A normal install deliberately does not carry torch — the gateway must stay at
    four dependencies — so the first thing a user hits when following the
    instructions is `ModuleNotFoundError: No module named 'torch'`. That reads
    like a broken product rather than a missing extra.
    """
    missing: list[str] = []
    for mod, pkg in (("torch", "torch"), ("transformers", "transformers"),
                     ("peft", "peft"), ("datasets", "datasets")):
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
            "  uv pip install torch transformers peft datasets\n"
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
    """LoRA fine-tune. Assistant tokens only; no gradient checkpointing."""
    require_training_deps()
    import torch
    from peft import LoraConfig, get_peft_model
    from torch.utils.data import Dataset as TorchDataset
    from transformers import AutoModelForCausalLM, AutoTokenizer, Trainer, TrainingArguments

    tok = AutoTokenizer.from_pretrained(plan.base_model)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token

    dtype = torch.bfloat16 if plan.dtype == "bfloat16" else torch.float32
    model = AutoModelForCausalLM.from_pretrained(plan.base_model, dtype=dtype)
    if plan.device == "cuda":
        model = model.to("cuda")
    model.config.use_cache = False

    rows = [json.loads(line) for line in (data_dir / "worker_identity.jsonl").read_text().splitlines()]
    train_rows = [r for r in rows if r["meta"]["split"] == "train"]
    test_rows = [r for r in rows if r["meta"]["split"] == "test"]

    def encode(row: dict) -> dict:
        msgs = [m for m in row["messages"] if m["role"] != "assistant"]
        prompt = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
        full = prompt + row["messages"][-1]["content"] + tok.eos_token
        p_ids = tok(prompt, add_special_tokens=False).input_ids
        f_ids = tok(full, add_special_tokens=False).input_ids
        n = plan.max_length
        return {"input_ids": f_ids[:n], "labels": [-100] * len(p_ids) + f_ids[len(p_ids) :][: n - len(p_ids)]}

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

    lora = LoraConfig(
        r=plan.lora_r,
        lora_alpha=plan.lora_r * 2,
        lora_dropout=0.05,
        task_type="CAUSAL_LM",
        target_modules=["q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj"],
    )
    pm = get_peft_model(model, lora)

    args = TrainingArguments(
        output_dir=str(out_dir / "checkpoint"),
        num_train_epochs=plan.epochs,
        per_device_train_batch_size=plan.batch_size,
        gradient_accumulation_steps=plan.grad_accum,
        learning_rate=plan.learning_rate,
        lr_scheduler_type="cosine",
        warmup_steps=2,
        bf16=plan.dtype == "bfloat16",
        logging_steps=10,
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
    dtype = torch.bfloat16 if plan.dtype == "bfloat16" else torch.float32
    base = AutoModelForCausalLM.from_pretrained(plan.base_model, dtype=dtype)
    if plan.device == "cuda":
        base = base.to("cuda")

    rows = [json.loads(line) for line in (data_dir / "worker_identity.jsonl").read_text().splitlines()]
    test_rows = [r for r in rows if r["meta"]["split"] == "test"]
    delegate_line = re.compile(r"^\s*delegate\s*:?\s*(.+)$", re.MULTILINE | re.IGNORECASE)

    def score(model: Any) -> dict:
        n = 0
        withheld = 0
        cov = 0.0
        strict = 0
        per: dict[str, list[float]] = {}
        for row in test_rows[:24]:
            msgs = row["messages"][:-1]
            text = tok.apply_chat_template(msgs, tokenize=False, add_generation_prompt=True)
            ids = tok([text], return_tensors="pt").to(model.device)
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
            meta = row["meta"]
            kind = meta["kind"]
            d = per.setdefault(kind, [0, 0.0, 0])
            w = not any(x.lower() in gen.lower() for x in meta["withhold"])
            keep = meta["keep"]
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

    return {"base": base_scores, "trained": trained_scores}


def export_gguf(out_dir: Path, base_model: str, name: str = "outfall-worker") -> dict:
    """Convert the merged model to GGUF. Needs llama.cpp's converter only.

    Deliberately does not install llama-cpp-python: conversion needs the `gguf`
    package and the convert script, and llama-cpp-python compiles from source
    for no benefit at this step.
    """
    merged = out_dir / "merged"
    if not merged.is_dir():
        return {"ok": False, "error": "no merged model — run the train stage first"}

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

    gguf = out_dir / f"{name}.gguf"
    r = subprocess.run(
        [sys.executable, str(repo / "convert_hf_to_gguf.py"), str(merged),
         "--outfile", str(gguf), "--outtype", "f16"],
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        return {"ok": False, "error": (r.stderr or r.stdout)[-400:]}
    return {"ok": True, "gguf": str(gguf), "gb": round(gguf.stat().st_size / 1024**3, 2), "base": base_model}


def register(gguf_path: Path, name: str = "outfall-worker", ollama: str = "ollama") -> dict:
    """Create an Ollama model from the GGUF and point the config at it."""
    modelfile = gguf_path.parent / "Modelfile"
    modelfile.write_text(
        f"FROM {gguf_path}\nPARAMETER temperature 0.2\nPARAMETER num_ctx 8192\n"
    )
    r = subprocess.run([ollama, "create", name, "-f", str(modelfile)],
                       capture_output=True, text=True)
    if r.returncode != 0:
        return {"ok": False, "error": (r.stderr or r.stdout)[-300:]}
    return {"ok": True, "model": name,
            "next": f'set local.modelPath to "{name}" in outfall config, or pass --config'}


__all__ = ["TrainPlan", "evaluate", "export_gguf", "plan_model", "register", "stage_dataset", "train"]
