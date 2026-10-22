# Taking the Phase 2 measurement on Colab

**2026-10-22.** How to run the two-arm grammar measurement
([`ROADMAP.md`](ROADMAP.md) §2) on a free Google Colab T4, and why that is the
right place for it rather than something to do while waiting for a VPS.

This is **inference only** — no training. For the fine-tune, see
[`QUICK-TRAIN.md`](QUICK-TRAIN.md) and [`FAILURES.md`](FAILURES.md): that path
is established on Kaggle and should stay there.

---

## Why Colab, specifically

The measurement has been blocked on hardware for a reason that is not about
speed: **this development machine cannot run an upstream llama.cpp build at
all.** Its CPU is Ivy Bridge — `avx`, `f16c`, `sse4_2`, no AVX2, no FMA — and
every published x64 binary is compiled with AVX2 and FMA, so one would die with
SIGILL on its first kernel. `llama_release.unsupported_reason()` refuses the
download before it starts and names the cmake flags instead.

A Colab runtime is an ordinary AVX2+ x86-64 machine with a T4, so:

- `outfall init` works unmodified — it resolves the CUDA asset from the pinned
  release (`b11724`), proves the binary with `--version` *and* a one-token
  completion, then fetches phi4-mini Q4_K_M and starts a server on it;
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
| network | the release asset (~100 MB) and the GGUF (~2.4 GB) |

## The cells

```python
# 1 · the checkout and uv
!git clone -q https://github.com/6yte96/outfall
%cd outfall/python
!curl -LsSf https://astral.sh/uv/install.sh | sh
!~/.local/bin/uv sync --frozen
```

```python
# 2 · the runtime and the worker, both proved before they are adopted
#     --accelerator cuda is explicit: the probe would pick it anyway, but a
#     silent fallback to the CPU build is the kind of thing that shows up as a
#     mysteriously slow run rather than as an error.
!~/.local/bin/uv run outfall init --accelerator cuda --n-ctx 4096
```

`init` writes the config only on success, and the last thing it does before
writing is ask the server for one token. If that fails you get a sentence and a
log path, not a half-configured machine.

> **`init` does not leave the server running.** It stops it in a `finally`
> (`cli/init.py` → `manager.aclose()` → `llamacpp.stop()`), so when the command
> returns, `~/.outfall/config.json` points at `127.0.0.1:8899` and nothing is
> listening there. Nothing relaunches it either: `outfall serve` builds a
> completion-host client from the config but does not start a `llama-server`,
> and `POST /api/runners/boot` only validates the binary. So after `init` the
> worker reads as **down** until something launches it — see the gap recorded at
> the bottom of this page.

```python
# 3 · bring the worker up, through the product's own launch path rather than a
#     hand-written llama-server command line (which would drift from it).
import secrets, subprocess, time, httpx, json, os

TOKEN = secrets.token_hex(16)   # loopback-only, thrown away with the session
subprocess.Popen(
    ["/root/.local/bin/uv", "run", "outfall", "serve", "--port", "8787", "--api-key", TOKEN],
    stdout=open("/content/serve.log", "wb"), stderr=subprocess.STDOUT, start_new_session=True,
)
h = {"Authorization": f"Bearer {TOKEN}"}
for _ in range(90):
    try:
        if httpx.get("http://127.0.0.1:8787/health", timeout=2).status_code == 200:
            break
    except Exception:
        time.sleep(1)

model = json.load(open(os.path.expanduser("~/.outfall/config.json")))["local"]["modelPath"]
out = httpx.post("http://127.0.0.1:8787/api/runner/launch", headers=h,
                 json={"model": model, "nCtx": 4096}, timeout=900).json()
print(out)                      # {"ok": true, "runner": "llama.cpp", "endpoint": "...:8899/v1"}
assert out.get("ok"), out
```

The launch path probes the server for a token before it adopts it, so an `ok`
here means a worker that actually generates — not just a port that accepted a
connection. Keep `/content/serve.log`; it is where a failure explains itself.

```python
# 4 · the dataset (gitignored — it is built, not committed)
!~/.local/bin/uv run python -m tools.rewrite_dataset.build
!~/.local/bin/uv run python -m tools.rewrite_dataset.validate
```

```python
# 5 · the two arms. Same rows, same host, one flag apart.
!~/.local/bin/uv run python -m tools.rewrite_dataset.evaluate --model worker \
    --provider completions --base-url http://127.0.0.1:8899/v1 | tee /content/baseline.txt
!~/.local/bin/uv run python -m tools.rewrite_dataset.evaluate --model worker \
    --provider completions --base-url http://127.0.0.1:8899/v1 --grammar | tee /content/grammar.txt
```

Save both files off the runtime before the session ends. Per **R24**, keep the
whole output rather than the summary line: the per-row trace is what tells you
*which* rows moved.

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
per **R31** that number stands in [`STATUS.md`](STATUS.md) until this run
replaces it.

Per **R29**, whatever you write down names its runtime: build (`b11724`), host
(llama.cpp CUDA on a T4), model file, `nCtx` 4096, and which arm. The same bytes
score 15/15 at 4096 and 0/20 at 8192, so a number without its runtime is not a
measurement.

And per **R30**: the gap between the arms is the share of the shortfall that was
*shape*. What is left after the grammar is what the fine-tune actually has to
teach — which is the decision this run exists to inform, and the reason to take
it before spending a GPU hour on training.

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
  ([`FAILURES.md`](FAILURES.md) §3). Re-deriving that on a different host would
  be spending the lesson twice.
- **Serving the worker.** Free sessions are reclaimed on idle, and the tunnel
  story is worse than the codespace runner's, which already exists
  (`core/runners/codespace.py`).
