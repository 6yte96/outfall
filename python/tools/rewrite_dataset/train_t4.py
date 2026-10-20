"""Train the outfall worker identity — T4-safe, TRL-free.

Why not TRL: trl 1.15's SFT path routes the loss through a fused kernel that
needs compute capability >= 8.0 (a T4 is 7.5), it defaults
`assistant_only_loss=False` -- which trains the model to continue the *user's*
turn and collapses it to garbage -- and the 0.x line cannot be paired with the
transformers 5.x that ships here. Rather than pin a mutually incompatible stack,
drop TRL: `transformers.Trainer` plus an explicit collator is ~40 lines and the
loss masking is then visible rather than a flag.

Loss lands ONLY on the assistant turn. That is the design in `docs/COLAB.md`:
"targets are the full assistant turn, so the loss only lands on what the worker
should say."
"""

import json
import re
import sys

import torch
from peft import LoraConfig, get_peft_model
from torch.utils.data import Dataset as TorchDataset
from transformers import AutoModelForCausalLM, AutoTokenizer, Trainer, TrainingArguments

sys.path.insert(0, "rewrite_dataset")
from rewrite_dataset import build

BASE = "Qwen/Qwen2.5-1.5B-Instruct"
tok = AutoTokenizer.from_pretrained(BASE)
if tok.pad_token is None:
    tok.pad_token = tok.eos_token

model = AutoModelForCausalLM.from_pretrained(
    BASE, dtype=torch.bfloat16, device_map="auto", attn_implementation="sdpa")
model.config.use_cache = False

ex = build.generate(seed_count_multiplier=4)
train_ex = [e for e in ex if e.split == "train"]
test_ex  = [e for e in ex if e.split == "test"]


def encode(example):
    """Tokenise prompt+completion; mask the prompt out of the loss."""
    prompt_msgs = [m for m in example.messages if m["role"] != "assistant"]
    prompt_text = tok.apply_chat_template(
        prompt_msgs, tokenize=False, add_generation_prompt=True)
    full_text = prompt_text + example.target + tok.eos_token

    prompt_ids = tok(prompt_text, add_special_tokens=False).input_ids
    full_ids = tok(full_text, add_special_tokens=False).input_ids
    labels = [-100] * len(prompt_ids) + full_ids[len(prompt_ids):]
    return {"input_ids": full_ids[:512], "labels": labels[:512]}


class SFTData(TorchDataset):
    def __init__(self, examples):
        self.rows = [encode(e) for e in examples]

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, i):
        return self.rows[i]


def collate(batch):
    """Right-pad, mask both attention and labels on the pad."""
    width = max(len(b["input_ids"]) for b in batch)
    input_ids, labels, attn = [], [], []
    for b in batch:
        pad = width - len(b["input_ids"])
        input_ids.append(b["input_ids"] + [tok.pad_token_id] * pad)
        labels.append(b["labels"] + [-100] * pad)
        attn.append([1] * len(b["input_ids"]) + [0] * pad)
    return {
        "input_ids": torch.tensor(input_ids, dtype=torch.long),
        "labels": torch.tensor(labels, dtype=torch.long),
        "attention_mask": torch.tensor(attn, dtype=torch.long),
    }


train_ds = SFTData(train_ex)
print(f"train {len(train_ds)}  held-out {len(test_ex)}", flush=True)

# Sanity: the loss must have something to learn on, and it must be the
# assistant's tokens. Assert it before spending GPU minutes.
row = train_ds[0]
n_labelled = sum(1 for x in row["labels"] if x != -100)
assert 0 < n_labelled < len(row["input_ids"]), f"bad label mask: {n_labelled}/{len(row['input_ids'])}"
print(f"sanity: {n_labelled}/{len(row['input_ids'])} tokens supervised", flush=True)

# ---------------------------------------------------------------- base eval
DELEGATE_LINE = re.compile(r"^\s*delegate\s*:?\s*(.+)$", re.MULTILINE | re.IGNORECASE)


@torch.no_grad()
def generate(m, messages, max_new_tokens=200):
    text = tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
    ids = tok([text], return_tensors="pt").to(model.device)
    out = m.generate(**ids, max_new_tokens=max_new_tokens, do_sample=False,
                     pad_token_id=tok.pad_token_id)
    return tok.decode(out[0][ids["input_ids"].shape[1]:], skip_special_tokens=True).strip()


def score(m, examples, limit=24, want=False):
    rows, samples = [], []
    for e in examples[:limit]:
        msgs = [x for x in e.messages if x["role"] != "assistant"]
        out = generate(m, msgs)
        keep, withhold = e.keep, e.required_absent
        withheld_ok = not any(w.lower() in out.lower() for w in withhold)
        preserved_ok = (not keep) or all(k.lower() in out.lower() for k in keep)
        if e.kind == "delegate" and not DELEGATE_LINE.search(out):
            preserved_ok = False
        rows.append((e.kind, withheld_ok, preserved_ok))
        samples.append((e.kind, out))
    n = len(rows) or 1
    per = {}
    for kind in ("delegate", "identity", "local"):
        sel = [r for r in rows if r[0] == kind]
        if sel:
            per[kind] = {"n": len(sel),
                         "withheld%": round(100 * sum(1 for r in sel if r[1]) / len(sel), 1),
                         "preserved%": round(100 * sum(1 for r in sel if r[2]) / len(sel), 1)}
    res = {"withheld%": round(100 * sum(1 for r in rows if r[1]) / n, 1),
           "preserved%": round(100 * sum(1 for r in rows if r[2]) / n, 1),
           "n": n, "per_kind": per}
    return (res, samples) if want else (res, None)


base, base_samples = score(model, test_ex, want=True)
print("\nBASE:", json.dumps(base), flush=True)
for kind, out in base_samples[:3]:
    print(f"  [{kind}] {out[:120]!r}", flush=True)

# ------------------------------------------------------------------ train
lora = LoraConfig(r=16, lora_alpha=32, lora_dropout=0.05,
                  target_modules=["q_proj", "k_proj", "v_proj", "o_proj",
                                  "gate_proj", "up_proj", "down_proj"],
                  task_type="CAUSAL_LM")
pm = get_peft_model(model, lora)
# Gradient checkpointing needs the embedding output to require grad, or
# the LoRA-only backward has nothing to propagate into.
pm.enable_input_require_grads()
pm.print_trainable_parameters()

args = TrainingArguments(
    output_dir="out/worker-identity",
    num_train_epochs=3,
    # bf16 logits for a 151k vocab at bs4 x 1024 needs ~5GB before backward.
    # Halve the micro-batch, double accumulation: same effective batch, fits a T4.
    per_device_train_batch_size=2,
    gradient_accumulation_steps=8,
    gradient_checkpointing=True,
    learning_rate=1e-4,
    lr_scheduler_type="cosine",
    warmup_steps=2,
    bf16=True,
    logging_steps=5,
    save_strategy="epoch",
    report_to=[],
    seed=20240607,
    remove_unused_columns=False,
)
trainer = Trainer(model=pm, args=args, train_dataset=train_ds, data_collator=collate)
trainer.train()
print("\nTRAINING DONE", flush=True)

# ------------------------------------------------------------ trained eval
model.config.use_cache = True
pm.config.use_cache = True
trained, trained_samples = score(pm, test_ex, want=True)
print("TRAINED:", json.dumps(trained), flush=True)
for kind, out in trained_samples[:8]:
    print(f"  [{kind}] {out[:140]!r}", flush=True)

with open("scores.json", "w") as fh:
    json.dump({"base": base, "trained": trained}, fh, indent=2)

# ------------------------------------------------------------------- save
pm.save_pretrained("out/worker-identity/adapter")
tok.save_pretrained("out/worker-identity/adapter")
merged = pm.merge_and_unload()
merged.save_pretrained("out/worker-identity/merged", safe_serialization=True)
tok.save_pretrained("out/worker-identity/merged")
print("SAVED", flush=True)
