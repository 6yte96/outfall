# FreeHand vs Pi/Outfall: prompt and tool-surface analysis

**Date:** 2026-12-09. **Source:** `freehand-src` at commit `6c94656` (MIT), plus `pi-src`, `pi-outfall` and this Outfall checkout.
Static reading only: nothing was run, installed or fetched. Paths are relative to `/home/byte/Area_51/out-fall/`, except `python/`
and `product/`, which are relative to the Outfall repo root. Counts are whitespace tokens of the named text.

| Text | Words | Chars | What was counted |
|---|---:|---:|---|
| FreeHand `prompt.md` | 202 | 1,152 | the whole prompt |
| FreeHand `bash` tool description | 56 | 318 | the tool's own description |
| FreeHand required `description` argument | 159 | 970 | that argument's description |
| Pi `system-prompt.ts` | 1,125 | 9,964 | whole file, code included |
| Pi preamble / docs section | 21 / 119 | 126 / 1,068 | the two literals |
| `pi-outfall` `OUTFALL_RULES` | 204 | 1,170 | preamble + rules, rendered |
| Outfall worker prompt, remote-aware | 235 | 1,417 | literals, placeholders filled |

Pi's *assembled* prompt was not assembled here: it also adds per-tool snippets, guidelines, skills, project instructions and cwd
(`pi-src/.../system-prompt.ts:157-185`), so 1,125 is the file, not the prompt; the measured static pieces sum to a lower bound of
153 words before those parts. Outfall worker counts decode the `router.py` literals, with `{model_id}` filled and
`{style}`/`{system_block}` empty, so a configured style adds words.
## 1. Why the FreeHand prompt is 202 words

It describes the runtime; it does not instruct. Each sentence states what the model could not discover by looking around: the loop
shape ("one loop that sends this conversation to you, executes the tools you call, and appends their results",
`freehand-src/src/freehand/prompt.md:1`), the only action surface ("Tool: bash.", `:3`), where context lives and that edits are
authoritative ("if the file changes, your version is what gets sent next", `:5`), how images enter (`:5`), and what the meter
reports and ends the task (`:7`).

What it leaves out: **the model** decides strategy, stopping, context management and what to inspect; policy forbids features that
decide for it ("no plan mode, todo tool, sub-agent tool, automatic compaction or approval prompt",
`freehand-src/AGENTS.md:47-49`). **The tool** carries operational detail in its schema (`agent.py:298-318`), which the prompt
never repeats. **The framework** runs the loop, executes tools, persists the transcript (`agent.py:1-20`), prints the meter
(`agent.py:1591-1597`), renders images (`agent.py:911-921`), speaks the wire formats, and loads `AGENTS.md` and skills into the
first user message (`session.py:1052-1075`) so project rules come from the project. **The frontier model** supplies quality: the
README concedes weaker models do worse and traditional harnesses then win (`freehand-src/README.md:35-36`, `:179-182`), under the
philosophy "give the model a shell, its own memory, and a meter, and let it decide everything else" (`README.md:130-131`; table
`:138-143`).
## 2. The one-tool design

`bash` accepts (`freehand-src/src/freehand/runtime/agent.py:298-318`): `command` (string, required); `timeout_s` (integer,
optional, default `bash_timeout_s` or 120 s at `:1496-1497`, clamped to 1–86400 at `:1502-1503`, process group SIGKILLed at
`:1539-1545`); `description` (string, required by the schema, appended in `tool_specs()` at `:294`); `additionalProperties: False`
(`:315`). It runs `bash -lc` as the given user in the configured workdir (`:304`, `:1504`, `:1518-1520`), combines stdout and
stderr, and truncates in the middle at `tool_output_max_chars` (default 40,000) with the full-output path (`:1556-1571`).

**Why one tool:** "one `bash` tool, from which the model builds what the task needs" versus "dozens of pre-designed tools"
(`freehand-src/README.md:141`). The model composes pipes, git, tests, package managers, Python and any CLI; one schema, no
tool-selection burden, a surface that cannot go stale. **Gains:** universality, composability, scripts, detached jobs, actions the
author never anticipated. **Losses:** structure. Pi's `edit` takes exact-match `oldText`/`newText` edits
(`pi-src/packages/coding-agent/src/core/tools/edit.ts:31-50`), `read` takes path, offset and limit (`tools/read.ts:17-22`),
and annotations such as `readOnlyHint` are what "permission extensions can use … to decide which calls to confirm"
(`core/extensions/types.ts:547-549`). One bash call cannot be classified that way: `rm -rf x` and `ls` are the same tool.

**The required description** is a contract with the person, not a safety control: active voice, the person's language, "the person
often reads this description without seeing the command", 5–10 words for simple commands, no echoing the command, no words like
"complex" or "risk" (`agent.py:279-291`); the test pins it across all three provider shapes
(`freehand-src/tests/test_tool_descriptions.py:13-24`, `:27-53`). It forces the model to state intent in words and makes the
activity feed readable. But the executor validates only `command`: `REQUIRED_ARGS = {"bash": ("command",)}` (`agent.py:366`,
checked at `:378-380`) — the schema enforces `description` at sampling time, the runtime does not. Its own description is 159
words, versus 202 for the whole prompt.
## 3. The context-file technique

`{transcript_path}` becomes `self.h / "transcript.json"` (`agent.py:918-921`). `load_transcript_if_edited()` hashes the file; when
it differs, the edited items are adopted (items appended since the edit are kept after them), a note reports the counts, and the
edit is journaled (`:1007-1046`). It runs between turns (`:1657`), before every call (`:1698`) and mid-turn (`:1845`). If the API
rejects the edit, the last accepted transcript is restored with the error shown (`:1730-1740`); `transcript.last_good.json` only
updates after acceptance (`:996-1005`).

After every turn the harness appends one line: `[harness] turn N | context X / W tokens | total in A (cached C) out O | $cost | M
min elapsed` (`:1591-1597`) — on by default (`:214`, `:251`) and part of the transcript (`:1847-1848`), so the model can delete it
too. To view an image the model adds `{image_part}` (`prompt.md:5`); `image_part()` builds a data URL for png/jpeg/gif/webp
(`:357-363`), rendered per provider (`:918-921`) and excluded from the text-size estimate (`:390-406`). "Reply without calling a
tool: that reply ends the task" (`prompt.md:7`) is enforced at `:1853-1854`; a reply cut off by the output limit is not a stop.

What it replaces: plan mode and todo lists (`AGENTS.md:48`); tool-choice instructions (one tool); output formats (no required
schema, only "say what was produced and where", `prompt.md:7`); automatic compaction (exists but off by default,
`README.md:145-147`); approval prompts (none, `README.md:204-205`). Context becomes an artifact the model edits like a file, not a
buffer the harness manages.
## 4. Techniques worth naming

- **Brevity, descriptive register, one action surface.** 202 words: "You are a coding agent. You run inside a minimal
framework: one loop that sends this conversation to you, executes the tools you call, and appends their results." (`prompt.md:1`)
The only tool is named in two words: "Tool: bash." (`:3`), with no tool-selection rules.
- **Ownership.** "Nothing else is decided for you. How you approach the task, how you use your context, and so on are all
yours to manage." (`:1`) With it: "We do not restrict how you complete the task; your goal is to complete it as efficiently and
accurately as possible, giving it your best effort." (`:1`)
- **Context delegated.** "Good context management should reduce overhead and remove irrelevant information from the
context so you can stay more focused and do better work." (`:5`)
- **Termination once, positively.** "When the task is done, reply without calling a tool: that reply ends the task, so say
what was produced and where." (`:7`)
- **No duplicated tool rules, no planning scaffolding.** Timeout and detached-job details stay in the bash description
(`agent.py:303-307`); there is no plan, todo, scratchpad or step-by-step text, by policy (`AGENTS.md:48`).
- **Facts, not persona; a meter, not a budget policy.** The only role statement is "You are a coding agent." (`:1`);
context, tokens, cost and time per turn let the model decide when to prune or stop (`agent.py:1591-1597`).
## 5. What this costs

**Safety:** bash runs with the user's permissions, no sandbox, no approval (`freehand-src/README.md:41-43`, `:204-208`), and the
prompt says "We do not restrict how you complete the task" (`prompt.md:1`); the container is the user's job, and untrusted repo
content reaches a model with a shell (trust only limits which `AGENTS.md` and skills load, `README.md:209`). **Discoverability:**
no hints on tests, layout or conventions beyond project files. **Structure:** no plan, todo or sub-agents (`AGENTS.md:48`); the
plan lives in the model's head or the editable transcript. **UI burden:** every call needs a 5–10+ word description
(`agent.py:279-291`), extra output tokens and a quality requirement each time. **Model dependence:** weaker models do worse
(`README.md:35-36`, `:179-182`); no compaction by default punishes a model that cannot prune, and no approval lets a destructive
model be destructive. One prompt for every task, too.
## 6. Length and structure comparison

- **`pi-outfall`'s Outfall section (204 w) is as long as FreeHand's entire prompt (202 w)**, and **Outfall's worker prompt
(235 w) is 33 words longer than FreeHand's prompt.**
- Pi's docs section alone (119 w) is 59% of FreeHand's prompt; Pi's file is 5.6× its length because it also holds types,
assembly and validation code.
- FreeHand's whole model-facing instruction budget, tool schema included, is 202 + 56 + 159 = **417 words**;
`pi-outfall`'s section plus Outfall's worker prompt is 204 + 235 = **439** across two layers.

Structure differs more than length: FreeHand is one flat prompt plus one tool schema (project rules arrive in the first user
message, `session.py:1052-1075`); Pi is sectioned and extensible (`system-prompt.ts:151-191`); `pi-outfall` adds one `outfall`
section (`pi-outfall/index.ts:306`); Outfall's worker prompt is one flat string per request
(`python/src/outfall/core/router.py:3638-3745`), tools supplied by the caller.
## 7. Recommendations

**(a) Shorter Outfall section for `pi-outfall`.** Replace `OUTFALL_PREAMBLE` and `OUTFALL_RULES` (`pi-outfall/index.ts:55-68`, 204
words) with this single constant (**138 words, measured**):

```text
You are Pi, the harness for Outfall: you own the tool loop, Outfall owns the boundary. The model behind this session is an Outfall worker running locally; the frontier is a capability, not the default.

Outfall stands between this harness and the frontier:
- The worker answers first. Only a brief it wrote can cross, through the fixed gate; the receipt is written before the call.
- router (default): the worker may delegate; do not bypass the route. local: nothing crosses. guide: a teacher procedure to apply with tools, not paste as an answer. private: nothing crosses; guide is refused with 400.
- You execute the tools; Outfall never does.
- A 400 is a conflict: name it and change the mode; do not retry the same request.
- /outfall-crossings shows the receipt; claim only crossings it shows.
```

It keeps the boundary, all four modes, private's 400, harness-executes-tools, conflict handling and the receipt rule; it drops the
duplicated read-before-claim and secrets lines (keep one copy in `OUTFALL_GUIDELINES`) and the repeated "worker first".

**Applied 2026-12-09:** the live `pi-outfall` section is **140 words** (142 rendered with the
`<outfall>` tags); "on the worker host" replaces "running locally" so a remote worker is accurate.
The two guidelines keep read-before-claim and secrets; the 400 rule lives in the section only.
Pi's system sections remain `preamble, tools, rules, docs, skills, cwd, outfall`.

**(b) What Outfall's worker prompt can learn.**

- **One move per turn, stated once.** It teaches the `DELEGATE` format, then re-teaches its content in three paragraphs
(`router.py:3724-3736`). State the line once, then at most two sentences: carry the work, omit the machine.
- **Short.** 235 words today; a sketch keeping the threshold, the line, the privacy contrast and the no-claim ending
measures **169 words** (a 28% cut, measured) — a sketch, not a drop-in.
- **No duplicated tool rules.** In a tools turn the surface is the caller's (`contracts/tool_surface.py`); never describe
tools in the worker prompt. It does not today; keep it that way.

**(c) What NOT to copy.**

- **Do not collapse Pi's read/bash/edit/write into one bash.** Pi's tools are structured, `edit` returns precise diffs,
`read` handles images and offsets, and annotations feed permission extensions (`extensions/types.ts:547-549`). The overlay's "You
execute the tools; Outfall never does" (`pi-outfall/index.ts:65`) assumes a real tool loop, and one bash call makes `rm -rf` and
`ls` indistinguishable to a permission layer.
- **Do not remove the gate/ledger or tool approval.** FreeHand has no frontier boundary and no gate
(`freehand-src/README.md:204-205`); Outfall's product is that boundary: only a checked brief crosses and the receipt precedes the
call (`pi-outfall/index.ts:60`). A 202-word prompt is safe there only because the user is the sandbox.
- **Do not adopt "no sandbox / no approval" or a model-editable transcript in Pi.** Pi owns sessions and the overlay
"never rewrites the conversation" (`index.ts:9-11`).
- **Do not copy "no plan mode" as a universal rule, or add a required `description` argument to every Pi tool
mechanically.** Pi users can add plan mode as an extension, and Pi's UI already renders name and arguments; add the description
only where a human-facing activity feed consumes it.
## 8. Technique table

| Technique | FreeHand | Pi/Outfall today | Verdict |
|---|---|---|---|
| Prompt as runtime description, not rulebook | 202 w, zero rules | Pi: role + rules + 119-w docs; overlay: 204 w of rules | **Adapt** — trim the overlay |
| One universal tool | bash only | read, bash, edit, write (+ optional grep/find/ls) | **Reject** for Pi |
| Model-editable context | `transcript.json` is authoritative | Pi owns the transcript; overlay never rewrites it | **Reject** in the overlay |
| Termination = reply with no tool | explicit (`prompt.md:7`) and enforced (`agent.py:1853`) | Pi's loop ends the run on no tool calls (`agent-loop.ts:267-301`) | Already true |
| Required natural-language description | schema-required, for the human feed | Pi tools have arguments but no separate description | **Adapt** where a UI reads it |
| No duplicated tool rules | tool schema owns details | Overlay repeats 400/secrets/read rules in rules + guidelines | **Adopt** — one copy |
| Project rules from project files | `AGENTS.md` in first message (`session.py:1052-1075`) | Pi `project_context` (`system-prompt.ts:172`); Outfall has `context_pack` | **Adopt** |
| No planning scaffolding | none, by policy (`AGENTS.md:48`) | Pi plan mode is an optional extension; Outfall worker has none | **Keep** |
| Automatic compaction | optional, off by default | Pi compacts on threshold (`agent-session.ts:853`) | **Reject** for Pi |

## Sources

`freehand-src/src/freehand/{prompt.md}`, `runtime/agent.py`, `session.py`, `AGENTS.md`, `README.md`,
`tests/test_tool_descriptions.py`; `pi-src/packages/coding-agent/src/core/{system-prompt.ts, tools/{bash,read,edit,write}.ts,
extensions/types.ts, agent-session.ts}`, `pi-src/packages/agent/src/agent-loop.ts`; `pi-outfall/index.ts`;
`python/src/outfall/core/router.py`, `contracts/{worker_protocol,tool_surface}.py`.
