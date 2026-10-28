# Pick this up here

**2026-10-24.** The brief for whoever carries this forward — a person or a cold
session. Read this page, then [`STATUS.md`](STATUS.md) for state and
[`ROADMAP.md`](ROADMAP.md) for the plan. [`HANDOFF.md`](HANDOFF.md) §7m is the
trip that found the blocker; §7n is the fix.

---

## Where the work is

| | |
|---|---|
| branch | `one-runner-llamacpp`, 17 commits ahead of `master` |
| PR | [6yte96/outfall#1](https://github.com/6yte96/outfall/pull/1) — **CI green**, ready to merge |
| suite | **816 passed**, `ruff` clean, `mypy --strict` clean |
| the worker's number | **37.5 `six_tool_call%`**, unchanged. Nothing has re-measured it, so per **R31** it stands |

Phases 0, 0b, 1 and 4 are done. Phase 2's mechanism (the GBNF grammar) is built
but **not measured**. Phase 3's wheel is shippable but **not published**.

## The blocker is fixed

**A CUDA machine ran the worker on its CPU, silently, about twenty times too
slowly.** Both halves of the fix landed on 2026-10-24:

1. **The CUDA runtime is fetched and installed beside the backend.** Acquisition
   resolves `cudart-llama-…` from the same release listing (matched on the
   `bin-…` tail, because Windows drops the build id from the companion's name),
   then **moves** its libraries next to `libggml-cuda.so`. Unpacking both
   archives into one parent is not enough: each wraps its files in its own
   top-level directory, and the backend's RUNPATH is `$ORIGIN` — the sibling
   directory is not searched.
2. **The gate asserts the accelerator, not just a token.** After `--version` and
   a completion, an accelerated build is asked `--list-devices`; if it sees no
   device of the kind it was chosen for, it is refused with a plain explanation
   instead of adopted. A cached CUDA tree is recognised by `libggml-cuda.so` and
   gets the same question, so a bad cache from an earlier run is repaired rather
   than reused.

Evidence, from the real `b11724` assets on this (non-GPU) box:

```
$ ldd libggml-cuda.so | grep -E 'cudart|cublas|libcuda'
        libcudart.so.12  => <build dir>/libcudart.so.12
        libcublas.so.12  => <build dir>/libcublas.so.12
        libcublasLt.so.12 => <build dir>/libcublasLt.so.12
        libcuda.so.1     => not found          ← the NVIDIA driver; a T4 has it

$ llama-server --list-devices
Available devices:
  (none)                                      ← correct here, so adoption refused
```

The CUDA build and its 566 MB companion were downloaded by the product's own
`acquire()`, and the libraries resolved from the build directory. What has **not**
been seen yet is the gate *passing* — that needs a GPU, and it is the first thing
the measurement run does.

**The AVX2 refusal is gone too.** `b11724`'s CPU build ran on this Ivy Bridge
box (`avx`, no AVX2/FMA), loaded a model and generated a token. Upstream now
ships per-microarchitecture CPU backends and dispatches at runtime, so
`unsupported_reason()` no longer predicts from `/proc/cpuinfo`; `smoke_test`
runs the binary and classifies a real SIGILL.

## What to do, in order

1. **Take Phase 2's measurement** — [`COLAB-MEASURE.md`](COLAB-MEASURE.md) is the
   runbook. Two arms, same rows, same host. The first thing to check on the T4 is
   the `dev` line from `outfall init`: it must name `CUDA0: Tesla T4`. If it does
   not, the gate refused — read the refusal, do not score anything.
2. **Decide the fine-tune from that number**, not before it (**R4** — the sampler
   now enforces call shape, so rows that existed to teach shape are teaching the
   sampler's job).
3. **Relaunch the worker from `serve`** — the remaining half of Phase 1's
   one-command claim (`ROADMAP.md` §1).
4. **Publish** — merge PR #1 first; then the PyPI trusted publisher and tag, then
   `brew update-python-resources`.

Phase 4's prompt-side half and M12 sit after those, and both want a worker that
is known-good first.

## What needs you, not the code

- **Merge PR #1.**
- **PyPI**: configure a trusted publisher for `6yte96/outfall` (workflow
  `release.yml`, environment `pypi`), then `git tag v0.2.0 && git push origin
  v0.2.0`. The workflow refuses a tag that disagrees with `pyproject.toml`.
- **Then** `brew update-python-resources` to finish the formula (needs the sdist
  on PyPI first).
- **The fine-tune** stays on Kaggle; ten traps are already paid for there with
  probes in front of each ([`FAILURES.md`](FAILURES.md) §3).

## The Colab session, if it is still alive

`colab sessions` → `outfall-measure` (T4). It holds a checkout at
`/content/outfall`, the acquired runtime and the 2.4 GB GGUF under
`/root/.outfall/`, and a built dataset. The repo is **private**, so the VM got
its source by upload, not by clone — do not put a GitHub token on it.

Its cache predates this fix, so the first `outfall init` there will see the CUDA
build, find no device, refuse the cached tree, and fetch the build plus the
companion once (~730 MB). That is the repair path working; after it, the `dev`
line must show the T4. `colab stop -s outfall-measure` when done; it is
free-tier, so nothing is burning, but an idle GPU session is still an idle GPU
session.

## Two decisions already made, so they are not reopened by accident

- **`local.provider: "openai"` stays.** "One runner" is about the local worker
  host; a hosted chat model used as a Guide-mode worker is not a runner. Pinned
  with its reasoning in `tests/worker_host_conformance_test.py`.
- **The worker prompt was deliberately not changed** in Phase 4. A prompt edit
  needs validating against a real model on *meaning* (`HANDOFF.md` §7b), and
  the deterministic floor in `core/brief.py` does not.
