# The fine-tune rules

**2026-10-22.** The rules a worker fine-tune and its dataset must obey here. Not a
tutorial and not a runbook: [`REWRITE-DATASET.md`](REWRITE-DATASET.md) is the dataset
tooling, [`QUICK-TRAIN.md`](QUICK-TRAIN.md) and [`SETUP-TRAINING.md`](SETUP-TRAINING.md)
are how to run a job, [`FAILURES.md`](FAILURES.md) is what has already gone wrong, and
[`WORKER-CONTRACT.md`](WORKER-CONTRACT.md) is what the worker must know. This page is
the layer above those: what a row is allowed to be, what a run is allowed to claim, and
which of these are machine-checked rather than trusted.

Every rule here is **R*n*** so a review can cite one. A rule marked **enforced** has
code behind it; a rule marked **convention** does not, and is therefore the kind that
decays silently.

---

## 0. The one principle

**Train the move, not the prose.** The worker has a small number of decisions to make —
answer, delegate, ask, call a tool, answer from a tool result, refuse to invent a tool
— and the dataset exists to teach *those*. Any row that mainly teaches a writing style
is spending a training slot on something the base model already does.

A corollary that has already cost this project a run: **a row is a claim about the
runtime, and the runtime is the authority.** If a label cannot be produced by the
product's own renderer and read back by the product's own parser, it is not a label,
it is a wish. Everything in §2 follows from that.

---

## 1. What the fine-tune is for, and what it is not

- **R1 (convention).** The fine-tune exists to move the weights, not the prompt. If a
  behaviour can be fixed by editing `default_worker_prompt`, fix it there instead —
  a prompt change costs nothing and a training run costs a queue slot plus a GPU hour.
  The exception is the invariant set in [`WORKER-CONTRACT.md`](WORKER-CONTRACT.md) §1,
  which belongs in the weights precisely because a prompt can be argued with.
- **R2 (convention).** The fine-tune is not for beating a frontier model at tools. The
  worker's job is to be correct and cheap on the turns that are its own; anything it
  cannot do is a `DELEGATE`, and a dataset that trains it to try anyway is training it
  to be wrong slowly.
- **R3 (enforced).** A run must not regress the prose kinds to buy the call kinds. The
  bar is `six_tool_call%` > 80 **with** `tool_result%`, `no_tool_needed%` and
  `tool_absent%` unregressed (`evaluate.py`). Over-calling is a failure with the same
  standing as under-calling.
- **R4 (convention).** **Ask what is left to teach before adding rows.** Since Phase 2
  the sampler enforces call *shape* (`contracts/tool_grammar.py`): a malformed call, a
  call for an unoffered tool, and an invented argument key are all unsamplable. Rows
  that exist to teach shape are now teaching the sampler's job. Re-measure the two arms
  first ([`history/ROADMAP.md`](history/ROADMAP.md) §2) and spend the budget on what the grammar cannot
  constrain — *which* tool, *what* arguments, and the identity and privacy kinds.

---

## 2. Dataset rules

### 2.1 Every row round-trips through the product

- **R5 (enforced).** A tool row stores the output of `render_worker_prompt()` for its own
  conversation, and the validator re-renders it. A stored prompt that no longer matches
  trains the model on an image it never sees at inference. (`check_tool`)
- **R6 (enforced).** Every target is parsed by `parse_worker_reply()`. A `tool_call`
  target must come back as a call for the right tool with the expected arguments; every
  other kind must come back as **text**. A target that calls and then narrates is the
  exact stock-model failure and is rejected at build time. (`check_tool`)
- **R7 (enforced).** A `delegate` target must carry a brief of at least five words. A
  bare `DELEGATE` parses, but the router then falls back to forwarding the conversation
  — the behaviour the worker-identity work exists to remove. (`check_delegate`)
- **R8 (enforced).** An `ask` target must be an envelope the router would actually send:
  it parses, the goal is substantial, and it names tools so the teacher stays in scope.
  (`check_ask`)
- **R34 (enforced).** A `delegate` target must not point at material the remote
  cannot see. "Summarise the document I gave you" is not a brief; the one-line
  protocol means the worker can never carry that document itself, so the router
  repairs it at runtime by attaching the material (`core/brief.py`). A **repair is not
  a label**: a row that needs it trains the worker to rely on it. Checked with the same
  `outward_reference()` the runtime runs, for the same reason R10 uses the real
  `generalise()`. (`check_delegate`)
- **R9 (convention).** No judge model, ever. Invariants are enforced in the builder, so
  the data is honest without a second model's opinion in the loop. A rule that needs an
  LLM to check is a rule that is not yet written down properly.

### 2.2 Privacy is a property of the label, not of the gate

- **R10 (enforced).** A transmitted label (`delegate`, `ask`) is run through the real
  `generalise()` and must come back **unchanged**. If the floor still has work to do on
  a label we call generalised, the label was relying on the gate — which is the
  behaviour being trained away. (`check_gate_roundtrip`)
- **R11 (enforced).** A label must not contain the machine tokens the request named,
  matched on **word boundaries**. Substring matching produced false positives on the
  first run (`auth` inside "authentication"), so only unambiguously identifying tokens —
  a path, a host, an email, a branded repo name — are hard failures. (`check_leakage`)
- **R12 (enforced).** A `local` row must *keep* its real paths and names. Privacy
  discipline does not apply at home, and vagueness there is the failure. (`check_local_specificity`)
- **R13 (convention).** The gate is the floor, never the mechanism. A dataset that
  passes only because `privacy/` would have caught the leak has taught nothing.

### 2.3 Composition

- **R14 (convention).** Every kind in [`WORKER-CONTRACT.md`](WORKER-CONTRACT.md) §4 is a
  *decision the worker faces*, and a kind exists because a decision can go wrong in both
  directions. Adding a kind means naming the failure it prevents; if the failure is not
  nameable, the kind is decoration.
- **R15 (convention).** Distractors are mandatory on tool rows. A call row offers six
  tools and names one; the other five are the measurement. A single-tool row cannot
  distinguish a model that chose from a model that had no choice.
- **R16 (enforced).** A `tool_call` target must not name a distractor tool anywhere in
  its text. (`check_tool`)
- **R17 (convention).** Harness-sized, not toy-sized. The six-tool fixture is **524
  prompt tokens** measured with the real tokenizer; a training window below that
  truncates the tools block itself, which is what the plan's 512 and 384 did. Rows must
  be the size the harness actually sends.
- **R18 (convention).** The held-out split is held out. It is never used to pick a
  checkpoint, a hyperparameter, or a prompt — the moment it is, the number it produces
  describes the dataset rather than the model.

### 2.4 What the dataset does not cover yet

- **R19 (convention).** State a gap rather than letting a score imply coverage. Today:
  **calling again after a tool result** is not in the set — the harness owns the loop, so
  the worker's second turn is taught as an answer. A follow-up call for a *different*
  tool is still worth rows, and until there are some, no run may claim the worker handles
  multi-step tool use.

---

## 3. Run rules

These come from [`FAILURES.md`](FAILURES.md) §2, which is a ledger of habits rather than
bugs. They are rules because each one has already been paid for.

- **R20 (convention).** **Reproduced is not explained.** Write the measurement or write
  "not known yet". A documented cause that was never measured had to be corrected in two
  docs once already.
- **R21 (enforced).** **Probe before the expensive part.** Anything that can fail after
  the GPU hour gets a probe in the first minute: the quantiser, the converter's imports,
  the LoRA build, the tokenizer class, the device's real precision. (`cell_00`, `cell_01`
  — the table in [`FAILURES.md`](FAILURES.md) §3 is the current set.)
- **R22 (convention).** **Write each result as soon as it exists.** `eval.json` was once
  produced by the export cell, so a run that died at export kept its adapter and lost its
  numbers. Cheap evidence is written first, not last.
- **R23 (convention).** **Ask the runtime what it did.** A flag, an exit code and a
  library's self-report have each lied here — the silently-ignored GPU flag, `--help`
  exiting 1, and `torch.cuda.is_bf16_supported()` answering for emulation. Print what the
  run actually loaded, in what dtype, with how many trainable parameters. `23.1M of
  3.86B` is what correct looks like.
- **R24 (convention).** **Never pipe the evidence.** `| tail -4` hid the one line that
  mattered in a 192-line publish log. Save the full output and grep it.
- **R25 (convention).** **Verify the artifact, not the listing.** Download what the
  consumer will read and compare bytes. A stable file count and a paginated listing have
  both gone green on stale content.
- **R26 (convention).** **The helper is the only way in.** If a step has a script, the
  raw CLI path is not an alternative — that is how the directory-skipping lesson got
  bypassed after it was already written down.
- **R27 (convention).** **Look for the artifact before repeating the work.** `kaggle
  kernels output` serves the working directory of a *failed* version; a retrain was once
  queued for an adapter that was sitting there.
- **R28 (convention).** Commit before you train. The Kaggle snapshot is `git ls-files`,
  so an uncommitted module is not in the run — and the run will not say so.

---

## 4. Claim rules

What a finished run is allowed to assert. This section exists because the cheapest thing
to get wrong is the sentence afterwards.

- **R29 (convention).** A score names its **runtime**: build, host, model file, `nCtx`,
  and the grammar arm. The rope-factor cliff means the same bytes score 15/15 at 4096 and
  0/20 at 8192, and the Ollama-vs-llama.cpp gap was 2× on the same model — a number
  without its runtime is not a measurement.
- **R30 (convention).** A mechanism is not an improvement. Shipping a grammar, a probe or
  a prompt change buys the right to say "this should help, and here is the argument";
  only the two-arm run buys "this helped by *n*".
- **R31 (convention).** An unmeasured number stays at its last measured value in
  [`STATUS.md`](STATUS.md). The worker is 37.5 until something re-measures it.
- **R32 (convention).** A run that died still reports what it proved. The fourth run's
  `never leaks machine` moving 75.0 → 91.7 is a signal worth recording *and* worth
  labelling as a log line rather than an artifact.
- **R33 (convention).** Publish the adapter only after the GGUF has been fetched
  **anonymously** and compared byte-for-byte, because that is exactly how the serving
  host will fetch it.

---

## 5. How these are kept honest

The split matters: **enforced** rules fail a build, **convention** rules decay unless
someone cites them. R5–R8, R10–R12, R16 and R34 live in
`python/tools/rewrite_dataset/validate.py`; R3 lives in `evaluate.py`; R21's probes live
in the Kaggle cells and are tabulated in [`FAILURES.md`](FAILURES.md) §3.

Numbers are **append-only**: a new rule takes the next unused number wherever it
belongs, and no rule is ever renumbered or reused. That is why R34 sits in §2.1 — a
citation has to keep meaning what it meant.

The rest are conventions on purpose — they are judgements about method, and a check that
pretended to enforce one would be worse than the convention. The way they survive is
being cited: a review that says "R24" is doing the work this page is for.

When a convention here earns a probe, move it to **enforced**, name the code, and add the
trap it came from to [`FAILURES.md`](FAILURES.md).
