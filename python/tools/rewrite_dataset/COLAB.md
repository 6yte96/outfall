# Train the alone-router worker identity — Colab notebook

Shapes **who the worker is** rather than scrubbing its output. The worker runs on
the user's machine and, when it escalates, hands an external model a description
of the *problem* — not of the *machine*.

Runs on a free Colab T4 in roughly 6–10 minutes for a 1.5B LoRA. No local GPU
needed.

## What you get

A LoRA adapter plus the merged model, ready to serve:

```bash
ollama create alone-worker -f Modelfile          # see the last cell
alone-router serve                              # point local.modelPath at it
```

## Before you start

The notebook needs the dataset. Either push this repo to a fork and substitute
your username below, or upload the files with the sidebar.

<a target="_blank" href="https://colab.research.google.com/github/6yte96/alone-router/blob/master/python/tools/rewrite_dataset/colab_train.ipynb"><img src="https://colab.research.google.com/assets/colab-badge.svg" alt="Open in Colab"/></a>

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
OWNER, REPO, REF = "6yte96", "alone-router", "master"

!pip -q install -q "transformers>=4.44" peft trl datasets accelerate bitsandbytes

import subprocess, sys, pathlib
DST = pathlib.Path("alone_src")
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

Merge to GGUF for Ollama. `llama.cpp` is the practical path:

```python
!pip -q install -q gguf huggingface_hub
from huggingface_hub import snapshot_download
snapshot_download("unsloth/Qwen2.5-1.5B-Instruct-GGUF", local_dir="base-gguf")
!git clone -q --depth 1 https://github.com/ggerganov/llama.cpp
!pip -q install -q llama-cpp-python
!python llama.cpp/convert_hf_to_gguf.py out/worker-identity/merged \
    --outfile worker-identity-f16.gguf --outtype f16
```

Download to your machine, build the model, and point alone-router at it:

```bash
ollama create alone-worker -f Modelfile
alone-router config          # set local.modelPath to "alone-worker"
```

`Modelfile`:

```
FROM ./worker-identity-f16.gguf
PARAMETER temperature 0.2
PARAMETER num_ctx 8192
```

## What the gate still does

Trained or not, the deterministic floor runs underneath every outbound call:
`privacy/generalise.py` removes machine context, `privacy/detector.py` removes
credential-shaped values, then a rescan and a block.

Training makes the worker's line *good*. The floor makes it *safe*. Both run, in
that order, and the audit log records which one did the work — `generalised`
means the worker handled it, `redacted` means the floor caught something.

## Troubleshooting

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