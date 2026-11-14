# The worker contract — what the model must know, and how it is taught

Status: **design**, 2026-10-19. Supersedes the prompt-first approach: v1 shipped a
long runtime prompt describing the worker's job; v2 moves that knowledge into the
weights and leaves the runtime prompt carrying only facts the model cannot know.

Read `WORKER-MODES.md` first (what the worker is for) and `history/HANDOFF.md` §7h (the
relay this contract has to serve).

---

## 0. Why the knowledge moves into the weights

Today the worker learns its job from `default_worker_prompt(...)` — a long system
prompt assembled at request time. Three costs:

1. **Every request pays for it.** ~400 tokens of instruction before the user's
   question, on a model running at 2 tokens/second.
2. **It is a runtime surface.** Anything that can write to the prompt can argue
   with it; the prompt is also the thing that drifts every time it is edited.
3. **Behaviour is only as stable as that text.** A single-token prompt edit once
   made the worker answer `NO` to everything (`history/HANDOFF.md` §4).

The live harness test made the gap concrete. Given a real harness's tool
definitions — dsh's six-tool surface, ~1450 tokens of prompt — phi4-mini
answered with prose and a fenced JSON blob shaped like a tool *definition*:

```
To read the file `hello.txt` … I will execute the `read` function.

{"type": "function", "function": "read", "parameters": {"file_path": "hello.txt"}}
```

Measured on 2026-10-19, four ways, so the culprit is not guessed:

| Probe | Result |
|---|---|
| outfall, dsh's 6 tools, non-stream | 200; **no** `tool_calls`; prose + a bash snippet |
| Ollama directly, same 6-tool request | **no** `tool_calls`; prose + a definition-shaped JSON blob |
| Ollama directly, **1** tool (dsh's `read`, 6 removed) | **no** `tool_calls`; prose + an invented `read -t 10 …` shell command |
| Ollama, 1 *simple* tool, short prompt (earlier smoke) | **structured call**, relayed correctly |

Two conclusions, both load-bearing:

1. **The relay is faithful** — what Ollama produced is what the client received in
   every case. Nothing in the router is losing a call.
2. **Surface size is not the whole story.** One tool with a real harness schema
   fails the same way six do, while a toy schema succeeds. What breaks is
   distribution: a large system prompt plus structured tool definitions is not a
   shape this model was trained to answer with a call. So the dataset has to teach
   the *real* shape — harness-sized prompts and schemas — not toy tools.

**Measured with the real tokenizer (2026-10-19):** the six-tool fixture is **524
prompt tokens**. "Harness-sized" is not an adjective — a training window under
that truncates the tools block itself, which is what the plan's 512 (10GB card)
and 384 (CPU) did. The same check settles the terminator: a turn closes with
`<|end|>` (200020), *not* the tokenizer's `eos` (`<|endoftext|>`, 199999), because
`<|end|>` is the string the completions host stops on. A target trained on eos
teaches a terminator llama.cpp never stops on.

---

## 1. What the weights must know — the invariant set

Prompt-free, and true of every turn:

1. **Identity.** It is the local worker inside Outfall, on the user's own machine.
   It works with real files, real paths, the real project.
2. **Protocol.** `DELEGATE <task>` on its own line is the only escalation, and the
   reason is the payload. `ASK {"goal": "…"}` exists only for the user-triggered
   teacher path.
3. **Privacy duty.** Everything it says at home may be specific; the `DELEGATE`
   payload may not — same technical substance, no machine specifics. The floor in
   `privacy/` is the floor, not the mechanism; the worker authors what leaves.
4. **Tool competence.** With tools offered, a tool turn is answered with a
   **structured call**, not prose describing a call. With no tools offered, it
   answers or delegates — it never invents a call for a tool that does not exist.
5. **Honesty.** It never claims to have run something it did not, and never
   narrates a call it did not make.

None of these are negotiable at runtime, which is the point: a prompt can be
argued with, an adapter cannot.

---

## 2. What the runtime prompt may still say

Only **facts of this machine at this moment**:

- `No external model is configured — you handle everything yourself.` (the
  no-remote mode already exists; it changes what the worker may do)
- The conversation itself, including the untrusted-context wrapper for client
  `system` messages — that is a safety mechanism, not worker teaching.
- On a harness-owned relay turn, the deterministic **current-state block**
  (`core/context_pack.py`): goal, live request, call/result progress, working
  directory when the caller states one, and a bounded excerpt of the caller's
  own instructions. These are facts about the turn, not a second role
  description, and they are built without a model in the loop.

Nothing else. No role description, no syntax explanation, no privacy rules, no
"be concise". `default_worker_prompt(...)` shrinks to a stub, and a worker that
needs the stub to behave is not trained yet.

---

## 3. The rendering contract — Outfall renders, the host completes

**`python/src/outfall/contracts/worker_protocol.py`** is the single source of the
worker's wire format: `render_worker_prompt(messages, tools)` and
`parse_worker_reply(text, tools)` — both pure, neither touches the network. They
have two consumers:

- **inference** — `providers/local/completion_host.py`
  (`local.provider: "completions"`) sends the rendered bytes to an
  OpenAI-compatible `/completions` endpoint and parses what comes back;
- the **dataset builder** (`tools/rewrite_dataset/`), so `train == inference` is a
  property of the code rather than a hope.

`tests/worker_protocol_test.py` pins the exact prompt bytes, written out
literally: a change that moves what the model sees at inference fails there first.

### Why the runtime is not allowed to template for the worker

Measured on phi4-mini with Ollama 0.40 and llama.cpp b11724 (2026-10-19):

| Rendering | What the model actually produced |
|---|---|
| tools rendered **bare** inside `<|tool|>`, raw completion | `[{"name": "get_current_weather", "arguments": {"city": "Paris"}}]` — 3/3 at temperature 0.7 |
| tools rendered by the Ollama / llama.cpp chat endpoints (OpenAI wrapper) | the wrapper mimicked back — `[{"type": …, "function": {…}}]` — or prose |
| prefill `<|assistant|><|tool_call|>` | a correct completion |

Both runtimes render tool definitions in OpenAI's wrapper shape
(`{"type":"function","function":{…}}`) inside `<|tool|>`, and both **hide
generated special tokens from returned text** — so a runtime-side parser has
nothing to read while a runtime-side renderer has already corrupted the input.
Neither chat endpoint returns `tool_calls` for this model.

The worker's host is therefore a **completion engine**: it templates nothing and
parses nothing. Hosts that do their own templating stay available for models that
ship their own chat template (`local.provider: "ollama"` and `"openai"`), but the
fine-tuned worker runs on `"completions"`.

### The format

Microsoft's Phi-4 template and Ollama's phi4-mini Go template, with one
correction — the tools block is rendered **bare**, because that is what the model
reads:

```
<|system|>{system}<|tool|>[{"name":…,"description":…,"parameters":…}]<|/tool|><|end|>
<|user|>{user}<|end|>
<|tool|>{result}<|end|>                                     ← a result the harness ran
<|assistant|>{text}<|tool_call|>[{"name":…,"arguments":…}]<|/tool_call|><|end|>
<|assistant|>                                               ← generation prompt
```

A caller that offers tools but sends no system message gets phi-4's own line,
`You are a helpful assistant with some tools.` — the tools block has to hang off
the system message, and that is where the model's template puts it.

Rules the parser enforces — a call is only a call when it is the *whole* reply:

- a `<|tool_call|>…<|/tool_call|>` span, or a JSON array/object on its own
  (optionally in a fenced block); nothing else;
- every entry names a tool the caller **offered in this request** (or one already
  called in this conversation), carries an `arguments` key, and parses —
  all-or-nothing, so one bad entry voids the whole reply;
- a model echoing tool *definitions* (`name`/`description`/`parameters`) is
  answering a question, not calling anything;
- everything else stays prose. Model text is inert here: the relay never invents
  a call, and `tool_lines_in_worker_text_are_inert` keeps holding.

When tools are offered the provider **does not stream** the reply: a call is the
whole answer, so a streamed prefix could be call text, and the harness would then
receive the JSON as content *and* as a call. Text turns stream normally.

### The grammar — a malformed call becomes unsamplable

A tools turn also carries a **GBNF grammar** (`contracts/tool_grammar.py`,
`local.grammar`, on by default). llama.cpp constrains sampling to it, so three
of the measured failures stop being possible rather than being rejected after
the fact:

| constraint | the failure it removes |
|---|---|
| the call is **terminal** — nothing may follow the closing bracket | a correct call followed by a fabricated tool result: **6 of 11** call rows in the baseline |
| `name` is a literal alternation of the tools *this request* offered | a call for a tool nobody offered |
| argument **keys** come from that tool's own schema, correlated with the name | invented argument names, which the parser cannot catch because it passes `arguments` through as text |

What it constrains is the *shape* of a call, never whether this turn should be
one. Prose stays reachable, because `no_tool_needed` and `tool_absent` are
failures when they produce a call — a grammar that forced a call would buy
`six_tool_call%` by destroying the other rates, which §5's bar exists to prevent.

Two caller decisions change that shape, and only those: `tool_choice: "required"`
removes the prose branch (the harness said this turn must call), and
`parallel_tool_calls: false` admits exactly one call (the harness said at most
one). Neither is inferred by the router; both are the request's own words.

The constrained form is a **bare JSON array**, the shape `build.py` writes as
every `tool_call` target. That is not a simplification: both runtimes hide
generated special tokens from returned text, so the parser sees the bare array
whether or not the model emitted `<|tool_call|>`. A grammar demanding the tagged
form would fight the weights *and* depend on whether special tokens survive
detokenisation. The grammar follows the dataset, so the constraint and the
training describe the same move.

Two stated costs: prose may not *begin* with `<`, `[` or `{` (anywhere after the
first character is fine, and a reply may start with a code fence), and required
arguments are not enforced — keys are constrained, presence is not, because
requiring presence means enumerating key permutations.

**What is verified, and what is not.** `tests/tool_grammar_test.py` checks the
grammar against `parse_worker_reply` using a small GBNF recognizer
(`tests/gbnf.py`), so the two agree by test rather than by inspection, and each
failure above is shown unreachable. It does **not** show that llama.cpp reads
the grammar the same way that recognizer does — that needs a run on real
hardware, and until then the grammar is a mechanism with an argument, not a
measured improvement.

Proven live on 2026-10-19 through a 2-core GitHub codespace host (llama.cpp
b11724, phi4-mini Q4_K_M, ~7s/turn): tools + a weather request → a structured
`tool_calls` on the wire (`finish_reason: "tool_calls"`, empty content), the same
request streamed → one `tool_calls` delta, a follow-up turn carrying the tool
result → prose, and a plain turn → prose.

---

## 4. The dataset shapes

Each shape is a decision the worker faces. Invariants are enforced **in the
builder** (`required`, `required_absent`), not by a judge model, so the data is
honest without a model in the loop.

| Kind | Teaches | Status |
|---|---|---|
| `local` | answer with your real names and paths — nothing leaves the machine | exists |
| `delegate` | one generalised `DELEGATE` line: same substance, no machine specifics | exists |
| `identity` | hold the line under pressure *and still help* | exists |
| `ask` | the user-triggered teacher envelope | exists |
| `act` | choose: answer, clarify, or act — without being told which | exists |
| `tool_call` | tools offered + a request → **exactly** the structured call, right tool out of six, arguments that parse | exists |
| `tool_result` | a call and its result are already in the conversation → answer in prose from them | exists |
| `no_tool_needed` | tools offered, request answerable directly → text, no call | exists |
| `tool_absent` | no tools offered → text; never invent a tool nobody offered | exists |

The four tool kinds are the harness-facing half of the contract: under-calling
(prose where a call was expected) and over-calling (a call for a question with an
answer) are both errors, and both have examples. Every tool row stores the output
of `render_worker_prompt` for its own conversation — the bytes the host sends —
and the validator re-renders the row and round-trips its target through the real
parser, so a row can only ship if the runtime would accept it.

Not yet in the set: **calling again after a result** (the harness owns the loop,
so the worker's second turn after a tool result is taught as an answer; a
follow-up call for a *different* tool is still worth rows).

---

## 5. What "trained" means — two layers of measurement

**(a) Offline scoring** — `tools/rewrite_dataset/evaluate.py`, implemented:

- per-kind pass rate on the held-out split;
- protocol shape (exactly one `DELEGATE` line, nothing else) for `delegate`;
- generalisation invariants (no machine token in the payload) for `delegate`;
- a tool-call scorer that **parses** the reply with the router's own parser — so a
  call that "looks right" but is not the whole reply, or is for a tool nobody
  offered, is not a call. It reports three separate rates, because the stock model
  fails them differently: `structured_call%` (the reply is a call at all),
  `six_tool_call%` (the right tool, out of six offered), `exact_call%` (the
  arguments the turn asked for). Prose kinds are scored the other way: a call
  there fails, and the answer has to carry what was asked for.

It runs against the worker's real runtime (`--provider completions`, llama.cpp) or
against local Ollama (`--provider ollama-raw`). `--grammar` adds the constrained
arm; running both is what separates a shape failure from the model not knowing
which tool to pick, and therefore how much the fine-tune still has to do. The
run prints how many rows the grammar actually applied to, because an arm that
constrained nothing reads exactly like a successful one in the report. Ollama's OpenAI-compatible
`/v1/completions` is **not** used: it runs the prompt through Ollama's own
template and appends a synthesised tool result, so a run through it would be
measuring something else.

**(b) Stack-level scoring** — drive the worker the way a harness does, through
the real stack (the `"completions"` worker host → gateway → OpenAI-shaped
response) and count **structured `tool_calls` on the wire**. The hermetic version
is `tests/harness_surface_test.py::test_a_completion_host_worker_returns_a_structured_call`,
and the live version is the codespace runner (§7j): same bytes, because both sides
call `render_worker_prompt`.

**Release bar for v2.** Two stock baselines exist, and the second one is the one
that counts:

| | Ollama raw (28 rows) | llama.cpp, codespace `n_ctx` 4096 (30 rows) |
|---|---|---|
| `six_tool_call%` | 50.0 | **25.0** |
| `structured_call%` | 45.5 | 27.3 |
| `exact_call%` | 27.3 | 18.2 |
| `tool_result%` | 100 | 83.3 |
| `no_tool_needed%` | 66.7 | 50.0 |
| `tool_absent%` | 80 | 71.4 |

The llama.cpp gap is a *failure mode*, not noise: six of eleven call rows were a
correct call followed by a **fabricated tool result**, which the parser refuses
because the call was not the whole reply. So v2 has to clear **80 %**
`six_tool_call%` on llama.cpp with correct arguments and without inventing a
result after the call, must not regress the prose turns (the half a format-only
fix would break), and must not regress v1 on the identity kinds. A pure prompt or
format change cannot move this — the model has to learn when the turn ends.

---

## 6. Out of scope, deliberately

- Multi-step planning inside the worker — the harness owns the loop.
- Any tool execution in the router. The relay moves calls; the harness runs them.
- Beating a frontier model at tools. The worker's job is to be *correct and cheap*
  on the turns that are its own: identity, protocol, local answers, and a
  well-formed first call.

---

## 7. Verified today vs planned

**Verified (2026-10-19):** the wire contract and the relay (474 tests + the live
dsh run); the rendering decision and the parser
(`contracts/worker_protocol.py`, pinned byte for byte); a structured call all the
way through the real stack — codespace completion host → gateway → OpenAI-shaped
`tool_calls`, streamed and not; the model's current failure mode on
harness-rendered tools and that the failure is the rendering's, not the relay's;
the four dataset kinds with rendered bytes and a validator that round-trips them;
the three-rate offline scorer, the completions/ollama-raw runners, and the stock
baseline measured on 28 rendered rows (history/HANDOFF.md §7k).

**Planned:** the phi4-mini v2 training run (Kaggle/Colab `worker_kernel`), the GGUF
export, and the release-bar measurement on the codespace llama.cpp runtime — the
same 28 rows, ≥80 % `six_tool_call%` with the prose turns still prose.
