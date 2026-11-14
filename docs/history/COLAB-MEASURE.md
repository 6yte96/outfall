# Taking the Phase 2 measurement on Colab

**2026-10-22.** How to run the two-arm grammar measurement
([`ROADMAP.md`](ROADMAP.md) §2) on a free Google Colab T4, and why that is the
right place for it rather than something to do while waiting for a VPS.

This is **inference only** — no training. For the fine-tune, see
[`QUICK-TRAIN.md`](../QUICK-TRAIN.md) and [`FAILURES.md`](../FAILURES.md): that path
is established on Kaggle and should stay there.

---

## Why Colab, specifically

The measurement needs a GPU, and this development machine has none — its CPU is
Ivy Bridge (`avx`, `f16c`, `sse4_2`, no AVX2, no FMA). It can run the CPU build
now (the old AVX2 refusal was removed once `b11724` proved to dispatch to
`libggml-cpu-ivybridge.so`), but a CPU-only score is not the number the bar is
set on (**R29**).

A Colab runtime is an ordinary x86-64 machine with a T4, so:

- `outfall init` works unmodified — it resolves the CUDA asset and the
  `cudart-llama-…` runtime from the pinned release (`b11724`), proves the binary
  with `--version`, a one-token completion **and** `--list-devices`, then fetches
  phi4-mini Q4_K_M and starts a server on it;
- the whole measurement is 30 rows × 2 arms. It is minutes of a free session,
  not hours of a paid one;
- it answers the open question cheaply — see **the probe** below.

So the VPS is not a prerequisite for the number. It is a prerequisite for
*serving* the worker, which is a different job.

## What it needs from the session

| | |
|---|---|
| runtime | GPU · T4 is plenty (phi4-mini Q4_K_M is ~2.4 GB, so it offloads fully) |
| a checkout | **required** — the dataset builder lives in `python/tools/rewrite_dataset` and is deliberately not in the wheel, so `outfall train`/`evaluate` from an installed wheel exits 2 with that message |
| `nCtx` | **4096, and do not raise it.** Above phi4-mini's `rope.scaling.original_context_length` llama.cpp swaps the long-rope factors in and tool calls come back as prose — measured 15/15 at 4096, 0/20 at 8192. `outfall init` defaults to 4096 |
| network | the release asset (~165 MB), its CUDA runtime companion (~566 MB, only if the first probe sees no GPU) and the GGUF (~2.4 GB) |

## The cells

These are what actually ran, on a `Tesla T4, 15360 MiB · avx2+fma · 2 cores ·
70 GB free`. Six corrections to the first draft of this page are folded in, each
of which cost a round trip:

| the draft said | reality |
|---|---|
| `git clone` the repo | it is **private**, so the clone asks for a username and fails. Upload the source instead — a GitHub token does not belong in a VM |
| `~/.local/bin/uv` | the installer puts it at **`/usr/local/bin/uv`** on this image |
| config at `~/.outfall/config.json` | `init` writes **`./outfall.config.json`**, the first candidate in the search order, relative to where it ran |
| the worker on port 8899 | `launch` takes a **free ephemeral port** (49231 here). The port lives in the config's `baseUrl` |
| drive the worker through `outfall serve` | the gateway is fine, but Colab reaps process groups when a cell ends and this took three attempts. `setsid nohup` on `llama-server` is one line and cannot be reaped |
| minutes | **~6 minutes of setup**: 165 MB runtime, 2.4 GB GGUF, and `llama-server` needs ~120 s to load the model on 2 vCPUs |

```python
# 1 · the source. Build the tarball locally first:
#     tar czf outfall-src.tgz --exclude=.venv --exclude=__pycache__ \
#         --exclude=dist --exclude=worker-t4 --exclude=tools/data python/
#     colab upload -s <session> outfall-src.tgz /content/outfall-src.tgz
import subprocess
sh = lambda c, cwd=None: print(subprocess.run(c, shell=True, cwd=cwd, capture_output=True,
                                              text=True).stdout[-400:])
sh("mkdir -p /content/outfall && tar xzf /content/outfall-src.tgz -C /content/outfall "
   "--strip-components=1")
sh("curl -LsSf https://astral.sh/uv/install.sh | sh")
sh("/usr/local/bin/uv sync --frozen", cwd="/content/outfall")
```

```python
# 2 · the runtime and the worker, both proved before they are adopted
!cd /content/outfall && /usr/local/bin/uv run outfall init --accelerator cuda --n-ctx 4096
```

`init` writes the config only on success. Before writing, it asks the server for
one token **and** asks the runtime which devices it sees. On a T4 the line to
check is:

```
        dev  CUDA0: Tesla T4 (14912 MiB, 14807 MiB free)
```

If that line is absent, or says `(none)`, **stop** — the CUDA backend did not
load, acquisition refused the build, and any score taken afterwards would
describe a CPU runtime (**R29**). The refusal names the missing piece; it is
usually the cudart companion, which `init` fetches and installs automatically.

`init` then **stops** that server (see the gap below), so the next cell starts
one that stays up.

```python
# 3 · the worker, detached. setsid keeps it outside the kernel's process tree,
#     so a finished cell cannot reap it.
import glob, subprocess, time, httpx

binary = glob.glob("/root/.outfall/runtime/llama.cpp/*/**/llama-server", recursive=True)[0]
model = glob.glob("/root/.outfall/models/*.gguf")[0]
subprocess.run("pkill -f llama-server; sleep 2", shell=True)
subprocess.run(f"setsid nohup {binary} -m {model} --port 8899 --ctx-size 4096 -ngl -1 "
               f"> /content/llama.log 2>&1 < /dev/null &", shell=True)
for i in range(300):
    try:
        if httpx.get("http://127.0.0.1:8899/health", timeout=2).status_code == 200:
            print(f"healthy after {i}s"); break
    except Exception:
        time.sleep(1)
else:
    print(open("/content/llama.log").read()[-1500:])
```

```python
# 4 · the dataset (gitignored — it is built, not committed)
!cd /content/outfall && /usr/local/bin/uv run python -m tools.rewrite_dataset.build
!cd /content/outfall && /usr/local/bin/uv run python -m tools.rewrite_dataset.validate
```

```python
# 5 · the two arms. Same rows, same host, one flag apart.
!cd /content/outfall && /usr/local/bin/uv run python -m tools.rewrite_dataset.evaluate \
    --model worker --provider completions --base-url http://127.0.0.1:8899/v1 \
    | tee /content/baseline.txt
!cd /content/outfall && /usr/local/bin/uv run python -m tools.rewrite_dataset.evaluate \
    --model worker --provider completions --base-url http://127.0.0.1:8899/v1 --grammar \
    | tee /content/grammar.txt
```

Pull both files off the runtime (`colab download`) before the session ends. Per
**R24**, keep the whole output rather than the summary line: the per-row trace is
what says *which* rows moved.

## The probe that makes the second arm mean something

The constrained arm sends `grammar` in the `/v1/completions` body. A host that
does not implement that field answers **200 with ordinary text** — so a run
against it scores exactly like the baseline, and "the grammar changed nothing"
becomes indistinguishable from "the grammar was never applied".

`evaluate.py` now refuses to let that happen. Before scoring a single row, the
`--grammar` arm sends one request whose grammar has exactly one sentence in its
language (`root ::= "ZEBRA9"`). If that string does not come back, the run stops:

```
  grammar support: honoured (constrained output: 'ZEBRA9')
```

```
  grammar support: the host ignored `grammar` — a grammar whose only sentence is
  'ZEBRA9' returned 'The capital of France is Paris.' The constrained arm would
  score identically to the baseline, so this run would measure nothing.
```

This is **R21** — probe before the expensive part — applied to the one
assumption the whole phase rests on. It is pinned by four tests in
`tests/rewrite_dataset_test.py` covering honoured, ignored, rejected and
unreachable.

## Reading the result

The bar is `six_tool_call%` **> 80** with `tool_result%`, `no_tool_needed%` and
`tool_absent%` unregressed. Stock phi4-mini on llama.cpp measured **37.5**, and
per **R31** that number stands in [`STATUS.md`](../STATUS.md) until this run
replaces it.

Per **R29**, whatever you write down names its runtime: build (`b11724`), host
(llama.cpp CUDA on a T4), model file, `nCtx` 4096, and which arm. The same bytes
score 15/15 at 4096 and 0/20 at 8192, so a number without its runtime is not a
measurement.

And per **R30**: the gap between the arms is the share of the shortfall that was
*shape*. What is left after the grammar is what the fine-tune actually has to
teach — which is the decision this run exists to inform, and the reason to take
it before spending a GPU hour on training.

## Three bugs this trip found

All three were unreachable from the development box at the time, because
`unsupported_reason()` refused the download before any of this code ran. A T4
hit all three inside ten minutes.

1. **Every GPU machine downloaded NVIDIA's CUDA runtime instead of llama.cpp.**
   The release ships `cudart-llama-…-bin-ubuntu-cuda-12.8-x64.tar.gz` beside
   `llama-…-bin-ubuntu-cuda-12.8-x64.tar.gz`; identical tails, the cudart
   archive sorts first and holds no `llama-server`. 566 MB, then
   `✗ … unpacked but contains no llama-server`. The patterns are now anchored on
   `^llama-…-bin-`, and the real 36-asset listing of `b11724` is a test fixture —
   the synthetic one had no `cudart-` entry, which is why the suite was green.
2. **`outfall init` was the only thing that could see its own work.** It adopts
   the binary it proved by calling `use_binary()` on its own runner, so a
   gateway started afterwards found nothing and answered a launch with "no
   llama-server binary — … or run `outfall init`" to someone who had just run
   it. `LlamaCppRunner.binary` now falls back to the acquired runtime cache.
3. **The worker was saved as a 64-character hash.** Hugging Face resolves a
   `.gguf` link to a CDN path whose basename is the blob SHA-256, and the
   destination came from the final hop. Named from the requested URL now.

A fourth finding from that trip — **the CUDA build served on the CPU, silently**
— was fixed on 2026-10-24: acquisition fetches the `cudart` companion, installs
its libraries beside the backend, and refuses a build that `--list-devices` says
cannot see its GPU. [`HANDOFF.md`](HANDOFF.md) §7n has the evidence.

## A gap this page uncovered

Writing cell 3 is what surfaced it: **nothing in the product brings up the
worker that `init` configured.** `init` proves a server and then stops it;
`serve` builds a client for the configured endpoint without starting anything;
`/api/runners/boot` validates the binary only. The managed server exists solely
while something holds it — `init` (briefly) or `POST /api/runner/launch`.

So the documented sequence `outfall init` → `outfall serve` ends with
`worker.status: "down"`, which is also what the Phase 0b live smoke test showed
and what I read at the time as "no server running, expected".

The fix belongs in `serve`, not in `init`: the gateway is the long-running
process, it already owns the `RunnerManager`, and a worker launched by `init`
would not survive a reboot anyway. On startup, when `local.provider` is
`completions`, the `baseUrl` is loopback, the model file is in the managed
models directory, and the endpoint does not answer — relaunch it. That is
"adopt what `init` prepared", and it is the last piece of Phase 1's
one-command claim. Not written yet; recorded here and in
[`ROADMAP.md`](ROADMAP.md) §1 rather than assumed.

## What Colab is not good for here

- **The fine-tune.** Kaggle's T4 session is the proven path, with ten traps
  already paid for and probes standing in front of each
  ([`FAILURES.md`](../FAILURES.md) §3). Re-deriving that on a different host would
  be spending the lesson twice.
- **Serving the worker.** Free sessions are reclaimed on idle, and the tunnel
  story is worse than the codespace runner's, which already exists
  (`core/runners/codespace.py`).
