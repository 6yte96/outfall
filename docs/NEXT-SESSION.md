# Pick this up here

**2026-10-23.** The brief for whoever carries this forward — a person or a cold
session. Read this page, then [`STATUS.md`](STATUS.md) for state and
[`ROADMAP.md`](ROADMAP.md) for the plan. [`HANDOFF.md`](HANDOFF.md) §7m is the
detail behind everything below.

---

## Where the work is

| | |
|---|---|
| branch | `one-runner-llamacpp`, 15 commits ahead of `master` |
| PR | [6yte96/outfall#1](https://github.com/6yte96/outfall/pull/1) — **CI green**, ready to merge |
| suite | **782 passed**, `ruff` clean, `mypy --strict` clean |
| the worker's number | **37.5 `six_tool_call%`**, unchanged. Nothing has re-measured it, so per **R31** it stands |

Phases 0, 0b, 1 and 4 are done. Phase 2's mechanism (the GBNF grammar) is built
but **not measured**. Phase 3's wheel is shippable but **not published**.

## The one thing blocking everything else

**A CUDA machine runs the worker on its CPU, silently, about twenty times too
slowly** — and that was found by trying to take Phase 2's measurement on a
Colab T4. The measurement cannot be taken until it is fixed, because a number
measured on an accidental CPU runtime describes nothing (**R29**).

It is diagnosed to the bottom, with evidence. From the T4:

```
$ ldd libggml-cuda.so | grep 'not found'
        libcudart.so.12 => not found
        libcublas.so.12 => not found

$ ./llama-server --list-devices
Available devices:
  (none)

$ LD_LIBRARY_PATH=<cudart dir> ./llama-server --list-devices
Available devices:
  CUDA0: Tesla T4 (14912 MiB, 14807 MiB free)
```

llama.cpp's CUDA build ships `libggml-cuda.so` but **not** the CUDA runtime it
links against. Upstream publishes that separately, as
`cudart-llama-<build>-bin-<os>-cuda-<ver>-<arch>`, and expects both archives
unpacked into the same directory. `llama_release.acquire()` fetches only the
build, `dlopen` of the CUDA backend fails, and llama.cpp falls back to CPU
**without an error** — the server starts, answers, produces tokens, and passes
the smoke gate at 2.7 tok/s instead of ~50.

### What to do about it, in order

1. **Fetch the companion archive for CUDA targets.** `_ASSET_PREFERENCE` already
   names the accelerator for each pattern, so when the chosen accelerator is
   `cuda`, resolve `cudart-llama-…` from the same release listing and unpack it
   into the same tree. It is ~560 MB, so only on the CUDA path, and only once
   per build (the cache is keyed by build).
2. **Make the gate assert the accelerator, not just a token.** This is the
   deeper lesson and the more valuable half: `classify_smoke` proves the binary
   runs and `probe_completion` proves it generates, and a CPU fallback passes
   both. `llama-server --list-devices` prints exactly what is usable, so the
   gate should require a CUDA/Metal/Vulkan device whenever an accelerated asset
   was chosen, and say so plainly when it falls back. **R23 — ask the runtime
   what it did.** The same class of lie as the silently-ignored Kaggle GPU flag
   in [`FAILURES.md`](FAILURES.md).
3. **Then take the measurement** — [`COLAB-MEASURE.md`](COLAB-MEASURE.md) is the
   runbook, rewritten from the run that actually happened, and the constrained
   arm now refuses to start until it has proved the host honours `grammar`.

## A hypothesis worth ten minutes

The build tree contains per-microarchitecture CPU backends:

```
libggml-cpu-ivybridge.so   libggml-cpu-haswell.so   libggml-cpu-sandybridge.so
libggml-cpu-sse42.so       libggml-cpu-skylakex.so  libggml-cpu-x64.so        …
```

`llama_release.unsupported_reason()` refuses to download on any x64 CPU without
AVX2, on the grounds that "upstream x64 builds are compiled with AVX2 and FMA,
and a downloaded binary would die with SIGILL on its first kernel". **That may
no longer be true**: llama.cpp now dispatches to a CPU backend matching the
host, and `libggml-cpu-ivybridge.so` is in the archive — which is exactly this
development machine's microarchitecture.

If it holds, the refusal is wrong and local development stops needing a cloud
box at all. Test it directly: download the pinned CPU archive on the dev box,
run `./llama-server --list-devices` and a one-token completion. If it works,
`unsupported_reason()` should test the binary rather than predict from CPU
flags — the acquisition layer already has a smoke gate for exactly that kind of
question.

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
`colab stop -s outfall-measure` when done; it is free-tier, so nothing is
burning, but an idle GPU session is still an idle GPU session.

## Two decisions already made, so they are not reopened by accident

- **`local.provider: "openai"` stays.** "One runner" is about the local worker
  host; a hosted chat model used as a Guide-mode worker is not a runner. Pinned
  with its reasoning in `tests/worker_host_conformance_test.py`.
- **The worker prompt was deliberately not changed** in Phase 4. A prompt edit
  needs validating against a real model on *meaning* (`HANDOFF.md` §7b), and
  the deterministic floor in `core/brief.py` does not.
