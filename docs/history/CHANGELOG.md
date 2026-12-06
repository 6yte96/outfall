# Changelog

All notable changes to outfall are tracked here. Format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow
[SemVer](https://semver.org/).

## [Unreleased]

### Added — an opt-in reasoning switch for thinking models

`local.reasoningEffort` and a provider's `reasoningEffort` are forwarded as
`reasoning_effort`; Ollama maps `"none"` to `think: false`. A thinking model on
the worker or the provider leg can otherwise spend its whole output budget on
hidden reasoning and return empty `content` while the call looks successful — a
delegated task then reports "no specialist answered" for no visible reason.
Unset by default, so a host that does not know the field never receives it.
Pinned by `providers_test.py::test_reasoning_effort_is_opt_in` and the provider
round-trip in `providers_api_test.py`.

### Fixed — remote markdown renders in the dashboard chat

A remote answer is markdown, and the chat body printed it as text, so headings,
lists, tables and code fences arrived as plain punctuation. The SPA now has a
small dependency-free renderer for the safe subset (headings, emphasis, lists,
tables, fenced and inline code, blockquotes, links). It escapes the answer
first, so model output cannot inject HTML, and turns a link into an anchor only
for `http(s)`, `mailto` and relative targets. It formats while the answer
streams, throttled to avoid re-parsing thousands of characters per token.
Pinned by `dashboard_test.py::test_the_chat_renders_remote_markdown`.

### Fixed — a reload cannot be served yesterday's dashboard

The SPA is edited in place, so `app.js` keeps its URL. `cache-control: no-cache`
still let a proxy (or a tab that never revalidated) serve the old bytes after a
change. The HTML now stamps `/dashboard/app.js?v=<mtime>` and
`/dashboard/styles.css?v=<mtime>`, and assets are `no-store, no-cache,
must-revalidate, max-age=0` with `Pragma: no-cache`. One hard reload clears the
old page; after that a normal reload gets the new URL whenever a file changes.

### Fixed — Usage keeps refreshing while it is open

The Usage tab loaded the request log once on tab switch and then showed that
snapshot until the user pressed refresh or left and came back, so a new remote
call left the provider share and the call count frozen. It now polls every 5 s
while the tab is visible (the same pattern as Audit), and stops when another tab
is open or the document is hidden.

### Fixed — Usage counts calls, not requests; provider share is a share

A delegated request writes two request-log entries — one local worker call and
one remote call — and the Usage tab labelled their sum "requests"/"turns", so one
delegated turn looked like two. The Provider share bars were scaled to the
busiest provider rather than to the total, which made one provider always read as
100 %. The labels now say **calls**, the route mix says local/remote calls, and
each provider shows its percentage of remote calls (the percentages sum to 100).
The underlying `summarise_usage()` numbers were already correct; only the view
was wrong.

### Fixed — a dead worker endpoint no longer looks alive

`stats()` repeated the flag set at load time, so a Colab tunnel that had been
recycled still reported `ready` and the next request failed with a 530. The
status endpoint now probes the worker (`GET /models`, 3 s timeout, cached for
10 s) and reports `error` with the reason; the dashboard shows `unreachable` in
the Worker panel and header. The Worker tab also pre-fills the endpoint editor
with the current base URL and sends `nCtx` on connect, so changing a dead tunnel
is an edit-and-connect rather than a hunt through Config. Pinned by
`local_providers_test.py`, `completion_host_test.py` and
`dashboard_test.py::test_status_probes_the_worker_endpoint`.

### Fixed — a settings save no longer deletes provider accounts, quota or pricing

`ConfigManager.update()` replaced a provider row with exactly the keys the patch
carried, and the settings form renders only the fields it can edit. Changing a
model silently dropped `accounts`, `quota` and a custom price table from a
config the form never showed. Provider rows are now patched — unmentioned keys
keep their stored value — and a provider with no price table stays unpriced
instead of becoming 0/0. Pinned by
`dashboard_test.py::test_a_settings_provider_edit_keeps_accounts_and_quota`.

### Fixed — delegation events kept their attempt list

The `DelegationRun` extraction renamed the `attempted` payload key to
`run.attempted` in the `fallback` and `delegation_sent` events. Nothing in the
suite read that field, so a green run hid it; `/api/events` consumers lost the
list. Pinned by
`fallback_test.py::test_delegation_events_carry_the_attempt_list_under_its_own_key`.

### Changed — settings, usage charts, and a live request-flow diagram

The Config tab is no longer a JSON textarea first: a structured settings form
now edits the worker, providers, delegation targets and defaults, privacy,
teacher, knowledge, logs, response style and system prompt. It sends only the
sections that changed as one patch, keeps the existing danger-confirmation
flow, and leaves Advanced JSON as the escape hatch for custom privacy patterns,
accounts and quotas. The API grew the matching keys (`style`, `requestLog`,
`knowledge`, `teacher`, `local.grammar`) so a field the form renders cannot be
silently dropped, and `POST /api/config` rebuilds the live request/decision
logs and knowledge store instead of waiting for a restart.

The Usage tab now answers "what happened?" with a daily tokens/calls chart, a
local-vs-remote donut, and per-provider share bars before the exact tables. And
the Status tab has a request-flow diagram (harness → gateway → worker → gate →
remote) whose path lights up from live SSE events — worker answers, gate checks,
and worker-authored briefs each animate the leg they just took.

### Changed — provider keys are now a real management surface

The provider tab is split into **Configured** and **Catalog**. Configured rows
carry the masked key, base URL, model chips, delegation routes, per-provider
calls/failures/cost from the request log, pricing and live credential health
(untested / live / degraded / dead / cooling down). Catalog entries are compact
tiles; clicking one opens an add/edit modal with type, base URL, models, default
model, key, pricing and enabled state. Test, edit, enable/disable and
danger-confirmed remove are one row per provider, and provider filters now use
the same chip component as Events and Audit.

`POST /api/providers/key` became a true partial update: missing fields keep the
stored value instead of falling back to the catalog default and force-enabling
the provider. `GET /api/providers` now includes pricing, quota and per-account
health. Pinned by a test that disables a provider, edits its models, and checks
the custom base URL, key and disabled state all survive.

### Changed — the dashboard is a warm rail-and-card control room

The top-bar-plus-tabs dashboard is replaced with a persistent left rail
(sections grouped Workspace / Providers / Observability / System), a quiet page
header carrying the current section and gateway chips, and elevated warm cards
on a faint grid — the visual language of 9router, rebuilt in the product's own
vanilla SPA. No build step and no new runtime dependency: `index.html`,
`styles.css` and the shell helpers in `app.js` are the whole change. It ships
with a light/dark toggle that persists an explicit choice (and follows the OS
when set to system), an off-canvas rail on narrow screens, and the same
`#tabs .tab` hooks, so every existing loader and event stream still works.

### Fixed — a tool turn tells the worker to call a tool

`_relay_local` replaced the harness system prompt with the *prose* worker
prompt, which says “answer directly … do not describe what you would do”. On a
real tool turn that is the wrong instruction: a steel-worker model described
the call in prose (`ographer\nwrite({…})`) instead of emitting a call, and the
harness correctly refused to execute prose. Relay turns now use a dedicated
`_relay_prompt`: identify as Outfall's worker, call exactly one offered tool
with schema-shaped arguments, let the harness run it and return the result, and
answer directly only when no tool is needed. Pinned in
`harness_surface_test.py::test_tools_reach_the_worker_and_calls_come_back`.

### Fixed — a large project prompt made pi answer in one token

A pi session in this repo sends its project instructions (`AGENTS.md`) and tool
schemas in its system prompt. pi budgets its `maxTokens` against the provider's
advertised `contextWindow`; at `nCtx 4096 + 8192` that budget was 12K, so a
project prompt of ~10K plus pi's 4K safety reserve clamped the request to **one
output token**. The worker was fine — its actual prompt was 858 tokens because
Outfall replaces the harness system prompt — but pi showed `Yes` and “Response
was truncated before completion”. `outfall connect pi` now advertises at least
`PI_MIN_WINDOW = 32768` (and accepts `--pi-window N` to override it). The router
still enforces the worker's real `local.nCtx`, so a genuinely too-large turn is a
clear 400 rather than a silent truncation. Pinned by
`test_the_window_is_large_enough_for_pis_own_project_prompt`.

### Fixed — a CPU Colab runtime no longer crashes the worker cell

`kaggle/colab_worker.py` probes for a GPU with `nvidia-smi -L`; on a CPU
runtime that binary does not exist, so `subprocess.run` raised
`FileNotFoundError` and the cell died before choosing the CPU build. The probe
now treats a missing driver as "no GPU" (the accelerator gate still refuses a
CUDA build that cannot see its device). Pinned by
`test_a_machine_without_nvidia_smi_is_a_cpu_machine`.

### Fixed — the gate stopped rewriting ordinary words as commits

The generalisation floor classified any 7–40 character `[0-9a-f]` run as a
commit id, so `"the wall was defaced"` crossed as `"the wall was [commit]"` and
`1234567` / `20241029` were mangled the same way — privacy-safe, but it
corrupted the very brief the remote was meant to act on. A commit-ish now needs
at least one hex letter *and* one digit. Three ordinary sentences were added to
`privacy_corpus_test.py` (20 total), so the over-redaction rate stays pinned at
zero for these shapes too.

### Fixed — the harness contract now says what the code does

The docs claimed a relay turn preserved the harness's system prompt. It does
not: `_relay_local` replaces it with Outfall's worker prompt, and the test suite
has pinned that behaviour all along. `AGENTS.md`, `STATUS.md`,
`WORKER-MODES.md`, `HARNESS-INTEGRATION.md` and `GET /v1/capabilities` now state
the replacement explicitly; tool definitions and `tool` / `assistant.tool_calls`
history are still passed through unchanged.

### Changed — smaller delegation core, bounded bookkeeping

`_delegate` (540 lines) is split into `_prepare_handover`, `_gate_payload` and
`_attempt_chain` (182 lines left in `_delegate`); the two chat gateways share one
SSE pump (`gateway/util.py:pump_until_done`). The per-task ASK dedupe cache and
ask counter are LRU-bounded instead of growing for the life of a gateway, and
`core/escalation.py`'s `decide()` now backs the relay guide decision instead of
being a tested-but-unwired copy of it.

### Added — the dashboard's Usage tab, an OpenRouter-shaped credits view

The dashboard had runners, crossings and audit, but nothing that answered the
first question after a day of delegation: *what did it serve, and what did it
cost*. The Usage tab (between Events and Audit) reads the request log back:
totals by tier (calls, tokens in/out, cost, errors — turns "remote cost $X;
local turns are free by design"), a per-provider table, and a 14-day trend.
The numbers cannot disagree with the CLI: `GET /api/usage` and `outfall usage`
now share one parser, which moved beside the writer (`core/request_log.py`
gains `read_entries` + `summarise_usage` + `log_path_for`) — a second JSONL
parser somewhere else would have been a silent opponent of every future
writer change. View: KPI row, provider table, trend bars — all vanilla, no
charting dependency.

### Added — the worker runs on Colab, protocol-aligned

`kaggle/colab_worker.py` serves the worker from a free Colab GPU as a bare
completion engine — the one-runner arrangement, mirrored from the codespace
bootstrap: pinned b11724 CUDA build with its `cudart-llama-…` companion, the
accelerator gate (`--list-devices`) run in the cell, the default model URL and
n_ctx 4096, a `/props` read-back and a smoke generation before anything is
handed over. Colab has no inbound network, so a cloudflared quick tunnel carries
the endpoint and `llama-server --api-key` closes it; the cell prints the WORKER
CONNECT block in the dialect the dashboard reads (`model`) and the config-file
patch in the dialect it merges (`modelPath`) — `connect_endpoint` 400s a
missing `model`, so one shared block would fail both ways. The cell's asset
chooser and handoff are under test against the same real-b11724 fixture the
product's resolver uses (`colab_worker_test.py`). The adapter A/B relay
(`kaggle/relay_worker.py`) is unchanged in purpose but is now bearer-gated —
a public tunnel URL found once is a URL anyone can call.

### Fixed — three acquisition bugs, found by running on a real GPU

A free Colab T4 executed the acquisition path for the first time: this
development machine is Ivy Bridge, so `unsupported_reason()` refuses the
download before any of that code runs, and every branch past it had never
executed anywhere.

- **Every GPU machine downloaded NVIDIA's CUDA runtime instead of llama.cpp.**
  `cudart-llama-…-bin-ubuntu-cuda-12.8-x64.tar.gz` sits beside the build archive
  with an identical tail, sorts first, and holds no `llama-server`. Patterns are
  now anchored on `^llama-…-bin-`, and the real 36-asset listing of `b11724` is
  a test fixture — the synthetic one had no `cudart-` entry, which is why the
  suite was green.
- **`outfall init` was the only thing that could see its own work.** It adopted
  the proved binary on its own runner instance, so a gateway started afterwards
  told the user to run `outfall init` — which they just had.
  `LlamaCppRunner.binary` now falls back to the acquired runtime cache.
- **A downloaded model was named after the final redirect**, so the worker
  landed as a 64-character SHA-256. Named from the requested URL now.

### Fixed — a CUDA machine no longer serves the worker on its CPU

The CUDA build does not ship the CUDA runtime it links against; `dlopen` of
`libggml-cuda.so` failed for a missing `libcudart.so.12` and llama.cpp fell back
to CPU **with no error** — 2.7 tok/s on a T4. The smoke gate passed because it
proves the binary runs and emits a token, which are both true.

- **The runtime is fetched and installed beside the backend.** Acquisition
  resolves `cudart-llama-…` from the same release listing (on the shared `bin-…`
  tail, since Windows drops the build id) and moves its libraries next to
  `libggml-cuda.so`. Extracting both archives into one parent is not enough:
  each has its own top-level directory and the backend's RUNPATH is `$ORIGIN`.
- **The gate asserts the accelerator.** An accelerated build must show a device
  of its kind in `llama-server --list-devices`, or it is refused with the CPU
  fallback named. A cached CUDA tree is re-proved too, so a bad cache from an
  earlier run is repaired rather than reused. `outfall init` prints the accepted
  device on its `dev` line.
- **The AVX2 refusal is gone.** `b11724`'s CPU build runs on Ivy Bridge (it
  ships per-microarchitecture backends and dispatches at runtime), so
  `unsupported_reason()` no longer predicts SIGILL from CPU flags; the smoke gate
  runs the binary and classifies a real one.

### Added — the grammar arm proves the host applies the grammar

A host that ignores an unknown body field answers 200 with ordinary text, so the
constrained arm would have scored identically to the baseline and "the grammar
changed nothing" would have been indistinguishable from "the grammar was never
applied". `evaluate.py` now probes with a grammar whose language is a single
string before scoring a row, and stops if the marker does not come back.


### Removed — the Ollama control plane, and the CI that never ran

**Phase 0b.** Phase 0 deleted the Ollama *worker provider* and stopped there to keep
the diff reviewable. What remained was a full control plane for a host the router
refuses to serve: the `OllamaRunner` driver (daemon boot/stop/restart, `ps`, probe,
list, pull, delete, log tail), `POST /api/models/pull`, `POST /api/runners/daemon`, a
catalog of 30 library tags in the setup wizard, an installer that fetched
`https://ollama.com/install.sh` and ran it, and the dashboard buttons for all of it.

Three defects surfaced while removing it:

- **`outfall train` ended with `ollama create`.** The fine-tune pipeline installed
  the trained worker into the one host that cannot relay a tool call — a model
  trained for tool turns, delivered where tool turns do not survive. `register` now
  links the GGUF into the managed models directory and prints the `completions`
  config patch.
- **`/api/runners/log` had no backend left.** It tailed the Ollama daemon log and
  nothing else, yet it is the diagnostic path for "the server is up and requests
  hang". `LlamaCppRunner.tail_log()` now backs it and keeps working after the
  process dies, which is the case that matters.
- **`to_ollama_tool_calls()` was dead code** — exported, never called.

`local.provider: "openai"` **stays**: "one runner" is about the local worker host,
and a hosted chat model used as a Guide-mode worker is not a runner. No launch path,
wizard or dashboard action can reach it, which the source scan in
`tests/worker_host_conformance_test.py` enforces.

### Fixed — GitHub Actions had never run the suite

Every `ci` run failed in about ten seconds, on every push, since the workflow was
added on 2026-10-08: the steps ran at the repo root, which has no `pyproject.toml`,
so `uv sync --frozen` exited before a single test did. The jobs now run in `python/`.

### Added — `.github/workflows/release.yml`

Builds, verifies and publishes the wheel on a `v*` tag: the full suite, ruff, mypy, a
check that the tag matches `pyproject.toml` (PyPI does not allow a version to be
replaced), `uv build`, an installed-wheel smoke test from outside the checkout, then
`uv publish --trusted-publishing always`. No API token in the repository; it needs a
trusted publisher configured on PyPI first.


### Fixed — a delegation brief that the remote could not act on is repaired before it is sent

The worker's brief is the whole request, and a brief that points at material still on
this machine — "summarise the document I gave you" — is a request no external model can
answer. **Nothing failed when that happened:** the provider was called, billed, and
answered about a document it never saw.

`core/brief.py` checks it deterministically, the way `privacy/generalise.py` is the floor
under the prompt's request to generalise rather than a trust in the model's cooperation.
A `DELEGATE` line is one line by construction (`extract_delegate_reason` matches `(.+)$`
under `re.MULTILINE`), so a worker cannot paste a document into its brief however it is
asked — which is what decides the repair:

- **the material is in the conversation** → it is attached under the brief, no worker
  turn spent;
- **nothing to attach** (a short paste the worker gestured at) → one corrective turn,
  bounded like `state.solo`, which the worker may answer instead of delegating.

The brief stays first and stays the request; the caller's other turns and the harness's
system prompt still do not travel, and the privacy gate runs over the result either way,
so an attached document is redacted exactly like an authored brief. Both repairs emit a
new `brief_incomplete` event, visible in the dashboard console under the delegate
filter.

`R34` in `docs/FINE-TUNE-RULES.md` makes the same check a build-time gate on the
dataset: a label that needs the repair would train the worker to rely on it. All 20
existing seed briefs pass.

Pinned by 46 tests in `tests/brief_test.py`; the six router-level ones fail against the
previous behaviour. Not claimed: any improvement in brief *quality* — the worker prompt
was deliberately left unchanged (`R30`).


### Fixed — delegation now sends the worker's brief, not the user's conversation

**The worker was a routing decision, not an author.** Delegation forwarded the original
transcript with the generalisation floor applied, so the frontier model received the
regex-reduced form of what *you* typed — and the task the worker had rewritten was
discarded before the request was made.

Two defects, not one:

- `_run_worker` returned a bare `None` to mean "delegate", formatting the brief into the
  event payload and then dropping it, so `_delegate` never received it.
- `_delegate` built the outbound from `state.messages`, which holds the original
  conversation. The brief argument was used only by `_build_chain` to pick *which*
  provider to call.

Caught by planting a marker in the brief and capturing the provider call: the marker was
absent, and `src/auth/login.ts` and `acme-portal` had both been reduced to placeholders by
regex. The gate was doing 100% of the work and the worker was contributing nothing.

The brief is now carried on `WorkerState.delegate_brief` across the `_run_worker` →
`_delegate` boundary and becomes the payload. The floor still runs underneath it. This
contradicted the worker prompt's own contract — *"that line is the only thing the external
model sees"* — and made the planned fine-tune worthless, since it would have trained
output that was thrown away before the request left.

Verified with a weak worker that restates machine context in its brief:

```
before → 618 chars of reduced conversation, 1 message
after  →  79 chars, the brief: "refactor an authentication module in [file] that logs
         full card numbers to a payments API …, email [email]"
```

**Behaviour change worth knowing:** your own words no longer reach the remote model by
default. That is the stronger privacy property, but it means **the brief must be
self-sufficient** — a task needing actual content (a document to summarise, a diff to
review) requires the worker to include that content. An untrained worker tends to
reference it instead. Closing that gap is a prompt change and needs validating against a
real model; deferred rather than shipped blind. Detail in `WORKER-MODES.md` §5.

Fallback preserved: with no local worker there is no brief, so the conversation is
forwarded as before — remote-only installs keep working.

Tests: 346 → 349. Three added, and four privacy tests rewritten. Those four had put the
secret in the *user message* and relied on the transcript being forwarded, which was an
artifact of the bug; they now put it in the brief, which is the real threat and tests the
floor on the path that actually carries values.

### Changed — the project is now **Outfall**

Renamed from `alone-router`. "Alone" described nothing about what the software does; an outfall is
the designated discharge point of a drainage system — a controlled, inspected outlet, which is
exactly what the privacy gate is. The name is free on PyPI, npm, GitHub and `outfall.sh`.

This is a **breaking change** for anyone on 0.2.0. Nothing was renamed for cosmetic reasons; every
item below changes at runtime:

| Before | After |
|---|---|
| `pip install alone-router` | `pip install outfall` |
| `alone-router serve` | `outfall serve` |
| `import alone_router` | `import outfall` |
| `alone-router.config.json` | `outfall.config.json` |
| `~/.alone-router/config.json` | `~/.outfall/config.json` |
| `.alone-routerrc` | `.outfallrc` |
| `ALONE_ROUTER_*` env vars | `OUTFALL_*` env vars |
| `Outfall` class | `Outfall` (was `AloneRouter`) |

To migrate a checkout: rename `alone-router.config.json` to `outfall.config.json` (or pass
`--config`), and update any `ALONE_ROUTER_*` variables in your shell profile. The config file's
*contents* are unchanged apart from the filename.

No deprecated `alone-router` alias is kept. The project is pre-1.0 and has no external
dependents, so a clean break is cheaper than a permanent shim.

### Fixed — international phone numbers were leaking

While building the marketing site we checked what the gate actually catches, and the phone pattern
turned out to be North-American in shape (3-3-4). `+44 20 7946 0958`, `020 7946 0958` and
`+33 1 42 68 53 00` passed through both stages untouched. In a product whose only promise is that
this does not leave the machine, that was a PII leak rather than a gap in coverage. Added a
country-code rule and a trunk-prefixed rule; verified against 16 numeric lookalikes that must not
match (order numbers, timestamps, card hashes).

Also: a leading `\b` could not match before a `+`, so `+1 415-555-0142` was emitted as
`+[REDACTED:phone]` — a stranded plus in text the user reads. And overlapping patterns reported one
value twice, so the audit log listed the same secret two times and overstated what was stripped.
An audit that over-counts is worse than one that under-counts.

Tests: 321 → 345.

### Fixed — the default config advertised a mode that does not exist

`mode: "rewrite"` was removed as a real behaviour months ago; the literal survives only so old
config files keep loading. But the *default* in `ConfigManager` was still `rewrite`, so every fresh
install wrote a config claiming it was rewriting, and both `outfall status` and `/api/status`
reported `privacy: rewrite` while the gate ran deterministic redaction. The default is now `redact`.

Also removed the `rewrite` → `redact` "downgrades privacy mode" warning from `/api/config`. The two
are the same code path, so the warning described a difference that no longer existed. A config patch
that sets either value now normalises to `redact`, so the dead literal stops being written back into
a file the user will read later.

Tests: 345 → 346.

## [0.2.0] — 2026-10-08

The release where outfall stopped pretending to be an agent framework and
became what it claims to be: a **router with a privacy gate**.

### Fixed

- **The delegated task no longer leaks the machine, and is now a task at all.**
  The worker emitted `DELEGATE <one short reason>`, which failed twice: the
  external model received *no work to do*, and the reason itself restated the
  user's context verbatim, so `src/auth/login.ts` and the project name left
  anyway. Measured on `qwen2.5:3b` before the fix:
  `DELEGATE Need to analyze and refactor code securely…` → remote received the
  raw path. After: **zero machine-specific leaks** across three tasks carrying
  paths, repo names, an internal IP and a home directory.
- **Absolute home paths were never matched by the generalisation floor.** The
  pattern spelled `/home/` and then required a second slash, so every real home
  path fell through. It looked correct and matched nothing.
- **The floor corrupted its own output.** `_HOME_RE` ran after the path rule and
  re-stripped `/home/<user>/` out of an already-substituted placeholder.
- **The floor mangled structured payloads.** The quoted-project-name rule matched
  dict and JSON keys, turning every ASK envelope into `{[project]: …}`. That
  would have corrupted the delegation contract.
- **`Delegate:` was not recognised as a delegation.** Both DELEGATE patterns were
  case-sensitive, so the worker writing `Delegate: I need to contact…` had its
  control syntax returned to the user as prose and the task was never routed.
  Observed on `qwen2.5:3b` over `/api/chat`.
- **Config with a `tools` block is still accepted and ignored**, so upgrading
  does not break an existing install.
- **Secrets at rest.** `ConfigManager.save()` wrote provider API keys with the
  process umask — mode 0644, readable by every local account. Config, quota and
  audit state are now written atomically at 0600. Verified: a config
  pre-created at 0644 comes back 0600.
- **SSRF in model downloads.** `download_url` validated only the `http(s)://`
  prefix, so `POST /api/models/download-url` could point the gateway at
  loopback, RFC1918, or the cloud metadata endpoint. Now resolves the host and
  refuses loopback/private/link-local/reserved ranges and 169.254.169.254,
  re-validates every redirect hop, and caps size. All 14 attack URLs verified
  blocked; a real HuggingFace GGUF URL still allowed.

### Changed

- **The worker takes a single turn.** The tool loop that scraped `TOOL <name>
  <json>` out of model prose is gone. An external harness owns the agent loop;
  this repo keeps the routing decision, the gate and the delegation contract.
  **Model text can no longer execute anything.**
- **The tool surface is deleted entirely** — 965 lines: the registry and
  allow-list, the file/search/git/shell/web executors, and the output
  compression pass. The allow-list was surface area that had to be defended and
  never was. Model text is inert here.
- **The privacy gate is deterministic and has two stages.** Generalisation
  (machine context: paths, hosts, repo/org names, internal addresses, ticket ids)
  then redaction (credentials), then a rescan and a block. No model is involved
  at either stage, so untrusted content cannot influence the verdict. The old
  `rewrite` mode handed *already-redacted* text to the local model and forwarded
  whatever came back — it could not improve privacy, cost a generation per
  delegation, and was a prompt-injection surface.
- **Ollama workers use `/api/chat`.** `/api/generate` applies no chat template,
  so the model had no end-of-turn signal and generated to `num_predict`. Roles
  now travel as roles.
- **Auth is one middleware with a default of closed.** 27 hand-copied guards
  removed; anything not in `PUBLIC_PATHS` must present the token.
- **Unhonoured request parameters are rejected, not dropped.** `tools`, `stop`,
  `seed`, `top_p`, `response_format` and friends returned 400 naming the field.
  Silently ignoring them is the failure that produced the `num_ctx` bug.
- **`maxCost` is documented as advisory.** It was interpolated into the prompt as
  "stay within a $X budget" and never checked. The enforceable bound is the token
  cap actually passed to the provider.
- Four undeclared-but-unused dependencies dropped (`orjson`, `anyio`, `typer`,
  `psutil`), verified by grep across `src`, `tests` and `tools`.

### Added

- **`GET /v1/capabilities`** — a machine-readable contract for an external
  agent harness: which request fields are honoured, that tools are unsupported,
  how model selection resolves, where the gate sits. Generated from the same
  constant the handler enforces against, so it cannot drift.
- **`HARNESS-INTEGRATION.md`** — the harness-agnostic integration contract.
  Nothing in it names a specific harness.
- **Worker-identity dataset, eval and training config**
  (`python/tools/rewrite_dataset/`) — trains *who the worker is* rather than
  scrubbing its output. Three behaviours: answer locally with real paths,
  escalate with a generalised task, and hold the line while still helping when
  the user pushes. 90 examples with a held-out split on task shapes absent from
  training, and an eval that needs no GPU and no LLM judge.
- **Per-account provider health** is staged on `wip/provider-health-backoff` — not
  in this release.

### Removed

- The hand-rolled agent loop, the TOOL text protocol, and `tools/prompt_ab.py`.
- `privacy.sanitizer._rewrite` — a model in the gate.
- The capability-refusal regexes that turned "I can't help with that" into a
  billable remote call.

### Known issues

- `/api/generate`-shaped turn boundaries on llama.cpp are unchanged; only the
  Ollama provider moved to `/api/chat`.
- `legacyDelegation` still bypasses the gate with only a `status` warning.
- The audit log records the detector's *matches* — the raw secret values, as
  evidence of what was caught. It is local and sensitive, not the outbound
  payload.
- No CI yet; the suite is run locally and hermetic.

## [Unreleased]

### Fixed

- **The test suite is hermetic.** `Outfall.init()` built a *real* local
  provider whenever `RouterDeps` was passed without one, so every unit test
  silently depended on whether an Ollama daemon happened to be running. With a
  live daemon the suite went from 10s/green to 160s with 44 failures. Supplying
  `RouterDeps` now means the caller owns the local provider; `auto_load_local`
  makes that explicit. Suite is 10s/green either way.

- **Contradictory worker config is rejected, not ignored.** A config saying
  `provider: node-llama-cpp` with an Ollama model tag and Ollama's baseUrl used
  to print a warning, build nothing, and continue as if remote-only were fine —
  a machine could sit completely non-functional with no visible cause.
  `LocalModelConfig` now rejects provider/model/baseUrl contradictions with an
  actionable message.

- **An invalid config fails loudly.** `ConfigManager.load()` swallowed every
  error and silently fell back to defaults, so a broken config was replaced by a
  configuration the user never wrote. Unreadable files still fall through to the
  next search path (recoverable); a file that parses but does not validate is a
  `ConfigError` with a readable message, and the CLI exits 2.

- **`_defaults()` no longer injects an Ollama `baseUrl` into every config.** That
  default was merged into llama.cpp setups and conflicted with the new
  validation; each provider now applies its own runtime default.

- **Setup is the single source of truth.** The first-run marker and the router
  config could record different workers and never reconciled. `setup.complete()`
  now writes the chosen worker into the config the router actually reads and
  reloads it, reporting whether the sync succeeded and why if it could not.

### Changed

- **Single-stack: the TypeScript implementation is gone.** `src/`, `dashboard/`, `scripts/`,
  `bin/`, `package.json`, `bun.lock`, `tsconfig.json`, `vitest.config.ts` and the root
  `test/` were deleted (90 tracked files). The Python port reached full parity, so the TS
  tree was no longer a second implementation to keep in sync — it was a duplicate that made
  the project look polyglot and every architecture question ambiguous.
  Preserved permanently at tag `legacy-ts-final`. The predecessor TypeScript project
  `6yte96/alone` is archived on GitHub.

  **There is now exactly one implementation**, under `python/src/outfall/`:
  one language, one test runner, one type checker, no bundler, no Node toolchain.
  There is no build step — the dashboard SPA is committed as plain
  `index.html` / `app.js` / `styles.css` under `gateway/site/` and edited in place.

- Docs realigned to the Python implementation: `README.md` (module map, install, usage,
  gateway, CLI, dashboard) and `AGENTS.md` (the active-vs-legacy table is replaced by a
  one-stack statement plus a "do not resurrect the TS" rule). Module docstrings that cite
  `src/*.ts` are kept as provenance notes.

- `gateway/api.py`: `_dashboard_root()` dropped its dead `dashboard/dist` fallback paths —
  the vanilla `gateway/site/` SPA is the only dashboard. The `OUTFALL_DASHBOARD_DIR`
  override is kept. The "dashboard not built yet" placeholder now names the real location.

### Fixed

- The `python/.venv` console scripts (`pytest`, `mypy`, `uvicorn`, `outfall`, …) had
  stale shebangs pointing at the repo's previous path, which broke every `uv run <script>`
  invocation with a misleading `ModuleNotFoundError: outfall` during test collection.
  `uv sync` did not repair it (it audits rather than revalidating shebangs);
  `uv sync --reinstall` does.

## [0.1.0-beta.0] — 2025-08-12

First beta release. The core loop is functional and tested: a small local
worker answers directly, drives local tools, and delegates genuine reasoning
to frontier LLMs through a privacy gate.

### Added

- **Core router** — worker-first routing loop (`DELEGATE` protocol), direct
  answers, tool execution, cost tracking per tier, events for every phase.
- **Local workers** — Ollama (zero-dep), optional `node-llama-cpp` GGUF
  inference, or any hosted OpenAI-compatible endpoint as the worker.
- **Tool engine** — allow-listed local executors: file read/write/list/delete,
  grep/glob search, git status/diff/log, scoped shell, scoped web fetch/search.
  Tool-output compression keeps big results out of the worker context.
- **Privacy gate** — critical-info detector (keys, JWTs, emails, PII, DB URLs,
  enterprise patterns), worker-driven rewrite mode, deterministic redaction
  fallback, hard block on unsanitized critical data, JSONL audit log.
- **Delegation** — bounded task contract (`Delegation` → `DelegationResult`),
  task-pattern targets, per-target and global fallback chains, per-provider
  quotas (5h/daily/monthly), multi-account round-robin + failover, style
  directives (caveman/terse), JSONL usage analytics.
- **Gateway** — Fastify server exposing OpenAI- and Anthropic-compatible
  endpoints with SSE streaming, model-field routing (`router` / `local` /
  provider-pinned), auth token, graceful shutdown.
- **Dashboard** — React SPA control room (status, live event stream, privacy
  audit, point-and-click config) served by `serve`.
- **CLI** — `chat`, `status`, `audit`, `config`, `usage`, `serve`, `kill`.
  Standalone single-binary build via `bun run build:cli`.
- 122 tests across router, tools, privacy, quotas, fallback, gateway,
  dashboard, and CLI — no network needed.

### Changed

- Worker tool loop now keeps the worker's own `TOOL` turn in the transcript
  (assistant message) before tool results, so multi-step tool chains stay
  coherent on real local models (Ollama + node-llama-cpp render `tool` turns
  explicitly).
- Delegation now enforces `timeoutSec` via `AbortSignal`, threaded through the
  OpenAI and Anthropic SDKs — a hung upstream fails over instead of hanging
  the gateway stream.

### Fixed

- Tool results for the `node-llama-cpp` worker previously vanished from
  session history; they now read back as user turns.
- `DELEGATE` control lines can no longer leak into the forwarded transcript.

### Security

- API keys are never serialized back to clients (`/api/config` reports
  `apiKeySet` only).
- Privacy gate defaults to `rewrite` + `blockOnCritical: true`.
