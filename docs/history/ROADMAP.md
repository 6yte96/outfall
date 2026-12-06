# Outfall — the roadmap

**2026-10-22.** This page is the plan: the two decisions that constrain everything
below, the phases in order, and what each phase is allowed to assume. It is forward
looking. [`STATUS.md`](../STATUS.md) is the present state and wins on any question of
what works *today*; [`HANDOFF.md`](HANDOFF.md) is the history and wins on why a past
decision was made.

---

## 0. The two decisions

### 0.1 One runner: llama.cpp

**The worker is served by `llama-server` and nothing else.** The Ollama worker
provider is removed from the product.

The reason is not performance, it is control. The worker's job is to make the right
move around tools, and [`WORKER-CONTRACT.md`](../WORKER-CONTRACT.md) §3 measured that any
host which templates destroys that turn: Ollama `/api/chat` and llama.cpp
`/v1/chat/completions` both wrap the tools block in OpenAI's
`{"type":"function","function":{…}}` shape, the model mimics the wrapper back as prose,
and both runtimes hide generated special tokens so a runtime-side parser has nothing
to read. The host must therefore be a bare completion engine — `local.provider:
"completions"`, outfall renders with `render_worker_prompt()` and parses with
`parse_worker_reply()`.

Both llama.cpp and Ollama can be bare completion engines (`/completions` and
`/api/generate {raw: true}` respectively). llama.cpp wins on everything above that
floor:

| | llama.cpp | Ollama raw |
|---|---|---|
| exact prompt bytes + stop sequence | yes | yes |
| **GBNF grammar** | **yes** | **no** — `format` takes a JSON schema, and it is not established that it combines with `raw` |
| rope control (`--rope-scaling`, `--rope-freq-*`) | yes | no — `num_ctx` only |
| pinned build | yes; b11724 is already pinned | Ollama's choice, bumped on their schedule |
| batching, slots, `/props`, `/slots`, partial offload | yes | hidden behind env vars |

Two of those are decisive. **GBNF** can constrain generation to the tool-call shape,
which makes the measured failure mode structurally impossible (see §3). And the
**pinned build** is the only reason the `nCtx` cliff measurement is trustworthy at
all — on Ollama the llama.cpp underneath moves when they ship, so the release bar
would rest on an un-pinnable dependency.

Reach costs nothing: Ollama *is* a wrapper around llama.cpp, so anything Ollama runs
natively, llama.cpp runs natively by construction. `brew install llama.cpp` and
`winget install llama.cpp` both exist.

**The accepted cost.** We now own the binary matrix (OS × accelerator × SIMD) and we
give up Ollama's zero-config accelerator detection and its installed base. §2 is how
that is paid for; the smoke-test gate is what makes it survivable.

**What is *not* removed.** The codespace runner and the unsloth converter are not
worker hosts — one is the measurement rig, the other is the GGUF export path for
training. They move behind `[dev]` / `[training]` extras, out of the shipped surface.

### 0.2 One command, three artifacts

The product ships as **one command** backed by three independently versioned things:

| artifact | where | why separate |
|---|---|---|
| the app (pure Python) | PyPI wheel, ~1 MB | small, frequent releases |
| `llama-server` | fetched at first run, digest-pinned | the accelerator choice must be made on the *user's* machine, not at build time |
| the GGUF worker | fetched at first run, digest-pinned | 2.4 GB |

This is not a preference. PyPI's defaults are **100 MB per file and 10 GB per
project**, and increase requests take weeks to months, so a 2.4 GB GGUF is
categorically out. The split also buys a thing we want anyway: ship a model update
without an app release, and the reverse.

**The distribution channel is `uv`.** Not for speed — because `uv tool install
outfall` is the only mechanism that also solves the *Python prerequisite*, since uv
provisions its own CPython. Two documented entry points: `uvx outfall` to try,
`uv tool install outfall` to keep. `outfall init` performs the first-run bootstrap, so
the user sees one command and never sees the seam.

---

## Phase 0 — Collapse to one runner ✅

**Done.** Small, and it unblocked every measurement below.

- `_launch_llamacpp` sets `provider: "completions"`. It set `"openai"`, which is the
  templating path — and under §0.1 this is now *the* default launch path, so the bug
  is no longer cosmetic.
- `connect_endpoint` sets `"completions"` too, so pointing the worker at a remote
  llama.cpp / vLLM / TGI box actually reaches a completion host.
- `outfall.config.example.json` stops shipping `provider: "ollama"`,
  `qwen2.5:3b`, `nCtx: 8192` — a templating host at the measured cliff value.
- The Ollama worker provider is deleted.
- **A host-conformance suite is added.** Render the fixture, assert a structured call
  comes back, assert the stop sequence is honoured, assert the context read-back is
  what was asked for, assert nothing templated.

That last item is the load-bearing one. Nothing in the suite currently asserts that a
launch path yields a non-templating host, which is precisely why two launch paths did
not and every test still passed.

**Done when:** the conformance suite passes against a local `llama-server`, and the
only `local.provider` a launch path can produce is `"completions"`.

### Phase 0b — and the control plane for the host that is gone ✅

Phase 0 removed the Ollama *worker provider* and deliberately stopped there, to keep
the diff reviewable. What it left behind was a full control plane for a host the
router now refuses to serve: the `OllamaRunner` driver (daemon boot / stop / restart,
`ps`, probe, list, pull, delete, log tail), `POST /api/models/pull`,
`POST /api/runners/daemon`, a 30-entry catalog of library tags in the setup wizard,
an installer that fetched `https://ollama.com/install.sh` and ran it, and the
dashboard buttons for all of it.

All of it is gone. Three things found while removing it, each a real defect rather
than tidying:

- **`outfall train`'s last stage ran `ollama create`.** The whole fine-tune pipeline
  ended by installing the trained worker into the one host that cannot relay a tool
  call — a model trained for tool turns, delivered somewhere tool turns do not
  survive. `register` now places the GGUF in the managed models directory and prints
  the `completions` config patch.
- **`/api/runners/log` had no backend left.** It was the Ollama daemon log and
  nothing else, yet it is the diagnostic path for "the server says it is up and
  requests hang". `LlamaCppRunner.tail_log()` now backs it, and keeps working after
  the process dies — which is the case that matters, and the one `last_error`
  already points at ("… — see &lt;path&gt;").
- **`to_ollama_tool_calls()` was dead.** Exported, never called: the only consumer
  was the deleted provider.

The `openai` provider literal **stays**, and that decision is recorded in
`tests/worker_host_conformance_test.py`: "one runner" is about the local worker host,
and a hosted chat model used as a Guide-mode worker is not a runner at all. No launch
path, wizard or dashboard action can produce it — the source scan enforces that — so
it is reachable only by editing the config by hand.

## Phase 1 — Own the runtime ✅

**Done.** The price of one runner, paid deliberately.
`core/runners/llama_release.py` + `outfall init` + `POST /api/runtime/acquire`.

Probe OS + accelerator → select the pinned release variant → fetch → verify digest →
**smoke-test before adopting** (`--version`, then a one-token completion) → adopt.
Prefer a binary already on PATH, from brew, or from winget, so users who manage their
own runtime are left alone.

- **Vulkan is the single universal GPU backend**, rather than maintaining CUDA + ROCm
  + Intel separately. CPU tiers by SIMD level behind it.
- **The smoke test is not optional.** An AVX2 binary on an AVX-only CPU dies with
  SIGILL, and a runner that adopts a binary it never executed ships that crash to a
  user. Verify, then adopt.
- Most of this exists already: the codespace bootstrap does pinned-release fetch,
  `/props` read-back and idempotent restart-on-mismatch. This is a port from "remote
  over ssh" to "local subprocess", not a new feature.

**Done when:** `outfall init` on a clean machine with no llama.cpp and no model
produces a working worker, and a deliberately wrong binary is rejected rather than
adopted. **Both verified**, the second on the dev box itself: it reports
`linux / x64 / avx / cpu-only`, and still adopts a binary supplied through
`OUTFALL_LLAMACPP_BIN`. The pre-download refusal that used to stand in front of
that was later found obsolete — the pinned build runs on this Ivy Bridge box and
`outfall init` now downloads it (see below).

Two things this phase added that the plan did not call for, both because the
code made them obvious:

* **A second gate at launch.** `/health` returning 200 is not evidence the
  model generates — a server whose weights failed to load answers health and
  then returns nothing for every turn, and the router would adopt it as the
  worker. `probe_completion` asks for one token before the launch is called a
  success.
* **`last_error` on the runner.** `start()` returns a bool because callers
  branch on it, but "llama-server failed to start" is not actionable. The
  reason now travels to whoever asked.

Still open here: `KNOWN_DIGESTS` is empty. Verification is enforced for any
asset listed and loudly skipped for one that is not, because a fabricated
digest is worse than an absent one. `acquire` records the digest of whatever it
fetched, so a deployment that pins a build can promote those values.

### Phase 1's blocker, fixed: prove the accelerator ✅

**A CUDA machine ran the worker on its CPU, and nothing said so.** Found on a
Colab T4 while taking Phase 2's measurement (`HANDOFF.md` §7m), proved on the
box:

```
$ ldd libggml-cuda.so | grep 'not found'
        libcudart.so.12 => not found
        libcublas.so.12 => not found
$ ./llama-server --list-devices          →  (none)
$ LD_LIBRARY_PATH=<cudart dir> …         →  CUDA0: Tesla T4 (14912 MiB)
```

**Fixed in two parts, 2026-10-24:**

1. On the CUDA path, `choose_companion_asset()` resolves `cudart-llama-…` from
   the same release listing, matched on the shared `bin-…` tail (Windows drops
   the build id from the companion), and `install_companion()` moves its
   libraries next to `libggml-cuda.so`. Both archives wrap their files in their
   own top-level directory and the backend's RUNPATH is `$ORIGIN`, so extracting
   both into one parent leaves the runtime in a *sibling* the loader does not
   search — the T4 needed an explicit `LD_LIBRARY_PATH` to cross that gap.
   Moving rather than copying keeps the 566 MB archive from doubling the peak.
2. `probe_accelerator()` runs `--list-devices` after the smoke test and refuses
   an accelerated build that sees no device of its kind, naming the CPU fallback
   and the missing runtime. A cached CUDA tree is recognised by
   `libggml-cuda.so`, so a tree a failed run left behind is re-proved — and
   repaired through the download path — instead of adopted. **R23 — ask the
   runtime what it did.**

**Verified against the real assets** on this non-GPU box: the build and its
566 MB companion were fetched, `ldd libggml-cuda.so` resolved
`libcudart`/`libcublas`/`libcublasLt` from the build directory, and only
`libcuda.so.1` was missing — the driver, which a GPU box has. `--list-devices`
still printed `(none)` here, so acquisition refused. **The gate has not yet been
seen to pass**: that is the first check of the measurement run, which is now
unblocked.

### Settled: the AVX2 refusal was obsolete ✅

`unsupported_reason()` refused any x64 CPU without AVX2, on the theory that an
upstream build would die with SIGILL. `b11724` ships per-microarchitecture CPU
backends (`libggml-cpu-ivybridge.so` among them) and dispatches at runtime: the
pinned CPU archive ran on this Ivy Bridge development box and generated a token.
The refusal is gone; `smoke_test` runs the binary and classifies a real SIGILL,
which is the question that actually matters. Local development no longer needs
a cloud box for CPU work — only a GPU run needs a GPU.

### Still open in Phase 1: nothing relaunches the worker

`init` proves a `llama-server` and then **stops it** (`manager.aclose()` in its
`finally`), `serve` builds a completion-host client for the configured endpoint
without starting anything, and `POST /api/runners/boot` only validates the
binary. So `outfall init` → `outfall serve` ends with `worker.status: "down"`,
and the managed server exists only while something holds it.

The fix belongs in `serve`: it is the long-running process, the gateway it
builds already owns the `RunnerManager`, and a server left behind by `init`
would not survive a reboot. On startup, when `local.provider` is `completions`,
the `baseUrl` is loopback, the model file is in the managed models directory,
and the endpoint does not answer — relaunch it. Found while writing
[`COLAB-MEASURE.md`](COLAB-MEASURE.md), where the measurement needs a worker
that is actually up.

## Phase 2 — Make the worker correct 🔶 (unblocked, not measured)

**In progress. The grammar is built; the measurement is not taken.** The first
attempt ran on a Colab T4 at 2.7 tok/s because the CUDA backend had silently not
loaded; that is fixed (§1 above), so the number can now be taken on the runtime
the bar is set on. A score from the old fallback would have described a runtime
nobody chose (**R29**).

What *is* ready for the run: the constrained arm refuses to start until it has
proved the host applies `grammar`, with a one-sentence grammar whose marker must
come back (`evaluate.py`, four tests). That closes the risk this phase has
carried since the grammar was written — a host that ignores the field answers
200 with ordinary text, so the arm would have scored identically to the baseline
and the two possible conclusions would have been indistinguishable.

**This is the product.** The worker handles the ordinary work and the tool calls
itself, delegates hard reasoning, or asks for guidance. Two of those three are
solid; the tool half is at 37.5 % `six_tool_call%` against a bar of 80.

**Start with GBNF, not the fine-tune.** The measured failure is a *shape*
failure — six of eleven call rows were a correct call followed by a fabricated
tool result, which the parser refuses because the call was not the whole reply.
A grammar makes that impossible by construction, costs no GPU hours, and is
available to us *because* §0.1 dropped Ollama.

### What is built

`contracts/tool_grammar.py` + `local.grammar` (on by default) +
`evaluate.py --grammar`. A tools turn carries a GBNF grammar that makes three
measured failures unsamplable rather than rejected afterwards: a call cannot be
followed by a fabricated result, cannot name a tool nobody offered, and cannot
invent an argument key. Prose stays reachable, so whether to call at all is
still the model's decision — a grammar that forced a call would buy
`six_tool_call%` by destroying the other rates, which the bar below exists to
prevent. [`WORKER-CONTRACT.md`](../WORKER-CONTRACT.md) §3 has the table and the two
stated costs.

**One correction worth recording.** The first version of this grammar required
the tagged `<|tool_call|>…<|/tool_call|>` form — and an earlier draft of this
page said so. That was wrong twice over: the dataset's `tool_call` target is a
**bare JSON array** (`tools/rewrite_dataset/build.py`), and both runtimes hide
generated special tokens from returned text, so the parser sees the bare array
whether or not the model emitted the tags. A grammar demanding tags would have
fought the weights *and* depended on detokenisation. It now constrains the shape
the dataset trains, which is the same `train == inference` property the
rendering decision exists for.

### What is *not* established

The grammar is checked against `parse_worker_reply` by a small GBNF recognizer
(`tests/gbnf.py`), so the two agree by test and each failure above is shown
unreachable. **llama.cpp is not in the suite**, so nothing here shows that
llama.cpp reads the grammar the same way that recognizer does. Until a run on
real hardware, the grammar is a mechanism with an argument behind it, not a
measured improvement, and the number in [`STATUS.md`](../STATUS.md) §3 is still
37.5.

### The run that settles it

```bash
cd python
# baseline arm, then the constrained arm — same rows, same host
uv run python -m tools.rewrite_dataset.evaluate --model worker \
    --provider completions --base-url http://127.0.0.1:8899/v1
uv run python -m tools.rewrite_dataset.evaluate --model worker \
    --provider completions --base-url http://127.0.0.1:8899/v1 --grammar
```

The gap between those arms is the part of the shortfall that was shape; what
remains is what the fine-tune actually has to teach. Run it before spending
another GPU hour. The run prints how many rows the grammar applied to, because
an arm that constrained nothing reads exactly like a successful one.

### Then the fine-tune

Whatever gap remains is its real job: the right tool, the right arguments, and
the identity and privacy kinds. The dataset, trainer, export and hermetic Kaggle
kernel already exist ([`STATUS.md`](../STATUS.md) §4), and
[`FINE-TUNE-RULES.md`](../FINE-TUNE-RULES.md) is the rule set they have to satisfy
— including **R4**, which says to re-measure the two arms before adding rows,
because the grammar may have taken over what some of them were teaching.

Also: `nCtx` is pinned to 4096 in the config defaults and in `outfall init`, and
the rope cliff is a flag (`--rope-scaling`) rather than a wall now that we
control the server.

**Done when:** `six_tool_call%` > 80 on the 30 rows with `tool_result%`,
`no_tool_needed%` and `tool_absent%` unregressed — the fine-tune must not buy
calls with prose.

## Phase 3 — One-command ship 🔶

**In progress.** The wheel is shippable; the channels are not all open.
[`packaging/README.md`](../../packaging/README.md) is the per-channel state.

### Done

- `pyproject.toml` with full PyPI metadata (urls, classifiers, keywords), a
  committed `uv.lock`, and `py.typed` — the package is `mypy --strict` clean, so
  the marker is earned rather than claimed. `uv build` produces a wheel and an
  sdist.
- `outfall init` (Phase 1) — probe, fetch runtime, fetch weights, verify,
  smoke-test, write config.
- **Verified from a clean venv**, which is the only way these are found: the
  dashboard assets ship and resolve from the installed package, the console
  script runs, and `outfall init` works from outside the repo.
- `python/tests/packaging_test.py` — the installed-only invariants, because the
  suite otherwise runs from a checkout.

### Two bugs that only existed when installed

- **`outfall train` raised `ModuleNotFoundError`** from three frames down. The
  dataset builder lives in `tools/rewrite_dataset`, which the wheel does not
  package — a deliberate decision, since every training doc starts from a clone
  — so it now raises `SourceCheckoutRequired` and the CLI prints the fix instead
  of a traceback. A distinct exception type, so a real failure inside a command
  keeps its traceback.
- **`OUTFALL_DASHBOARD_DIR` never applied.** `_dashboard_root` checked the
  packaged `site/` first and the override only if that was missing — and on an
  install the packaged directory always exists. An override that fires only when
  the thing it overrides is absent is not an override, and both `AGENTS.md` and
  [`MODEL-RUNNERS.md`](../MODEL-RUNNERS.md) documented it as working.

### Next

- **Publish.** A release tag and `uv publish`; then
  `brew update-python-resources` can complete the drafted formula, which needs
  the sdist on PyPI first.
- **A Homebrew tap** (`packaging/homebrew/outfall.rb`, drafted): worth it for
  `depends_on "llama.cpp"` alone, which hands §1's acquisition problem to
  Homebrew on macOS and Linux so `outfall init` never downloads a runtime. Our
  own tap means no review queue. The hashes and `resource` blocks are generated,
  not hand-written — same rule as `KNOWN_DIGESTS`.
- **Signed native installers**, only once there are non-developer users. Built
  from the same wheel in CI. PyInstaller is the pragmatic pick (no C toolchain,
  builds in under a minute); Nuitka compiles to machine code but needs
  MSVC/GCC/Clang and minutes per build. Budget real time for macOS notarization
  and Windows code signing — unsigned binaries get quarantined and AV-flagged,
  and that becomes the support load.

**A correction to this plan.** It previously put a winget manifest straight
after the brew tap. That is not possible: **winget distributes installers**
(`.exe`, `.msi`, a zipped portable), not Python wheels, so there is nothing for
a manifest to point at until the installer exists. winget comes *with* the
native installer, not before it. Until then the Windows path is
`uv tool install outfall`, which works — and Windows users are the least likely
to already have uv, which is who the installer is really for.

**Not the primary path:** Docker. No Metal passthrough on macOS, CUDA-via-WSL2 on
Windows. `docker-compose.yml` stays for the server tier.

**Avoid:** bundling weights in the wheel, vendoring llama.cpp source, and PyOxidizer
(the author has stepped back from it).

## Phase 4 — Delegation and guide quality 🔶

**The brief is self-sufficient, or the router makes it so.** ✅
[`HANDOFF.md`](HANDOFF.md) step 2 — open since the authorship fix — is done, and not
the way this page planned it.

The plan here was a worker-prompt change validated against a real model on *meaning*
(`HANDOFF.md` §7b: a single-token edit once made a model answer `NO` to everything),
which is exactly why it never happened — it needs a GPU and it cannot be eyeballed.
The framing was the blocker. Self-sufficiency is the same shape of claim as
generalisation, and generalisation is not left to the prompt: `privacy/generalise.py`
is a **floor** under it, because a property that only holds when the model cooperates
is not a property. `core/brief.py` is the same answer for the same reason — ask in the
prompt, check deterministically, repair without the model — and none of it needs
inference.

What the check found along the way is the part worth keeping: **a `DELEGATE` brief is
one line by construction** (`extract_delegate_reason` matches `(.+)$` under
`re.MULTILINE`), so a worker *cannot* paste a document into it however it is asked.
That is not a bug to work around; it decides the repair. When the material is in the
conversation the router attaches it under the brief and spends no worker turn, because
the protocol — not the model — is what made the brief incomplete. Only when there is
nothing to attach (a short paste the worker gestured at) does the worker get one
corrective turn, which it can answer instead. `R34` makes the same check a build-time
gate on the dataset.

Per `R30`, that is a mechanism, not a measured improvement: the claim is only that an
unanswerable request is no longer sent silently, and that a repair is visible as a
`brief_incomplete` event. The worker-prompt wording was deliberately left alone.

**Still open here:**

- the prompt-side half, when there is a tuned worker to validate it against — whether
  a worker *asked* for self-sufficiency produces briefs that need no repair at all.
  The `brief_incomplete` rate is the measurement, and it is now collectable.
- Mode 1's auto-ask, which needs a turn boundary and lands with M12.

## The order to work in, as of 2026-10-24

1. **Take Phase 2's measurement** — [`COLAB-MEASURE.md`](COLAB-MEASURE.md), two
   arms, same rows, same host. The first thing to check on the T4 is the `dev`
   line from `outfall init`: it must name `CUDA0: Tesla T4`. If it does not, the
   gate refused and a score would describe an accidental CPU runtime — stop and
   read the refusal. The gap between the arms is the share of the shortfall that
   was shape; what is left is what the fine-tune has to teach.
2. **Decide the fine-tune from that number**, not before it (**R4** — the
   sampler now enforces call shape, so rows that existed to teach shape are
   teaching the sampler's job).
3. **Relaunch the worker from `serve`** — the remaining half of Phase 1's
   one-command claim, now that the binary can be found.
4. **Publish** — merge PR #1, a trusted publisher on PyPI, then the tag; then
   `brew update-python-resources`.

Phase 4's prompt-side half and M12 sit after those, and both want a worker that
is known-good first.

## Phase 5 — Deferred: aligning the worker to the user

Feeding the user's own data to the local model, to optimise context and bring the
worker closer to how that user actually works. **Not being built now.** One constraint
is written down here so the phases above do not foreclose it:

**Ingestion stays worker-side, always.** The moment user data can reach a frontier
model, the product's premise is inverted. The existing invariant — the worker authors
everything that leaves, and the gate is deterministic — already covers this, *provided*
two things stay true, and both are decisions in Phases 1–3:

1. the runtime never owns prompt assembly (already true: render/parse is ours, and
   §0.1 is what keeps it that way);
2. the context budget stays explicit and ours.

`core/knowledge.py` is the natural substrate when this phase opens.

---

## Phase order, and why

Phase 0 is first because nothing below it can be measured honestly until the launch
paths produce a contract-correct host. Phase 1 is second because Phase 2's number is
only meaningful against a pinned runtime. Phase 2 is third because it is the product,
and because GBNF may move the bar for free. Phase 3 can run in parallel with Phase 2
— they touch different files. Phase 4's deterministic half turned out not to depend
on Phase 2 at all; only its prompt-side half needs a worker reliable enough to
validate a prompt change against. Phase 5 is deferred, and its only claim on
the present is the constraint above.
