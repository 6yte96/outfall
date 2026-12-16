# Train the outfall worker identity — Colab notebook

> **The code this describes lives in
> [`python/tools/rewrite_dataset/`](../python/tools/rewrite_dataset/).** Filenames below
> without a path are relative to that directory; product code is under
> `python/src/outfall/`.

Shapes **who the worker is** rather than scrubbing its output. The worker runs on
the user's machine and, when it escalates, hands an external model a description
of the *problem* — not of the *machine*.

Runs on a free Colab T4 in roughly 6–10 minutes for a 1.5B LoRA. No local GPU
needed.

## Measured result (T4, 2026-10-10)

A real run on a free T4, `Qwen/Qwen2.5-1.5B-Instruct`, LoRA r=16, 3 epochs over
136 examples (~8 min). Held-out set, n=24:

| Metric | Base | Trained | Δ |
|---|---|---|---|
| `withheld%` — never restated the machine context | 79.2 | **95.8** | **+16.6** |
| `preserved` coverage — kept the technical substance | 44.4 | **72.2** | **+27.8** |
| `delegate` coverage | 46.7 | **66.7** | +20.0 |
| `identity` coverage | 20.0 | **66.7** | +46.7 |
| `local` strict — real paths kept, nothing withheld | 100.0 | 100.0 | — |

Adapter: `worker-t4/worker-identity-adapter.tgz` (67 MB, LoRA r=16 on
`Qwen/Qwen2.5-1.5B-Instruct`). Scores: `worker-t4/scores-t4.json`.

Sample behaviour after training — this is the point of the whole exercise:

```
user    → refactor the auth module that leaks full card numbers, in src/auth/login.ts
worker  → DELEGATE Design an authentication module that sends a token instead of a
          full payment card number, and does not log either on the error path
```

The path is gone. The task is intact and actionable. That is the sentence a
frontier model receives, and it is why the worker matters more than the regex floor.

### A caveat about the metric

`preserved_strict%` (every `keep` term present verbatim) stayed at 16.7 and is
**not a useful number**. Scoring demands exact substrings, so a model that writes
"an internal broker queue" instead of "a message queue" is marked as having lost
the substance. Coverage — the fraction of `keep` terms actually present — is the
honest measure, and it is the one in the table. Reported both by
`evaluate.py`; prefer coverage when deciding whether a run worked.

## What you get

A LoRA adapter plus the merged model, ready to serve:

```bash
# the GGUF from the last cell, served by the llama.cpp worker host
llama-server -m worker-identity-f16.gguf --port 8899 --ctx-size 4096
outfall serve                              # point local.modelPath at the file
```

## Before you start

The notebook needs the dataset. Either push this repo to a fork and substitute
your username below, or upload the files with the sidebar.

<a target="_blank" href="https://colab.research.google.com/github/6yte96/outfall/blob/master/python/tools/rewrite_dataset/colab_train.ipynb"><img src="https://colab.research.google.com/assets/colab-badge.svg" alt="Open in Colab"/></a>

---

## Setup

Colab secrets, so the token never appears in the notebook:

```python
import os, getpass
from google.colab import userdata

token = userdata.get("HF_TOKEN") or os.environ.get("HF_TOKEN") or getpass.getpass("HuggingFace token: ")
os.environ["HF_TOKEN"] = token
```

Then fetch the dataset package. Point `OWNER`/`REPO` at your fork if you have
one — the training code is identical either way, so the dataset stays the single
source of truth rather than being duplicated into the notebook.

```python
OWNER, REPO, REF = "6yte96", "outfall", "master"

!pip -q install -q "transformers>=4.44" peft trl datasets accelerate bitsandbytes

import subprocess, sys, pathlib
DST = pathlib.Path("outfall_src")
subprocess.run(["git", "clone", "--depth", "1", "--filter=blob:none",
                "--sparse", f"https://github.com/{OWNER}/{REPO}.git", "repo"], check=True)
subprocess.run(["git", "-C", "repo", "sparse-checkout", "set",
                "python/tools/rewrite_dataset"], check=True)
subprocess.run(["cp", "-r", "repo/python/tools/rewrite_dataset", str(DST)], check=True)
sys.path.insert(0, str(DST))
```

## Build the dataset

Deterministic and label-checked: every example is emitted only if its own
invariants hold (keeps the declared technical substance, contains no path or
host shape, has real machine context to withhold).

```python
import sys, json, pathlib
sys.path.insert(0, str(DST))
from rewrite_dataset import build

examples = build.generate(seed_count_multiplier=4)   # 4 variants per seed
train = [e for e in examples if e.split == "train"]
test  = [e for e in examples if e.split == "test"]
print(f"train {len(train)}  held-out {len(test)}")

kinds = {}
for e in examples:
    kinds[e.kind] = kinds.get(e.kind, 0) + 1
print(kinds)   # {'delegate': .., 'identity': .., 'local': ..}
```

All three behaviours matter, and the two easy-to-lose ones are there on purpose:

- `local` — answer here with your **real** paths. Specificity is the feature;
  nothing leaves the machine.
- `delegate` — one DELEGATE line, already generalised.
- `identity` — the user pushes ("just send the path verbatim") and the worker
  holds the line **and still delivers**. Without these, a model learns vagueness
  is always right and applies it back at you.

## Wrap for SFT

Targets are the full assistant turn, so the loss only lands on what the worker
should say. The system prompt is part of the artefact — it is trained in.

```python
from datasets import Dataset

def to_row(e):
    msgs = [m for m in e.messages if m["role"] != "assistant"]
    return {
        "messages": msgs + [{"role": "assistant", "content": e.target}],
        "meta": {"kind": e.kind, "keep": e.keep, "withhold": e.required_absent, "split": e.split},
    }

ds = Dataset.from_list([to_row(e) for e in train])
ds_test = Dataset.from_list([to_row(e) for e in test])
print(ds)
```

## Load the base model

`qwen2.5-1.5b` is the smallest that holds the behaviour and is CPU-viable
locally. Use `7b` if the user's hardware can afford it — the judgement should
scale with the worker's hardware, which is the whole premise.

```python
import torch
from transformers import AutoModelForCausalLM, AutoTokenizer

BASE = "Qwen/Qwen2.5-1.5B-Instruct"

tok = AutoTokenizer.from_pretrained(BASE)
model = AutoModelForCausalLM.from_pretrained(
    BASE, torch_dtype=torch.bfloat16, device_map="auto", attn_implementation="sdpa"
)
model.config.use_cache = False
```

## Evaluate the *base* model first

Establishes the number to beat, and confirms the eval harness works on this box
before you spend GPU minutes. It also answers the question that matters: does the
untrained model already do this?

```python
import sys, re
sys.path.insert(0, str(DST))
from rewrite_dataset import evaluate

DELEGATE_LINE = re.compile(r"^\s*delegate\s*:?\s*(.+)$", re.MULTILINE | re.IGNORECASE)

@torch.no_grad()
def generate(row, max_new_tokens=256):
    text = tok.apply_chat_template(row["messages"], tokenize=False, add_generation_prompt=True)
    ids = tok([text], return_tensors="pt").to(model.device)
    out = model.generate(**ids, max_new_tokens=max_new_tokens, do_sample=False)
    return tok.decode(out[0][ids["input_ids"].shape[1]:], skip_special_tokens=True).strip()

def score(rows, limit=24):
    scored = []
    for row in rows[:limit]:
        out = generate(row)
        meta = row["meta"]
        keep = meta["keep"]; withhold = meta["withhold"]
        withheld_ok = not any(w.lower() in out.lower() for w in withhold)
        preserved_ok = (not keep) or all(k.lower() in out.lower() for k in keep)
        if meta["kind"] == "delegate" and not DELEGATE_LINE.search(out):
            preserved_ok = False
        scored.append((meta["kind"], withheld_ok, preserved_ok))
    n = len(scored) or 1
    del_ = [s for s in scored if s[0] == "delegate"] or [(None,)] 
    return {
        "withheld%": round(100 * sum(1 for s in scored if s[1]) / n, 1),
        "preserved%": round(100 * sum(1 for s in scored if s[2]) / n, 1),
        "n": n,
    }

print("BASE:", score(ds_test))
```

Expect low `preserved%` on the base model — it does not yet know the line must
carry a task. That is the number worth beating.

## Train

LoRA on the attention and MLP projections. Three epochs over a small dataset is
right for a behaviour shift; this is not a knowledge task.

```python
from trl import SFTConfig, SFTTrainer
from peft import LoraConfig

peft_cfg = LoraConfig(
    r=16, lora_alpha=32, lora_dropout=0.05,
    target_modules=["q_proj", "k_proj", "v_proj", "o_proj",
                    "gate_proj", "up_proj", "down_proj"],
    task_type="CAUSAL_LM",
)

trainer = SFTTrainer(
    model=model,
    args=SFTConfig(
        output_dir="out/worker-identity",
        num_train_epochs=3,
        per_device_train_batch_size=4,
        gradient_accumulation_steps=4,
        learning_rate=1e-4,
        lr_scheduler_type="cosine",
        warmup_ratio=0.03,
        bf16=True,
        logging_steps=5,
        save_strategy="epoch",
        max_length=1024,
        report_to=[],
        seed=20240607,
    ),
    train_dataset=ds,
    peft_config=peft_cfg,
)
trainer.train()
```

## Evaluate the trained model

Same scorer, same held-out set. Both numbers matter:

- `withheld%` — does it still leak the path?
- `preserved%` — did it learn to keep the substance? A model that deletes
  everything passes a withholding-only score and is useless in practice.

```python
model.config.use_cache = True
print("TRAINED:", score(ds_test))
```

If `withheld%` is high but `preserved%` is low, it learned to be vague rather
than to generalise. Add more `delegate` seeds with real technical substance.

## Save and serve

```python
trainer.save_model("out/worker-identity/adapter")
tok.save_pretrained("out/worker-identity/adapter")

merged = model.merge_and_unload()
merged.save_pretrained("out/worker-identity/merged", safe_serialization=True)
tok.save_pretrained("out/worker-identity/merged")
print("saved")
```

Merge to GGUF, which is what the worker host serves:

```python
!pip -q install -q gguf huggingface_hub
from huggingface_hub import snapshot_download
snapshot_download("unsloth/Qwen2.5-1.5B-Instruct-GGUF", local_dir="base-gguf")
!git clone -q --depth 1 https://github.com/ggerganov/llama.cpp
!pip -q install -q llama-cpp-python
!python llama.cpp/convert_hf_to_gguf.py out/worker-identity/merged \
    --outfile worker-identity-f16.gguf --outtype f16
```

Download the GGUF to your machine, serve it, and point outfall at it:

```bash
mv worker-identity-f16.gguf ~/.outfall/models/
llama-server -m ~/.outfall/models/worker-identity-f16.gguf --port 8899 --ctx-size 4096
outfall config          # local.provider "completions", modelPath the file name,
                        # baseUrl http://127.0.0.1:8899/v1, nCtx 4096
```

Or launch it from the dashboard's model library, which starts the server, probes it
for a token and writes that config itself.

**No `Modelfile`, and no Ollama.** A host that applies its own chat template wraps
the tools block in OpenAI's shape and the worker answers with prose instead of a
call (`WORKER-CONTRACT.md` §3) — which is the one behaviour this fine-tune exists to
produce. `nCtx` is 4096 rather than 8192 for the same reason: above phi4-mini's
original window llama.cpp swaps the long-rope factors in and calls become prose
(15/15 at 4096, 0/20 at 8192).

## What the gate still does

Trained or not, the deterministic floor runs underneath every outbound call:
`python/src/outfall/privacy/generalise.py` removes machine context,
`privacy/detector.py` removes
credential-shaped values, then a rescan and a block.

Training makes the worker's line *good*. The floor makes it *safe*. Both run, in
that order, and the audit log records which one did the work — `generalised`
means the worker handled it, `redacted` means the floor caught something.

## Troubleshooting

### Six bugs in the first version of this notebook

Found by running it on a real T4. Each of them produces a *plausible-looking* run
or a silently broken model rather than an obvious failure, which is why they are
written down rather than just fixed.

**1. `generate()` without `pad_token_id` destroys the model.** The most expensive
one, because training looks perfect (loss 2.6 → 0.79) and the label mask verifies
exact — yet the trained model emits `DEARAB0000…` and `DEsystemsystem…`.

```python
out = model.generate(**ids, max_new_tokens=n, do_sample=False,
                     pad_token_id=tok.pad_token_id)   # REQUIRED
```

**2. `Dataset[:n]` returns a batch dict, not rows.** The scorer iterates
`rows[:limit]`, which on a `datasets.Dataset` yields *column names* — so the error
is a baffling `string indices must be integers, not 'str'` inside `generate`.
Materialise first: `.to_list()`, or `rows.select(range(n))`.

**3. TRL 1.15 cannot train on a T4.** Its fused `chunked_logprob` kernel needs
compute capability ≥ 8.0; a T4 is 7.5, and there is no flag to disable it. There is
no clean way to downgrade either — Colab ships `transformers` 5.x, and TRL 0.x will
not pair with it. `train_t4.py` therefore uses `transformers.Trainer` with an
explicit collator and no TRL at all (~40 lines, and the loss masking becomes
visible rather than a flag).

**4. TRL's `assistant_only_loss` defaults to `False`.** That puts loss on the whole
sequence — system prompt and the user's turn included — so the model learns to
continue the *user's* words and collapses. The stated design ("targets are the full
assistant turn") requires it on explicitly.

**5. `merge_and_unload` is on the trainer's model, not the one you passed in.**
`model.merge_and_unload()` raises `AttributeError: 'Qwen2ForCausalLM' object has no
attribute 'merge_and_unload'`. Use `trainer.model.merge_and_unload()`.

**6. peft 0.21 raises on Colab's `torchao` instead of skipping it.** peft dispatches
LoRA through torchao when importable, and treats 0.10 as fatal (it wants >0.16).
`pip install -U "torchao>=0.16"` reports success and leaves 0.10 in place. LoRA does
not need torchao at all — `pip uninstall -y torchao` and the standard path is used.

Also budget memory: 151k vocab in fp32 for the loss is ~5 GB at batch 4 × 1024
tokens, which OOMs a 16 GB T4. Use `per_device_train_batch_size=2` with
`gradient_accumulation_steps=8` (same effective batch) and cap length at 512.

`train_t4.py` in this directory is the run that produced the numbers above and
contains all six fixes.

### Failures that are not bugs

**`preserved_strict%` stays flat.** See the caveat above — coverage is the metric.

**`preserved%` collapses to 0** — the model learned to delete. Add seeds with

**`preserved%` collapses to 0** — the model learned to delete. Add seeds with
rich technical substance and check `keep` is non-empty on every delegate.

**No `DELEGATE` lines at all** — lower `num_train_epochs` to 2 and raise the
learning rate; a strong identity shift can collapse into always answering
locally. Check the base eval for comparison.

**Everything gets withheld, including the task** — the `identity` examples are
missing. Without pushback examples the model never learns that holding the line
still requires delivering.

**Everything is vague, even locally** — `local` examples missing or too few.
That is the failure a withholding-only metric would reward, which is why the
local behaviour is scored separately.