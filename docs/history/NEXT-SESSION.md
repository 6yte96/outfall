# Pick this up here

**2026-10-29.** The brief for whoever carries this forward — a person or a cold
session. Read this page, then [`STATUS.md`](../STATUS.md) for state and
[`ROADMAP.md`](ROADMAP.md) for the plan. The permission-boundary evidence is
[`DEMO-2026-10-28.md`](DEMO-2026-10-28.md); the history behind it is
[`HANDOFF.md`](HANDOFF.md) §7o.

---

## Where the work is

| | |
|---|---|
| branch | **`architecture`**, **21 commits ahead of `master` / `origin/master`, not pushed** |
| stack | it sits on `one-runner-llamacpp` (17 commits). [PR #1](https://github.com/6yte96/outfall/pull/1) is still **open** |
| suite | **920 passed**, `ruff` clean, `mypy --strict` clean (79 source files) |
| the worker's number | **37.5 `six_tool_call%`**, unchanged. Nothing has re-measured it, so per **R31** it stands |
| demo evidence | delegated run kept **90.56 %** of a 4,574-char task local; worker-only and private runs crossed nothing ([`DEMO-2026-10-28.md`](DEMO-2026-10-28.md)) |

The three commits on top of the stack are:

1. `251eab8` — the delegation permission boundary (`core/handover.py`,
   `privacy/crossing.py`, private tasks, local-only tool relay).
2. `5dfb8c1` — docs and capabilities for the local-only tool route.
3. `f5810fd` — test cache isolation (`tests/conftest.py`), after `outfall init`
   exposed that the suite was reading the developer's cached runtime.

Phases 0, 0b, 1 and 4 are done. Phase 2's mechanism (the GBNF grammar) is built
but **not measured**. Phase 3's wheel is shippable but **not published**.

## What just landed — the permission boundary

The worker still authors the only task text that leaves, but authorship is no
longer the only check:

- **No handover, no crossing.** Empty, whole-task and over-4,000-char handovers are
  refused. There is no fallback to the conversation, even when the worker is
  missing, the gate blocks, or the ledger cannot be written.
- **A thin slice, not a document.** Material attached under a brief is capped at a
  quarter of the private task and 4,000 chars total. A brief that points at
  material with nothing attachable gets one corrective turn.
- **Recorded before it happens.** `privacy/crossing.py` writes an owner-only
  prepared record with the exact sanitized payload before every provider call, then
  a result record. An unwritable ledger blocks the crossing.
- **Private is absolute.** `x-outfall-private: true`, `{"outfall": {"private":
  true}}` or `privacy.defaultPrivate` means no sanitizer, no teacher, no provider —
  even when the worker fails.
- **Tool turns stay local.** Remote tool relay is retired. The harness conversation
  is the private task, so a tools request runs on the local worker; an explicit
  remote tools target returns 400.

The real runs are in [`DEMO-2026-10-28.md`](DEMO-2026-10-28.md). Read the caveats
there before quoting the cost numbers: the remote was free, pricing was a
configured stand-in, and the answer dominated both cost columns.

## What to do, in order

1. **Push `architecture` and open a PR stacked on #1** (base
   `one-runner-llamacpp`), or merge #1 first and rebase. Run the suite before
   pushing; it is green locally.
2. **Merge #1, then the permission-boundary PR.** The boundary is the product
   promise; it should not sit in an unpushed branch.
3. **Do the Saturday demo (2026-10-31).** The evidence and the method are ready in
   [`DEMO-2026-10-28.md`](DEMO-2026-10-28.md). For a live run, start the worker and
   gateway, send the same delegated request, and show the response's `outfall`
   summary (`keptFraction`, `tokensCrossed` vs `tokensFull`, `costCrossed` vs
   `costFull`, latency) beside the crossing ledger. The free-model constraint is
   real: the OpenRouter key has **0 credits**, so only `:free` models work;
   `cohere/north-mini-code:free` worked but is a reasoning model that needs token
   headroom, and `google/gemma-4-26b-a4b-it:free` returned 429.
4. **Take Phase 2's measurement** — [`COLAB-MEASURE.md`](COLAB-MEASURE.md) is the
   runbook. Two arms, same rows, same host. The first thing to check on the T4 is
   the `dev` line from `outfall init`: it must name `CUDA0: Tesla T4`. If it does
   not, the gate refused — read the refusal, do not score anything.
5. **Decide the fine-tune from that number**, not before it (**R4** — the sampler
   now enforces call shape, so rows that existed to teach shape are teaching the
   sampler's job).
6. **Publish** — after the merge, the PyPI trusted publisher and tag, then
   `brew update-python-resources`.

Phase 4's prompt-side half and M12 sit after those, and both want a worker that is
known-good first.

## What needs you, not the code

- **Merge PR #1, then the stacked permission-boundary PR.**
- **Rotate the OpenRouter key used for the demo.** It was read from `api.txt` for
  the run and then scrubbed from the saved config, but the key itself still exists
  in the dashboard. The account has no paid credits; rotate it before the demo.
- **PyPI**: configure a trusted publisher for `6yte96/outfall` (workflow
  `release.yml`, environment `pypi`), then `git tag v0.2.0 && git push origin
  v0.2.0`. The workflow refuses a tag that disagrees with `pyproject.toml`.
- **Then** `brew update-python-resources` to finish the formula (needs the sdist on
  PyPI first).
- **The fine-tune** stays on Kaggle; ten traps are already paid for there with
  probes in front of each ([`FAILURES.md`](../FAILURES.md) §3).

## The CUDA blocker, in one paragraph

A CUDA machine used to run the worker on its CPU, silently, about twenty times too
slowly. Both halves of the fix landed on 2026-10-24: acquisition fetches the
`cudart` companion and **moves** its libraries beside `libggml-cuda.so`, and the
gate asks `--list-devices` after the smoke test, refusing an accelerated build
that cannot see its device. The real `b11724` assets were first exercised on a
non-GPU box, where the gate correctly refused with `(none)`. On **2026-11-10** the
Colab cell ran the same gate on a T4 and it **accepted `CUDA0: Tesla T4`** before
serving a token ([`DEMO-2026-11-10.md`](DEMO-2026-11-10.md)). The remaining
unmeasured half is the dashboard's own acquisition path accepting on a CUDA host.

## The Colab session, if it is still alive

`colab sessions` → `outfall-demo` (T4, 2026-11-10). It holds Ollama 0.40.16 with
`qwen3.5:0.8b`, `:2b` and `:4b`, a llama.cpp `b11724` CUDA tree under
`/content/outfall-worker`, and cloudflared. The gateway reaches it through a
cloudflared quick tunnel; the tunnel's Host header must be rewritten to
`127.0.0.1:11434` (`--http-host-header`) or Ollama answers 403. The repo is
**private**, so the VM got its source by upload, not by clone — do not put a
GitHub token on it.

The demo runbook, the measured numbers, and the 0.8B/2B/4B brief comparison are in
[`DEMO-2026-11-10.md`](DEMO-2026-11-10.md). `colab stop -s outfall-demo` when done;
it is free-tier, so nothing is burning, but an idle GPU session is still an idle GPU
session.

## Decisions already made, so they are not reopened by accident

- **`local.provider: "openai"` stays.** "One runner" is about the local worker
  host; a hosted chat model used as a Guide-mode worker is not a runner. Pinned
  with its reasoning in `tests/worker_host_conformance_test.py`.
- **The worker prompt was deliberately not changed** in Phase 4. A prompt edit
  needs validating against a real model on *meaning* (`HANDOFF.md` §7b), and the
  deterministic floor in `core/brief.py` does not.
- **Remote tool relay stays retired.** A tool turn is the harness's conversation,
  not a worker-authored handover, so it runs locally. A remote tools target is a
  400, not a silent downgrade. Do not "restore" the old relay path to make a tool
  turn faster.
- **Private is a promise, not a preference.** A private task never reaches the
  sanitizer or a provider, even when the worker fails. Do not add a "private but
  fall back if stuck" path.
