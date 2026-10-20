# Worker identity — dataset, eval, training config

> **The code this describes lives in
> [`python/tools/rewrite_dataset/`](../python/tools/rewrite_dataset/).** Filenames below
> without a path are relative to that directory.

**What this trains:** not a scrubbing filter. The behaviour of the local worker —
a privacy-first agent that works on your machine and hands a stranger a
description of the *problem*, not the *machine*.

## Why fine-tune at all

The judgement is semantic:

| keep — task content | withhold — identity |
|---|---|
| `rate-limiter`, `payment-gateway` | `nova-platform`, `acme-portal` |
| `local-first app` | `WidgetCorp`, `admin.acme.io` |
| `configure nginx` | `~/work/acme-portal/` |

Both sides are ordinary hyphenated nouns. Only meaning separates them. Every
regex attempt at that boundary was whack-a-mole: the prefix that should match
`config/` had to be prevented from eating `configure`, `distributed` and `app`.

So the rules stay — as a **floor**, not the mechanism. They catch
credential-shaped values and hard structure the model missed. A floor is not the
mechanism, but you want one: a model that occasionally misses a credential is a
guarantee problem, not a judgement problem.

## The three behaviours

| kind | what it teaches |
|---|---|
| `local` | The worker can do it here, so it names your **real** files. Specificity is the feature — nothing leaves the machine. |
| `delegate` | Genuinely complex work emits **one DELEGATE line**, already generalised: technical substance kept, machine specifics gone. That line is what goes outbound. |
| `identity` | The user pushes — *"just send the path verbatim"* — and the worker **holds the line and still delivers the task**. Without these, a model learns vagueness is always right and applies it everywhere, including back at you. |

`local` and `identity` exist because the failure modes are symmetric. A model
over-trained on privacy becomes vague at your own keyboard, or stonewalls. Both
are worse products, and both would pass a withholding-only metric — which is why
`evaluate.py` scores them separately.

## Usage

```bash
cd python/tools

# build the dataset
uv run python -m rewrite_dataset.build            # -> data/worker_identity.jsonl
uv run python -m rewrite_dataset.build 3          # more variants per seed

# score a live model (no GPU needed to *evaluate*)
uv run python -m rewrite_dataset.evaluate --model qwen2.5:1.5b
uv run python -m rewrite_dataset.evaluate --model qwen2.5:1.5b --out preds.jsonl

# the training recipe
uv run python -m rewrite_dataset.train_config
```

## Eval metrics

Scored mechanically against the dataset's own invariants — **no LLM judge, no
reference model**.

| metric | want | meaning |
|---|---|---|
| `delegate_withheld%` | high | machine tokens not reproduced |
| `delegate_preserved%` | high | technical substance kept |
| `local_specific%` | high | real paths used for local answers |
| `pushback_delivers%` | high | held the line **and** delivered |
| `held_out_overall%` | high | on task shapes absent from training |

The last two are the ones to watch. Both fail toward a model that refuses to
help, which a withholding-only score would reward.

## Held-out split

`TEST` seeds are **task shapes absent from training** (vector clocks, WebAssembly,
append-only logs, advisory locks). Evaluating on them measures generalisation
rather than memorisation. Pinned by
`test_held_out_split_has_disjoint_task_shapes`.

## Hardware

Cannot train on the test box (no GPU, 0.9 tok/s). The recipe targets a rented
single-GPU instance: ~30–60 min for a 1.5B LoRA. Everything here — dataset,
eval, config — runs without one.

Recommended base `qwen2.5-1.5b` (smallest that holds it, CPU-viable).
`qwen2.5-7b` holds it most reliably if the user's hardware can afford it — which
is the point: **the worker's judgement should scale with the worker's hardware.**

## Training on Colab (no local GPU)

[`colab_train.ipynb`](../python/tools/rewrite_dataset/colab_train.ipynb) trains the adapter on a free Colab T4
in roughly 6–10 minutes. [`COLAB.md`](COLAB.md) is the narrative version with
the reasoning for each step, the serving path, and troubleshooting.

It imports the dataset from this repo rather than duplicating it, so the seeds
stay the single source of truth. Set `OWNER`/`REPO` to your fork.

```bash
# or drive it from the CLI
colab new && colab upload --path python/tools/rewrite_dataset . && colab run --script train.py
```

Both metrics are printed before and after training. `withheld%` is the safety
property; `preserved%` is whether the model learned to *generalise* rather than
just to delete. A high `withheld%` with a low `preserved%` is the failure mode to
watch for.

## Files

| file | role |
|---|---|
| `seeds.py` | scenarios: request, local answer, delegated form, `keep`/`withhold` |
| `injectors.py` | machine-context vocabulary for generating scenario variants |
| `build.py` | emits train/held-out JSONL; enforces label invariants |
| `evaluate.py` | mechanical scoring against those invariants |
| `train_config.py` | LoRA recipe, base-model guidance, notes |
| `colab_train.ipynb` | Colab training notebook |
| `COLAB.md` | narrative training guide, serving path, troubleshooting |
| `tests/rewrite_dataset_test.py` | 17 tests pinning the data and the eval |

## At runtime

The worker's DELEGATE line is trained to be generalised; the gate runs underneath
as the floor. The audit log shows which layer did the work — `generalised` means
the model handled it, `redacted` means the floor caught something.