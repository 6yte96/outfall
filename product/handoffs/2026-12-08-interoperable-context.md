# Interoperable Context — the portable-context pillar

**Date:** 2026-12-08. **Source:** Ivan Zhao’s X post, 2026-12-07:
<https://x.com/ivanhzhao/status/2129992661776175355> ·
<https://interoperable-context.org/letter>. **Status:** strategic signal; no
0.3.0 change. The pillar belongs in 0.4.0+.

## What happened

On 2026-12-07, **OpenAI, Microsoft, Nvidia and Notion** published the
**Interoperable Context** letter and opened a working group
(`join@interoperable-context.org`).

Ivan Zhao: *“Customers’ context belongs to customers, and it should work across
every model and every agent.”*

The letter commits the signatories to adopt and extend standards that make
context portable. It names **MCP, AGENTS.md, Agent Skills and Agent Plugins** as
the existing foundations. There is **no new specification and no timeline**.
Anthropic (which originated Agent Skills and MCP) and Google are not
collaborators.

## What it covers — and what it does not

**Covered:**
- a knowledge base shared across agents;
- plugins, skills and instructions reused from one source;
- documents and artifacts one agent creates and another can use.

**Explicitly left private:**
- conversation histories;
- memories;
- personalization;
- other internal state.

The group is a **political signal** for portable skills and documents, not a
technical standard for the thing that makes an agent *yours*: the accumulated
memory and the rules.

## Why it matters to Outfall

1. **It validates the ownership thesis.** Four major players publicly say
   customers’ context belongs to customers. That is the market moving toward
   Outfall’s story.
2. **It validates the portability pillar.** Users should be able to change
   models and agents without recreating their instructions, skills and
   documents.
3. **It leaves the most valuable layer out.** Memories and personalization are
   explicitly allowed to stay locked. Outfall’s differentiator is exactly that
   layer: **owned, portable memory, rules and receipts** — local-first, not a
   vendor’s internal state.
4. **It sets the standards Outfall should adopt.** AGENTS.md, Agent Skills,
   Agent Plugins, MCP. Outfall should load them, not invent a parallel format.

## Outfall’s pillar: owned, portable context

**They make skills portable. We make the context that matters — memory, rules,
receipts — portable, local, and yours.**

Three layers:

| Layer | Standard / format | Who owns it |
|---|---|---|
| **Instructions / skills / plugins** | AGENTS.md, Agent Skills, Agent Plugins, MCP | adopt and extend |
| **Memory / preferences / lessons** | Outfall context export (JSON/SQLite), Songe lessons | the user; local; exportable |
| **Rules / consent / receipts** | Outfall constitution + crossing ledger | the user; local; verifiable |
| **Frontier access** | capability calls (`consult`/`delegate`) | Outfall’s boundary |

The user can move the first layer with existing standards. Outfall adds the
layers the working group leaves locked: the memory, the rules and the receipt.

## What to adopt

- **AGENTS.md** — the Pi reference client and the base URL should read it.
- **Agent Skills / Agent Plugins** — the Pi package should load them; the base
  URL should expose them.
- **MCP** — the harness/tool surface; Outfall already supports MCP in the Pi
  reference path.
- **Outfall context export** — `outfall context export|import`: memory,
  constitution, receipts, lessons, skills; a JSON/SQLite bundle; import into a
  new model/agent. This is the “right to leave” in practice.
- **Songe lessons** — map the local lessons to the export; the adapter and the
  experience log remain local.
- **Join the working group** — `join@interoperable-context.org`; bring the
  local/privacy/receipt angle. Publish an implementation note; do not wait for
  their spec.

## What not to do

- **Do not wait for a specification.** The letter has none; the useful standards
  already exist.
- **Do not over-invest in the politics.** The group is big-player-led; the moat
  is the local context and the receipt, not a seat at the table.
- **Do not claim “memories are portable” until the export exists.** The group
  explicitly excludes them; Outfall can own that claim, but only with a format.
- **Do not let the group define the moat.** Skills and documents are becoming
  commodities; the owned memory, rules and receipts are not.

## Product impact

- **0.3.0:** no change. The Boundary Beta is locked; portable context is not a
  release claim.
- **0.4.0:** context export/import; AGENTS.md/skills in the Pi reference; the
  memory schema is exportable; the receipt links memory and rules.
- **0.5+:** Songe lessons/adapters in the export; the training-export record for
  hosted training; the user can move the whole context to a new model/agent.
- **GTM:** “Your context belongs to you” is now mainstream; Outfall is the
  **local home** for it, with the boundary and the receipt. The security buyer
  gets a standards-based portability story; the developer gets one base URL.

## The one line

**They made skills portable. We make the context that matters — memory, rules,
receipts — portable, local, and yours.**
