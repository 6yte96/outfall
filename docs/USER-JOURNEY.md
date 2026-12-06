# The user journey — one command, no hand-edited config

**Status:** design of record, 2026-11-05. §7 is shipped except publishing. This is the contract for anyone who is
not us. If a step here needs a flag, a JSON edit, or knowledge of the codebase,
it is a bug.

---

## 0. Why this document exists

The product worked for its authors and nobody else. Every demo step assumed
knowledge a user does not have:

- which model id to put in a harness's `models.json`;
- that `--no-tools` was required to reach delegation;
- that tool relay quietly needs Ollama, not the bundled llama.cpp;
- which port, which key, which config file.

An agent can discover those by reading `python/src/outfall/`. A person cannot. This doc
removes that requirement, and it names the limitation we were hiding.

---

## 1. The one command

```bash
outfall
```

That is the product. It must:

1. **find or create a config** — no `--config`;
2. **detect a worker** — if none, set one up (one interactive choice, hardware-aware);
3. **start the gateway** — pick a free port, generate a token, write nothing secret to logs;
4. **print one block a person can act on**:

```text
  outfall is running          http://127.0.0.1:8787
  dashboard                   http://127.0.0.1:8787/dashboard?token=…
  worker                      qwen3-4b · llama.cpp · tools yes

  Use it from pi:
    outfall connect pi
    pi --provider outfall --model router "…"
```

Flags stay, but every one of them has a default that works on a fresh machine:
`--port` (free port), `--api-key` (generated), `--launch` (on when a model is
configured), `--connect-pi` (offer, don't require).

## 2. Capability detection, not guessing

The first screen must answer three questions with observed facts:

| Question | How it is answered | If the answer is no |
|---|---|---|
| Is there a worker? | probe the configured host; if none, probe `127.0.0.1:11434` (Ollama) and the models dir | offer setup, with the smallest model that fits the RAM |
| Can it relay tools? | the host, not the model: `completions` + a fine-tuned worker, or a native tool-calling host | **say so in the status line**, and say which hosts would fix it |
| Will anything cross? | post a key, or run fully local | local-only is a valid, labelled state, not a failure |

**The honest limitation, stated in the product:** native tool relay needs either
Ollama (which renders the model's own template and returns OpenAI tool calls) or
a worker trained on Outfall's wire format. The bundled llama.cpp path is
prose-first today. Hiding this is what produced a demo that only its authors
could run.

## 3. The control surface is the dashboard, not a file

Each tab answers one user question, in their words:

| Tab | Question it answers |
|---|---|
| **Status** | is it working, and what is it doing right now? |
| **Worker** | which model am I running, and can I change it? |
| **Models / Runtimes** | what is installed, what can I download, what does this machine support? |
| **Keys** | which frontier provider am I paying, and is the key live? |
| **Routing** | when does work escalate, and to whom? |
| **Crossings** | what left this machine, exactly? |
| **Decisions** | what did it choose, and why? |
| **Config** | raw escape hatch, not the primary path |

A user must be able to go from *no key* to *delegation works* without opening
`outfall.config.json`.

## 4. Harness connection is a command, not a tutorial

```bash
outfall connect pi        # writes the provider block, prints what changed
outfall connect claude    # same for an Anthropic-shaped client
```

The command prints the exact next command to run, and says what it wrote and
where (with the backup path). No hand-assembled JSON, no model ids to copy.

## 5. What "full control" means, concretely

- Every default is **visible and overridable** in the dashboard (`/api/config` is
  the same surface the CLI writes).
- Every escalation is **inspectable** (Crossings: payload, kept fraction, tier).
- Every decision is **inspectable** (Decisions: mode, reason, signals).
- Turning features on/off is a **toggle**, not an edit: tool relay, auto-ask,
  private-by-default, delegation targets.
- Nothing is enabled that the user did not see: no outbound call without a
  provider the user added.

## 6. Acceptance tests for onboarding

These are the things to run before a release, on a clean machine:

1. `pip install outfall` in an empty container, then `outfall` → a URL, a worker,
   and one answered question. **Under 10 minutes, no flags.**
2. `outfall` again → it reuses the config and does not re-download.
3. `outfall connect pi` → `pi --provider outfall --model router "…"` answers.
4. Delete the provider key → Status says "local only" and nothing crosses.
5. `outfall status` and the dashboard agree, character for character.

If any of those needs a flag, the journey failed.

---

## 7. What this changes in the code

| Change | Why |
|---|---|
| `outfall` with no subcommand = `up` | the one command |
| `up` = detect → (init) → serve → print the block | no flags, no config file editing |
| worker detection probes Ollama and the models dir | the default must be something that works |
| status reports `tools: yes/no` with the reason | the limitation becomes a labelled state |
| `outfall connect <harness>` for pi and one more | harness setup is a command |
| every flag keeps a working default | flags are overrides, not requirements |

---

## 8. Status (2026-11-05)

| Contract | State |
|---|---|
| bare `outfall` finds a worker, serves, prints one block | **shipped** |
| capability detection (configured host → Ollama → guidance) | **shipped** |
| `outfall init` sets up Ollama, pulls, proves, writes config | **shipped** |
| dashboard: switch worker model, pull by name | **shipped** |
| dashboard: provider keys | already existed |
| dashboard: edit routing without the file | **shipped** |
| connect a harness, with this gateway's port and key | **shipped** (`GET /api/connect` + copy) |
| `pip install outfall` on a clean machine | **blocked** — wheel built, needs a PyPI token |
| demo recorded on this path | pending (founder) |

The acceptance tests in §6 are the release gate: run them on a clean container
before publishing, not after.
