# Failure ledger

Every trap this path has already paid for, what it looked like from the outside, and
the rule that now stands in front of it. **This is the file to read before touching the
Kaggle train/publish path**, because the expensive part of a mistake here is not the
mistake — it is the hour of GPU, the day of a stale artifact, or the fine-tune that was
thrown away at the last step.

Three docs, three jobs: [`STATUS.md`](STATUS.md) is *where the product is*,
[`history/HANDOFF.md`](history/HANDOFF.md) §7k is *the narrative of how it got there* (dates,
measurements, which run), and this file is *the rules*. Product-side failures that are
not about this path are in [`WORKER-MODES.md`](WORKER-MODES.md) §5 (delegation
authorship, which was wrong once while every test passed) and `history/HANDOFF.md` §8.

---

## 0. What a mistake costs here

| cycle | cost |
|---|---|
| one kernel version | 10–40 min queue + **21 min training** + ~25 min merge/convert/quantise. A version that dies still exposes `/kaggle/working` — the adapter from a failed version was downloaded and reused — but only what reached disk before the failure |
| one publish | minutes to upload, plus however long the served version lags behind. A bad version is public |
| one codespace scoring run | boot, 2.5 GB model download, 30 rows on a 16 GB box |

So a probe that costs five seconds is worth a paragraph of explanation, and an
unverified assumption is worth a re-run.

---

## 1. The traps, by where they bit

### 1.1 The sandbox

**1. There was no network at all.** The first version died in
`AutoTokenizer.from_pretrained`. A separate probe kernel confirmed it: DNS fails for
every host, including the pip index — the account was unverified. The run went
**hermetic** instead: weights from a Kaggle *model* mount, tools from a Kaggle dataset,
source from a dataset snapshot of `git ls-files`.
*Rule:* do not put a download on the kernel path. If you need to know what the sandbox
can reach, spend a minute on a probe kernel, not an afternoon on a theory.

**2. The GPU flag is a request, not a fact.** A GPU-flagged kernel booted on **4 CPU
cores** and said nothing. The plan's CPU branch then chose fp32 for a 3.8B base — ~15 GB
of weights, about a day per epoch.
*Now:* the plan prints what it actually got (`machine 4 cores, 31GB RAM, GPU 15GB`),
`TrainPlan.params_b` carries the size, and `cell_01` **refuses to start** a ≥1.5B base on
CPU. *Rule:* print the runtime you were given, and refuse early rather than fail late.

**3. A Kaggle dataset stores symlinks as 0-byte files.** The loader said
`libllama-common.so.0: file too short` about a file that was present and "the right
name". *Now:* `cell_01` rebuilds soname links from the real siblings
(`rebuilt 10 soname links`), and the tool tree ships as an archive so the libs are real
files with real sizes. *Rule:* a dataset mount is not a filesystem; anything depending on
inode identity needs a repair step, and the repair has to run before the binary is
called.

**4. An exit code is not a result.** `llama-quantize --help` exits **1** on a working
binary. `kaggle datasets create` exits **0** on a title collision. Both were believed, in
opposite directions.
*Now:* every probe asserts on *content* — the quantiser must print `usage:`, a successful
publish must say `upload successful` or `is being created`, the converter must import
cleanly — never on the return code alone. *Rule:* read the output you got, not the number
it came with.

### 1.2 The training recipe

**5. `torch.cuda.is_bf16_supported()` answers "can CUDA emulate it".** A T4 printed
`precision bfloat16` on a card that has no bf16, because Turing can *emulate* it. *Now:*
the plan reads `torch.cuda.get_device_capability(...).major >= 8`, pinned by
`test_the_bf16_probe_asks_the_device_not_the_emulation_flag`.
*Rule:* ask the device what it is, not the library what it might do.

**6. torchao 0.10 is below peft's 0.16 floor, and peft raises instead of skipping it.**
`ImportError: Found an incompatible version of torchao. Found version 0.10.0, but only
versions above 0.16.0 are supported`, out of `dispatch_torchao` inside
`get_peft_model` — for a **plain LoRA** that uses no quantized adapters at all.
*Now:* `cell_00` uninstalls anything below 0.16 and then **proves a LoRA builds** on a
one-layer model. It is removed, not upgraded: a newer torchao pins a newer torch, and pip
would replace Kaggle's CUDA build with a CPU wheel.
*Rule:* inside someone else's image, never let pip resolve torch. Uninstall the import
that is not needed rather than moving the thing underneath you.

**7. Three OOMs at the same number.** `14.33 GiB` allocated of `14.56 GiB`, at batch 2,
at batch 2 with checkpointing, and at batch 1 with checkpointing — and the trainer died on
the first backward every time. The identical number across configurations was the finding:
the batch was never the variable. Instrumenting the trainer then showed the weights were
fp16 (7.67 GB) and the base was frozen (`trainable 23.1M of 3.86B`) exactly as planned, and
the backward still asked for **+6.6 GB**. A 3.8B model with a 200k vocabulary does not fit
a 15.6 GB card in fp16 at *any* batch size.
*Now:* `TrainPlan.load_in_4bit` loads the base **nf4 4-bit for training** — measured
`2.89GB` instead of 7.67 GB — and the export still merges into an **fp16** base, so the
shipped GGUF is unchanged. The plan prints the decision
(`precision float16 (base loaded nf4 4-bit; the export is fp16)`), pinned by
`test_a_big_base_on_a_16gb_card_checkpoints_activations`.
*Rule:* when the same number comes back whatever you change, the thing you are changing
is not the thing that matters. Measure the terms before picking a lever.

**8. `prepare_model_for_kbit_training` upcasts every fp16 parameter to fp32.** For this
model that is a 200064 × 3072 `lm_head` — 2.46 GB put straight back on the card the 4-bit
loading had just made room on. *Now:* the trainer does the two parts it actually needs
(fp32 layer norms; `enable_input_require_grads` so a checkpointed frozen base reaches the
first LoRA layer) and lets `get_peft_model` freeze the base.
*Rule:* a helper named after your situation may do more than your situation needs. Read
it before it costs a run.

**9. A worker's context is part of the worker.** phi4-mini produced the canonical call
**15/15** at `n_ctx 4096`, prose **0/3** at 4097, prose **0/20** at 8192 — llama.cpp swaps
Phi's long-rope factors above the original window (`docs/MODEL-RUNNERS.md`).
*Now:* 4096 is the default and the task ledger says so when more is requested.
*Rule:* for a small model the serving window is a property of the weights, not a knob.

### 1.3 Publishing

**10. `kaggle datasets version` skips directories by default.** Verbatim, once, between
192 uploads: `Skipping folder: llama-b11724; use '--dir-mode' to upload folders`. The
version it published held **3 files (5.6 KB) instead of 192 (18 MB)** — no libraries, no
converter package.
*Now:* the tool tree ships as one `tools.zip` with a single `tools/` root (Kaggle
extracts an uploaded archive, keeping the root and storing symlinks as real files), and
`kaggle/_publish.sh` passes `-r tar` for the datasets it owns.
**And the sharper lesson:** the rule was already written in `_publish.sh` and
`publish_dataset.sh` comments — the tools dataset was published by calling the raw CLI
instead of the helper, so the guard never ran.
*Rule:* **publish only through `kaggle/_publish.sh`.** A dataset with no publish script is
a bug to fix before it is a thing to upload.

**11. `create` exits 0 on a collision.** The helper used to wrap it in `if ! out=$(…)`,
which never fires, and the verify step then blessed whatever version was already on
Kaggle — a stale source snapshot stayed "verified" for a day.
*Now:* the check is **positive**. The negative form — "fail if the output mentions an
error" — read `Metadata file not found: dataset-metadata.json` as a pass and returned 0
having published nothing: same false green, one layer down.

**12. A collision pattern that matched a validation error.** A bare `title` also matches
`Subtitle length must be between 20 and 80 characters`, so a subtitle validation error was
read as "title taken" and sent down the republish-under-a-fresh-title path — three uploads
to learn the subtitle was two characters too long. *Now:* exact patterns
(`already in use by a dataset`), and the 20–80 bound is checked locally before upload.

**13. `kaggle datasets files` paginates.** Page 1 holds 20 entries and the source tree
starts after it, so `| grep pyproject` reported nothing for a dataset that had uploaded
perfectly — an hour went into "fixing" a dataset that was never broken.
*Now:* verify by **download**.

**14. A version can serve stale bytes while looking right.** 71 source files is 71 in
every version ever published, so a file *count* passed while a kernel trained on last
week's code. *Now:* every file is compared byte-for-byte against the staged tree, and the
loop re-downloads until the version being served is the one just published.

**15. A push with unchanged notebook content can come back as the same version number.**
Observed, not documented by Kaggle. So "it pushed version N" is not evidence the cells
changed. *Rule:* change the source snapshot first (the kernel imports from it), verify the
snapshot by download, and treat the notebook as packaging.

**16. `find | sort | head -1` under `set -o pipefail`.** `head` closes the pipe, the
pipeline reports 141, and `set -e` kills the script — for a file that was found. And
`sort` picks the **f16** over the Q4 when both exist, which is the 7.7 GB file the host
cannot load. *Now:* a name-ordered loop that prefers `*Q4_K_M.gguf`.

**17. Staging in `/tmp` is a trap on this machine.** `/tmp` is a 3.6 GB tmpfs, and a
hardlink cannot cross filesystems, so a 2.5 GB GGUF got *copied* into RAM-sized space.
*Now:* staging happens beside `$OUT`, where hardlinks work.

**18. The output budget is real.** `/kaggle/working` is saved as the notebook's output
under a 20 GB cap, and the export peaked near 17.7 GB with f16 **and** merged present.
*Now:* only `out/` is staged; the f16 and the merged model are deleted, because merged is
reproducible from the adapter plus the base.

**19. Metadata is a claim.** One publish described the artifact as a P100 Q4_K_M build
when neither was guaranteed. *Now:* the description says what the run measured, the GGUF
is chosen deterministically, and the publish script refuses to ship a half worker (no
`eval.json`, no `worker_identity.jsonl`, no adapter).

### 1.4 Export

**20. The converter imports a package its own release does not ship.** b11724's
`convert_hf_to_gguf.py` opens with `from conversion import (…)`; `conversion/` exists in
the repository at that tag (103 files) and **not** in the binary release the tool dataset
was built from. The failure arrived at the last step:

```
ModuleNotFoundError: No module named 'conversion'
  File "/kaggle/working/tools/convert_hf_to_gguf.py", line 18
```

*Cost:* the whole run — 21 minutes of training plus its score — and the adapter, because
the notebook had not written any output yet.
*Now:* the tool tree ships as one archive that contains the package, and `cell_01` runs
`convert_hf_to_gguf.py --help` in the **first minute**; it imports everything before
printing usage, so a missing package costs a queue slot instead of a fine-tune.
*Rule:* every script the run calls after training gets a probe before training. And the
converter's dependency was in the *repository*, not the release — "the archive has the
script" is not "the archive has what the script imports".

**21. The merged directory described its tokenizer in a language the converter does not
speak.** `conversion/phi.py` takes the byte-level BPE path only when
`tokenizer_config.json` exists *and* names `GPT2Tokenizer`; otherwise it goes looking for
a sentencepiece `tokenizer.model`:

```
ValueError: Error: Missing /kaggle/working/worker/merged/tokenizer.model
```

The base model's own file *does* say `GPT2Tokenizer`. The merged directory's does not,
because `tok.save_pretrained()` rewrote it with the name of whatever class the installed
transformers uses. *Cost:* another whole run — training, eval, and the export.
*Now:* `_make_merged_convertible()` copies the base model's own `tokenizer_config.json`
over the rewritten one when the tokenizer is a BPE with `tokenizer.json` and no
sentencepiece model, `export_gguf()` refuses before the converter runs if that still is not
`GPT2Tokenizer`, and `cell_01` asks the runtime what its save writes in the first minute.
*Rule:* an artifact built for a consumer must be described in the consumer's terms. And the
inverse of trap 20: here the *files were all present* and the **description** was wrong —
so a probe must read the description, not just check that the files exist.

### 1.5 Serving and scoring

**22. The port forward is an in-process asyncio child.** `up()` owns it, so `up()` and
the evaluation have to share one process; a second process finds no endpoint.
*Rule:* the thing that opens the tunnel is the thing that uses it.

**23. A warm host can serve the previous file.** A codespace that already has a model
keeps serving it; a restart is the only way to change the weights. *Now:* `up()` reads
`/props` back, restarts on a `servedModel` mismatch, and a new `modelId` means a new
filename means a new download. The scoring script **refuses to score** when `servedModel`
is not the requested file.
*Rule:* never score a model you have not identified.

---

## 2. How we failed, not what failed

The entries above are bugs. These are the habits that produced them, and they are the ones
that recur.

- **We documented a cause before measuring it.** `STATUS.md` trap 7 asserted why the
  backward OOM'd. The instrumented run showed every assumption in that sentence was
  correct and the cause was the one thing the sentence did not say. Two docs had to be
  corrected. *Rule:* "reproduced" is not "explained" — write the measurement, or write
  "not known yet".
- **We hid the line that mattered by piping.** `| tail -4` on the dataset version output
  dropped `Skipping folder:` from a 192-line upload log. *Rule:* for anything that
  publishes, save the full output and grep it. `tail` is for humans, not for evidence.
- **We trusted a listing instead of the artifact.** Paginated listings and stable file
  counts both went green on wrong or stale content. *Rule:* verify the bytes the consumer
  will read — download it and compare.
- **We trusted a flag or a library's self-report.** The GPU flag, the bf16 probe, and a
  bare exit code each said something that was not true of the runtime. *Rule:* ask the
  runtime what it did.
- **We bypassed the guard we had already written.** The directory-skipping lesson was in
  a script comment; the raw CLI path went around it. *Rule:* if a step has a helper, the
  helper is the only way in.
- **We assumed a failed run had lost its artifact.** After the fourth kernel died at the
  export, a retrain was queued on the theory that the adapter had died with the notebook.
  It had not: `worker/adapter` downloaded from the **errored** version — 103 MB, adapter and
  tokenizer — and was usable. *Rule:* before repeating the expensive work, look for the
  artifact; `kaggle kernels output` serves the working directory of a failed version too.
- **We wrote the cheap evidence last.** `eval.json` was produced by the *export* cell, so a
  run that died at export lost its numbers while keeping its adapter. *Rule:* write each
  result as soon as it exists, not in the last cell.

---

## 3. The probes that now stand in front of the expensive part

| probe | cost | born from | where |
|---|---|---|---|
| device name + capability printed, dtype from capability | instant | traps 2, 5 | `worker_train.plan_model`, `cell_00` |
| torchao < 0.16 removed, then a LoRA builds on a 1-layer model | seconds | trap 6 | `cell_00_install.py` |
| soname links rebuilt | instant | trap 3 | `cell_01_validate.py` |
| `llama-quantize --help` must print `usage:` | instant | trap 4 | `cell_01_validate.py` |
| `convert_hf_to_gguf.py --help` must import cleanly | instant | trap 20 | `cell_01_validate.py` |
| CPU + ≥1.5B plans refuse to start | instant | trap 2 | `cell_01_validate.py` |
| tokenizer save writes a class the converter knows, or the base model's file does | instant | trap 21 | `cell_01_validate.py` |
| publish output: positive success text, subtitle bounds, exact collision | instant | traps 10–12 | `kaggle/_publish.sh` |
| dataset verify by download + bytes | ~1 min | traps 13, 14 | `publish_dataset.sh`, `publish_worker.sh` |
| `servedModel` read-back before scoring | instant | trap 23 | `codespace.py` + the scoring harness in §7k's runbook |

---

## 4. Before you push a kernel

1. Gate green: `uv run pytest`, `ruff check`, `mypy src`.
2. Source snapshot published **and byte-verified** (`kaggle/publish_dataset.sh`); the
   notebook imports from it, not from this tree.
3. Tool mount verified **by download**: `tools/conversion/__init__.py` and
   `tools/llama-b11724/llama-quantize` are there with plausible sizes.
4. Notebook rebuilt after any cell edit (`python3 kaggle/worker_kernel/build.py`) — the
   push sends the `.ipynb`, not the `.py`.
5. Every binary or script the run calls **after** training has a `--help` probe **before**
   training.
6. Read the plan the log prints — device, precision, checkpointing, batch, parameters —
   before reading the loss.
7. Know what the run writes and when. If it can die after training, it must write the
   adapter first.
8. Count the output: stage `out/` only, delete f16 and merged.

---

## 5. Open gaps

- **There is no `kaggle/publish_tools.sh`.** Raising the tools dataset still goes through
  the raw CLI, which is the exact path that lost the tree (trap 10). The recipe for
  writing it: download `llama-b11724-bin-ubuntu-x64.zip` and the `conversion/` package
  from tag `b11724`, zip the tree under one `tools/` root, publish through
  `_publish.sh`, verify by download.
- **The fourth run's eval scores are gone** with the notebook. The adapter was recovered
  (`kaggle kernels output` on an errored version carries `/kaggle/working`), but `eval.json`
  was written by the export cell — after the scores existed — so the numbers survive only as
  a log line. That is exactly the "write cheap evidence last" habit in §2.
- **The tool mount has no automated content check beyond `cell_01`'s probes**, which run
  per training run rather than at publish time — so a bad mount costs a queue slot, not an
  hour.
- **The tuned-vs-stock scoring harness is a scratch script outside the repo** (in `/tmp`,
  which is a 3.6 GB tmpfs that empties on reboot). That is trap 17's trap, applied to the
  tooling itself; it belongs in `python/tools/` before anyone relies on it twice.
