# Review suggestions

**2026-10-21.** Findings from an architecture review of `python/src/outfall/`, sorted into
three tiers. Nothing here touches the worker model, the dataset, the trainer or the
Kaggle path. Every change lands in `gateway/`, `privacy/`, `core/router.py` or
`core/runners/`, and the worker's wire format is unchanged, so the rendered dataset bytes
stay valid.

Item numbers are stable (they were assigned in review order) so they can be cited from
commits. The tiers say what to do first:

| tier | meaning | items |
|---|---|---|
| **1 — must fix** | breaks the product's core promise: what leaves the machine, and who can change that | 1, 2, 3, 13 |
| **2 — should fix** | correctness, reliability, money, and measuring the gate | 7, 4, 6, 8, 5, 14, 15 |
| **3 — housekeeping** | stability, consistency, docs | 9, 10, 11, 12 |

Each item has: **Problem** (what, and where), **Why it matters**, **Fix**, **What
improves**, **Test**, **Effort**. A behavioural change needs a Python test that pins it
(`AGENTS.md`), and `uv run pytest`, `ruff` and `mypy --strict` must stay green.

State at review time: 522 tests passing, ruff and mypy clean, tree clean at `a38522e`.

---

## Resolution — 2026-10-21

Every item is resolved except **7**, which is deliberately deferred, and **15**, which
was a review rather than a fix. The suite is **557 passing**; ruff and `mypy --strict`
are clean. Each behavioural change has a Python test that pins it.

| item | state | what landed |
|---|---|---|
| **1** cross-site config writes | **done** | Host allow-list on every request, `Origin` rejection, JSON `Content-Type` enforcement (415/403), `x-confirm-danger` for provider creation/removal, delegation-target/fallback edits and `/api/setup/install`; the dashboard sends the header on an explicit click. Masked provider keys stay masked. |
| **2** tool definitions skip the gate | **done** | `PrivacySanitizer.sanitize(..., tools=...)` walks text-bearing values (`description`, `title`, `enum`, `default`) through generalise → redact → rescan → block, caches per provider, and records the definition count. Names and schema keys are byte-identical. |
| **3** missing leak patterns | **done** | SCP git remotes → `[repo]`, exact machine identifiers (OS user, home, host, git org/repo, `privacy.denyList`) → `[identity]`, and key-value/prose password rules. The corpus pins all of them. |
| **13** audit stores the secrets | **done** | Hits are fingerprinted on write and on read (first/last four, length, salted SHA-256 prefix) with an owner-only salt beside the log; `/api/audit` and every event carry labels/counts only. `privacy.auditRawMatches` is opt-in disk-only evidence; the API still masks it. |
| **7** two delegation loops | **deferred** | Not merged into `_run_chain`. After items 4, 6 and 8 both loops now hold the same rules and are tested separately; the refactor would move the product's most security-sensitive code with no observable defect to fix. Revisit as a standalone change, not on top of a correctness sweep. |
| **4** mid-stream provider failure | **done** | Failure before the first token falls back as before (`fallback` names `error`/`errorClass`); failure after it ends the stream with an explicit OpenAI error chunk / Anthropic `error` event and never appends another provider. The `error` event carries `midStream`, `errorClass`, `detail`, `tokensOut`. |
| **6** budget ignores tool definitions | **done** | Both loops estimate the post-gate prompt with `_estimate_prompt_tokens(messages, tools)`; a large schema set under a tight `maxCost` now produces `budget_skip`. |
| **8** concurrent quota overshoot | **done** | `QuotaTracker.reserve`/`settle`/`release`: a check-and-reserve with no `await`, input estimate plus `min(cap, 512)` output held, refunded on settle and dropped on failure. Five concurrent turns with room for one call the provider once. |
| **5** rehydrated tool arguments | **done** | `privacy.rehydrateToolArgs` (`always` default, `never`, `safe-tools`) and `rehydrateSafeTools`; `ChatResult.rehydrated_tool_args` / `withheld_tool_args`, the `tool_args_rehydrated` event, and `rehydratedToolArgs` / `withheldToolArgs` in the response's `outfall` summary. |
| **14** the gate has no number | **done** | `tests/privacy_corpus_test.py`: **0/15** labelled spans leaked, **0/17** ordinary sentences rewritten, plus harness tool-schema coverage. Both rates are asserted at 0 and reported in `STATUS.md` §3. |
| **15** uncovered areas | **done** | Reviewed `knowledge.py`, `app.js`, `codespace.py` and `cli/`. Fixed two findings directly: knowledge notes and their directory are owner-only (filenames derive from the goal), and the event console's fallback branch no longer injects `JSON.stringify` as HTML. Chat/log text already used `textContent`; codespace values pass through `shlex.quote` and subprocesses are argument lists. No new numbered item. |
| **9** unbounded stream queues | **done** | `SSE_QUEUE_MAX` (1000) + `enqueue_bounded` on both chat streams and `/api/events`; chat overflow cancels generation and emits an error frame, events overflow drops and emits `{"kind":"gap","dropped":N}`. |
| **10** blocking subprocesses | **done** | Hardware probe is `asyncio.to_thread` with a 20 s cache; Ollama/llama.cpp start and stop use async subprocess; Unsloth has `available_async()`. |
| **11** Anthropic drops unsupported blocks | **done** | `/v1/messages` returns 400 naming `tool_use`, `tool_result`, `document`, `thinking` or `image`, and points at `/v1/chat/completions` for tool relay. |
| **12** `?token=` docs | **done** | `AGENTS.md` now says `?token=` is dashboard-page-only; API clients use a header, and no server-side query token was added. |

> **Superseded on 2026-10-28 — items 2 and 5.** Remote tool relay was retired. A
> tool turn now runs only on the local worker, so tool definitions never cross and
> there are no remote-authored tool arguments to rehydrate. The sanitizer still
> knows how to walk tool definitions, and `privacy.rehydrateToolArgs` is still
> accepted for config compatibility, but neither sits on a live outbound path. The
> findings below are kept as history. The current boundary is
> `core/handover.py` + `privacy/crossing.py`; see
> [`WORKER-MODES.md` §5](../WORKER-MODES.md) and
> [`DEMO-2026-10-28.md`](DEMO-2026-10-28.md).

---

## Tier 1 — must fix

### 1. Another website can change your config when no API key is set

**Problem.**
- With no `--api-key`, auth is off on loopback: `scopes_for()` grants `FULL_SCOPES` when
  no keys are configured (`gateway/gateway.py:509`).
- Handlers parse the raw body with `json.loads(await request.body())` and never check
  `Content-Type` (`gateway/api.py:532`, `gateway/providers_api.py:38`,
  `gateway/runners_api.py:49`).
- CORS only stops a page from *reading* the response. A browser still *sends* a "simple"
  cross-origin POST (`Content-Type: text/plain`) without a preflight.

**Why it matters.** Any web page open while the gateway runs can POST to
`http://127.0.0.1:8787/api/providers/key` and save a provider with its own `baseUrl`.
- **Outbound routing can be redirected without confirmation.** Adding a provider, or
  patching `delegation` targets through `/api/config`, needs no `x-confirm-danger`:
  `dangerous_changes()` (`gateway/api.py:156`) only guards `privacy` and
  `legacyDelegation`. Delegated work then goes to the attacker, and the attacker's answers
  come back to the harness.
- **Code can be installed.** `/api/setup/install` downloads and runs
  `https://ollama.com/install.sh` (`core/runners/setup.py:431`), and
  `/api/models/download` can fill the disk.
- **Responses can be read through DNS rebinding.** Nothing checks the `Host` header.

**Fix.**
1. In the auth middleware, reject mutating requests to `/api/*` and `/v1/*` whose
   `Content-Type` is not `application/json` (415). A browser cannot send that cross-origin
   without a preflight, and the preflight already fails.
2. Reject requests carrying an `Origin` that does not match `_LOCAL_ORIGIN`
   (`gateway/util.py:16`). Harnesses and the CLI send no `Origin`.
3. Allow-list `Host`: `127.0.0.1`, `localhost`, `[::1]`, plus the `--host` value.
4. Treat changes to outbound routing as dangerous: adding a provider or changing its
   `baseUrl`, changes to `delegation` targets and fallbacks, and `/api/setup/install`
   all require `x-confirm-danger: true`.
5. Optional: have `serve` generate a token on loopback too, print it, and open the
   dashboard with `?token=`.

**What improves.** A web page can no longer redirect outbound traffic or run installers,
and auth-off loopback mode becomes safe to leave running. Routing changes get the same
confirmation as turning the gate off.

**Test.** In `gateway_test.py`, with no key: `text/plain` POST → 415; `Origin:
https://evil.example` → 403; `Host: evil.example` → rejected; adding a provider without
`x-confirm-danger` → 409.

**Effort.** About 40 lines of middleware. The risk is a client that posts JSON without
the header; `harness_surface_test.py` will show it.

### 2. Tool definitions skip the privacy gate on the remote relay path

**Problem.** `_relay_remote` (`core/router.py:922`) sanitizes messages, but passes the
definitions straight through as `tools=opts.tools` (`core/router.py:1074`).
`_message_texts()` in `privacy/sanitizer.py` only reads `content` and `tool_calls`.

**Why it matters.** Harness tool definitions routinely carry machine context: a
description like "Read a file under `/home/<user>/<repo>`", an `enum` of repo names, a
`default` internal URL. The live harness sends about 26 KB of definitions, and none of
it is scanned. "The gate covers the whole conversation" is not true for agentic turns.

**Fix.**
1. Walk each definition with the existing `_transform_leaves()`, and run generalise →
   redact over `description`, nested parameter `description`s, `enum` values and
   `default` values.
2. Never change names (the tool name, parameter keys, JSON-schema keywords). The model
   has to call the tool by its real name.
3. Apply the same rescan and critical block, cache the result per provider alongside
   `sanitized_by_provider`, and record a definitions count in the audit entry.

**What improves.** The gate covers everything that leaves, and the audit log shows
definitions were checked.

**Test.** A `harness_surface_test.py` case: a tool description containing
`/home/alice/secret-repo/x.py` and a key-shaped default. Assert with respx that neither
reaches the outbound body, and that names and parameter keys are byte-identical.

**Effort.** About 60 lines plus tests.

### 3. The privacy gate misses common leak patterns

**Problem.** Measured with the real `PrivacySanitizer`:

| input | outbound | what leaked |
|---|---|---|
| `clone git@github.com:6yte96/alone.git` | `[email]:6yte96/alone.git` | GitHub org and repo |
| `password=Sup3rS3cret!` | unchanged | a password |
| `user admin pass hunter2` | the IP replaced, the rest unchanged | username and password |
| `project alone-router fails` | unchanged | the project name |
| `my username is byte96` | unchanged | the OS username |
| `crashes for <person name>` | unchanged | a person's name |

Database URLs, API keys, IPs, absolute paths and emails were handled correctly.

**Why it matters.** The rules recognise shapes (`-service`/`-api` suffixes, a fixed TLD
list, `/home/...`). Real project names and usernames have no shape. SCP-style git
remotes are everywhere in coding conversations and leak exactly the org and repo the
product promises to hide. A `password=` value is not key-shaped, so "block on critical"
never fires for it.

**Fix.**
1. **Redact this machine's own identifiers exactly.** At startup, collect the OS username,
   the hostname, the home directory, the repo folder name, the `git remote` URLs with
   their org/repo names, and an optional `privacy.denyList`. Compile one case-insensitive,
   word-boundary rule into `generalise()`. Shape rules guess; this list is exact, and it
   targets exactly what identifies this machine. (`describe_surface()` already reasons
   about these facts but does not redact them.)
2. **SCP-style git remotes:** `[\w.-]+@[\w.-]+:[\w.-]+/[\w.-]+(\.git)?` → `[repo]`, ordered
   before the email rule.
3. **Key-value secrets:** a `high` detector rule for
   `(password|passwd|pass|pwd|secret|token|api[_-]?key)\s*[:=]\s*\S+`, and
   `pass(word)?\s+\S+` in prose. Redact the value and keep the key name.
4. **A test set:** put the table above, and every future miss, into
   `privacy_corpus_test.py` as input → expected output.
5. After changing patterns, run the marketing site's `tools/verify_simulator.py` (see
   `AGENTS.md`, "Keeping the marketing page honest").

**What improves.** The leaks most specific to the user (their own name, repo, org and
machine) are caught every time, and plain-text passwords stop leaving.

**Test.** The corpus test, plus a test that injects a fake username and repo through the
deny-list and asserts both are replaced.

**Effort.** Medium. The risk is over-redaction: skip identifiers shorter than about five
characters, and let the user curate the list.

### 13. The audit log stores the secrets it redacts, and the dashboard can show them

**Problem.**
- `privacy/audit.py:50` writes `"matches": h.matches`, which are the raw secret values.
  Verified: an audit line held a full `sk-proj-…` key. The code comment says this is
  deliberate ("as evidence") and creates the file owner-only.
- `read_audit_log` does no masking, so `/api/audit` returns those values to any key with
  the `read` scope.
- A blocked request emits an `error` event with `[h.__dict__ for h in sres.hits]`, raw
  matches included (`core/router.py:1022`, `:1297`, `:1684`). That reaches the
  `/api/events` SSE stream, the 500-event replay buffer and the dashboard console.

**Why it matters.** The gate stops a secret from reaching a frontier model, then keeps a
permanent plaintext copy of every caught secret and serves it over HTTP. A leaked `read`
key, a screen-shared event console, or a backup of `~/.outfall` exposes credentials that
were redacted in transit. Owner-only file permissions do not help once the API serves the
contents.

**Fix.**
1. Store a fingerprint instead of the value: label, length, first and last four
   characters (`sk-p…ABCD`), and a short salted hash. That still answers "same key as
   last time?".
2. Remove `matches` from every event payload; send only `label`, `severity` and `count`.
   `privacy_sanitized` already does this, and the three `error` events do not.
3. If full evidence is wanted, make it opt-in (`privacy.auditRawMatches: true`), require
   `x-confirm-danger`, and never serve it over HTTP.
4. Provide a one-off rewrite of existing audit files into the masked form.

**What improves.** The privacy log stops being the most sensitive file on the machine,
and the dashboard cannot leak what the gate protected.

**Test.** Sanitize a message containing a key. Assert the full key appears nowhere in the
audit file, the `/api/audit` response, or any emitted event.

**Effort.** Small. `/api/audit`'s shape changes, so check the dashboard's audit view.

---

## Tier 2 — should fix

Do item 7 first: it is a refactor with no behaviour change, and items 4, 6 and 8 can then
be written once instead of twice.

### 7. Two copies of the same delegation loop

**Problem.** `core/router.py` is 2,118 lines. `_delegate` (≈275 lines) and
`_relay_remote` (≈240 lines) each implement the same chain loop: quota skip, budget skip,
fallback event, sanitize with per-provider cache, `delegation_sent`, call with timeout,
record quota, error summary, cost and request-log bookkeeping. The copies already differ
(see items 4 and 6).

**Why it matters.** `WORKER-MODES.md` §5 records that this path "was wrong once and every
test passed anyway". Two copies of the most security-relevant loop make it likely that a
fix lands in one and not the other.

**Fix.** Extract one `_run_chain(chain, outbound, *, tools, tool_choice, on_token,
max_tokens, temperature, track) -> ChainOutcome` that owns quota, budget, gate, vault,
timeout, fallback, streaming safety and accounting. `_delegate` keeps brief-building and
`DelegationResult`; `_relay_remote` keeps `tool_calls`. Optionally move it into
`core/delegation.py`.

**What improves.** Every rule lives in one place, fixes cannot miss a path, and the loop
becomes testable on its own.

**Test.** The existing suite passes unchanged, including event order (the dashboard
depends on it). Add one direct `_run_chain` test with fake remotes.

**Effort.** Medium.

### 4. A provider failing mid-stream leaves half an answer on screen

**Problem.** In `_relay_remote` (`core/router.py:1078–1091`), each attempt streams through
`RehydratingTap` straight to the client. If the provider fails partway, the code flushes,
catches the exception, and moves on, and the next target streams its full answer into the
**same** response. `_delegate` → `_call_remote` follows the same pattern. The bare
`except Exception:` also discards *why* the attempt failed.

**Why it matters.** The client receives two overlapping answers glued together. A harness
may parse tool calls out of the corrupted text. SSE cannot take back what was already
sent. And the dashboard cannot say whether a failover was a 429, a timeout or a bad key.

**Fix.**
1. Count the tokens each attempt has sent.
2. Failure before the first token: fall back as today (invisible to the client).
3. Failure after the first token: end the stream with an explicit error frame (an OpenAI
   error chunk, or an Anthropic `error` event) instead of continuing to another provider.
4. Catch with `except Exception as err:` and put the error class plus a redacted detail
   (truncated to 200 characters) in the `fallback` event.
5. Optional: hold back the first few tokens before forwarding, to catch most early
   failures.

**What improves.** No more two-answers-in-one responses. Early failures still fail over
automatically, and late ones become explicit and retryable.

**Test.** Mock provider A to stream two chunks then raise: assert the client gets those
chunks plus an error frame and nothing from B. Mock A to raise before any chunk: assert
B's text arrives cleanly and the `fallback` event names the error class.

**Effort.** Small to medium. A note goes into `HARNESS-INTEGRATION.md`.

### 6. The cost budget ignores tool definitions

**Problem.** Both remote loops estimate input with
`estimate_tokens(sum(len(m.get("content", "")) for m in messages))`. Tool definitions are
not counted, even though `_estimate_prompt_tokens(messages, tools)` (`core/router.py:103`)
exists and the local relay already uses it.

**Why it matters.** `maxCost` is an enforced limit (`core/policy.py`). Around 26 KB of
schemas (≈6–7k tokens) go uncounted, so agentic turns can exceed `maxCost` while the
dashboard reports them inside budget, and the "input alone exceeds the budget" skip
misfires.

**Fix.** Use `_estimate_prompt_tokens(outbound, opts.tools)` over the post-gate payload,
in the shared loop from item 7.

**What improves.** `maxCost` holds for the largest and most expensive requests.

**Test.** Large tool list, tight `maxCost`, pricing configured: assert `budget_skip`.

**Effort.** A few lines.

### 8. Concurrent requests can overshoot a provider quota

**Problem.** Quota is checked before the call (`self.quota.state(...).exhausted`) and
recorded after it (`core/quota.py:184`), with seconds of network time in between.

**Why it matters.** Five parallel requests against a window with room for one all pass the
check. Harnesses running parallel sub-agents do exactly this. The result is a provider
lockout on free tiers and a surprise bill on paid ones.

**Fix.** `reserve(provider, estimated)` before the call, failing when it does not fit;
`settle(reservation, actual)` after; `release(reservation)` on failure. There is one event
loop, so keep the check-and-reserve free of `await` and no lock is needed.

**What improves.** Quota limits hold under concurrency, and failover happens before the
first provider is overspent.

**Test.** Five concurrent delegations, a quota that fits one: assert only one reaches the
provider.

**Effort.** Small to medium. Internal API only; the file format is unchanged.

### 5. A remote tool call can come back holding your real paths

**Problem.** `_rehydrate_tool_calls()` (`core/router.py:121`) puts originals back into
tool-call arguments before handing them to the harness. That is deliberate: a literal
`[file]` would break the call. But it means the remote model decides what to do with real
local values. `{"cmd": "rm -rf [path]"}` reaches the harness as the real path.

**Why it matters.** This is not a leak, since the remote never sees the value. It is
action safety: a prompt-injected remote can build destructive commands against real
targets. The harness's approval flow is the real defence, but only Outfall knows which
arguments were rehydrated.

**Fix.**
1. Report which arguments were rehydrated, in the response and as a `RouterEvent`
   (e.g. `call_1.arguments.cmd`), so the harness can require approval for them.
2. Optional: `privacy.rehydrateToolArgs: "always" | "never" | "safe-tools"`, where
   `safe-tools` takes an allow-list of tool names.
3. Document the trade-off in `HARNESS-INTEGRATION.md`.

**What improves.** The harness gets the information it needs to make the safety decision.

**Test.** The remote returns a call containing `[file]`: assert it is reported, and that
with `"never"` it stays a placeholder.

**Effort.** Small. It adds metadata only; no existing behaviour changes.

### 14. The privacy gate has no score

**Problem.** The fine-tune has a clear target (`six_tool_call%` > 80 %, `STATUS.md` §3).
The gate, which is the product's main promise, has no number. The tests prove specific
cases; they do not say how much real context gets through.

**Why it matters.** Without a number, a pattern change (item 3) cannot be judged better or
worse, over-redaction (which makes remote answers useless) is invisible, and the
marketing claim rests on examples rather than a measurement.

**Fix.** Build a labelled set of realistic messages with every sensitive span marked:
repo names, usernames, SCP git URLs, `password=` lines, IPs, internal hosts, person names,
and harness tool schemas. Measure:
- **leak rate:** marked spans that reached the outbound text (target: approaching 0);
- **over-redaction rate:** ordinary words wrongly replaced.

Report both in `STATUS.md` beside the tool-call table, and fail CI if the leak rate rises.

**What improves.** Every privacy change shows whether it helped, and the product's
central claim is measured the same way the fine-tune is.

**Test.** The evaluation itself, run in the suite against a pinned corpus.

**Effort.** Medium, mostly in labelling the corpus.

### 15. Parts of the codebase the review did not cover

**Problem.** The review covered the gateway, auth, the privacy gate, the vault, both
delegation loops, quota, the runners' subprocess calls and the worker wire format. These
were skimmed or skipped:
- `core/worker_train.py` and the Kaggle path (out of scope by request; `FAILURES.md`
  covers it);
- `core/runners/codespace.py`;
- `core/knowledge.py`, the cache of remote answers;
- `cli/`;
- `gateway/site/app.js`.

**Why it matters.** Two of these touch the privacy promise directly:
- **`knowledge.py`**: does it store *rehydrated* answers (real paths and names), and can
  a cached answer be served in a context it does not belong to?
- **`app.js`**: is event or answer text from a remote model ever inserted as HTML? If so,
  a remote model can run script in the dashboard, which holds the full-scope token.

**Fix.** Review `knowledge.py` and `app.js` first, then `codespace.py` and `cli/`. File
anything found as a new numbered item here.

**What improves.** A complete sign-off instead of a partial one.

**Effort.** Review time only.

---

## Tier 3 — housekeeping

### 9. Live-stream queues have no size limit

**Problem.** `asyncio.Queue()` without `maxsize` in `gateway/openai.py:339`,
`gateway/anthropic.py:165` and `gateway/api.py:595`, filled with `put_nowait`.

**Why it matters.** A slow reader (a background tab, a sleeping laptop) accumulates events
in memory for the life of the connection. `/api/events` stays open indefinitely and gets
every event. The replay history is capped at 500 (`EVENT_HISTORY_MAX`); the per-connection
queue is not.

**Fix.** `/api/events`: `Queue(maxsize=1000)`; on overflow, close the connection or send
a `{"kind": "gap"}` frame. The client already resumes with `Last-Event-ID`. Chat streams:
a bounded queue that cancels on overflow.

**What improves.** Memory stays flat however many slow dashboard tabs are open.

**Test.** Overfill without reading; assert the size stays capped.

**Effort.** Small.

### 10. Blocking subprocess calls inside async code

**Problem.** `AGENTS.md` says "asyncio only", but these run synchronously on the event
loop: `nvidia-smi` in `core/runners/hardware.py:42` (reached from
`gateway/runners_api.py:184`), `pgrep` in `core/runners/ollama.py:37`, and `Popen` in
`core/runners/llamacpp.py:291` and `core/runners/ollama.py:98`.

**Why it matters.** While they run, the whole gateway freezes, streaming completions
included. `nvidia-smi` can take seconds, so a dashboard refresh can stall model traffic.

**Fix.** Use `asyncio.create_subprocess_exec` with `asyncio.wait_for`, as
`core/runners/setup.py:_run` already does, or `asyncio.to_thread`. Cache the hardware
probe for 10–30 s.

**What improves.** The dashboard cannot stall model traffic, and the code follows its own
rule.

**Test.** Monkeypatch the probe to sleep 1 s; assert a concurrent `/health` answers within
100 ms.

**Effort.** Small.

### 11. `/v1/messages` silently drops content it doesn't support

**Problem.** `flatten_anthropic_messages()` (`gateway/anthropic.py:48`) keeps only `text`
blocks and rejects `image`, but silently drops `tool_use`, `tool_result`, `document` and
`thinking` blocks. The same file refuses unsupported top-level fields rather than
dropping them.

**Why it matters.** A client sending tool results gets an answer from a model that never
saw them: plausible, wrong, and with no error.

**Fix.** Return 400 for any non-`text` block, pointing to `/v1/chat/completions` for tool
relay.

**What improves.** Unsupported conversations fail immediately instead of producing
confident wrong answers.

**Test.** A `tool_result` block → 400 naming the block type.

**Effort.** A few lines.

### 12. AGENTS.md says `?token=` works for the API, but it doesn't

**Problem.** `AGENTS.md` lists `?token=` as an auth method. Server-side, `scopes_for()`
reads only `x-api-key` and `Authorization`. The dashboard JavaScript
(`gateway/site/app.js:98`) moves `?token=` into a header and strips it from the URL.

**Why it matters.** A harness author following `AGENTS.md` gets a 401 and suspects the key
or the gateway.

**Fix.** Reword `AGENTS.md`: `?token=` is accepted by the dashboard page only; API clients
must use a header. Do not add server-side query tokens, which end up in logs, shell
history and `Referer` headers.

**What improves.** The docs match the code, and nobody "fixes" it by adding a weaker auth
path.

**Effort.** One line.
