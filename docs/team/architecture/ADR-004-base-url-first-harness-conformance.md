---
type: decision
status: accepted
created: 2026-12-17
description: The base URL is Outfall's primary product surface; harness breadth is protocol conformance, not Pi-first onboarding or per-harness branches. Pi stays an optional reference client.
tags:
- base-url
- harness
- compatibility
- conformance
- gateway
- pi
- 0.4.0
generated:
  by: agent:architect
  at: 2026-12-17T00:00:00Z
---

# ADR-004 — Base URL first; harness support is protocol conformance

## Context

Outfall's distribution surface is one base URL speaking the OpenAI Chat, OpenAI
Responses and Anthropic Messages wire formats. The gateway already implements
those three surfaces, the capability contract and tool relay.

But today the onboarding docs, CLI convenience and demo still lean toward
**pi**: the quickstart shows `outfall connect pi` as the way to attach a
harness, and `outfall serve --connect-pi` writes Pi's config. Pi is only one
reference client. Many users run Claude Code, Codex CLI, OpenCode, Cline/Roo
Code, Continue, Goose, Cursor/Zed, Aider, OpenHands/LiteLLM, Hermes Agent or a
plain OpenAI/ Anthropic SDK. A Pi-shaped welcome limits adoption and makes
Outfall look like a Pi add-on rather than a universal control plane.

At the same time, `docs/HARNESS-ARCHITECTURE.md` already has a compatibility
matrix with recipes for many of those harnesses, but only some wire paths are
pinned by tests; the site handoff explicitly warns that harnesses such as Claude
Code and Cursor are **not tested integrations**. We must not confuse a protocol
recipe with a certified integration.

**Founder direction 2026-12-17:** push toward the base URL right now and support
more harnesses; do not limit users to Pi. The Knowledge Box/own learning wheel
(ADR-003) remains the next product layer, but the base URL/harness reach comes
first.

## Decision

1. **The base URL is the product surface.** After `outfall init` and
   `outfall serve` (or running `outfall`), the primary output is:

   - the base URL(s): `http://127.0.0.1:8787/v1` for OpenAI Chat/Responses and
     `http://127.0.0.1:8787` for Anthropic Messages;
   - auth header options and token scope;
   - model ids (`router`, `local`, `guide`, provider/model ids);
   - copy-paste blocks for OpenAI Chat, OpenAI Responses, Anthropic Messages and
     an SDK/curl snippet;
   - a link to the harness matrix/recipes. No onboarding path may require Pi.

2. **Pi is an optional reference client, not the distribution.**
   `outfall connect pi` and `--connect-pi` remain convenience tools. README/docs
   quickstarts lead with base URL + API key + model; Pi lives under reference
   harnesses. No core feature, test or acceptance gate depends on Pi.

3. **Harness support is protocol conformance, not per-harness product code.**
   All harnesses enter through the three wire surfaces. No harness names in
   `core/router.py`; no forks/vendored harness. The only adapter code is a
   protocol adapter for a genuinely new wire format.

4. **Make the harness matrix honest and actionable with three labels:**

   - **Certified** — documented recipe + wire-fixture test + a recorded live
     end-to-end run on a named version; only then shown as tested.
   - **Recipe / compatible** — known to use a supported surface/fields and has a
     config snippet, but no live certification yet.
   - **Adapter gap / unsupported** — needs a field/shape Outfall does not
     honour; the 400 names the field and the gap is documented. No silent
     dropping.

   Current truth: the OpenAI Chat, Responses and Anthropic wire contracts are
   covered by hermetic surface tests and the Qwen4 gateway/E2E evidence; Pi has
   a recorded live run. Other rows in the matrix are recipes pending per-harness
   live certification. The README/site must not advertise untested harnesses as
   integrations.

5. **Conformance program — priority list:**

   1. generic OpenAI Chat + Responses SDK and Anthropic SDK (canonical wire
      fixtures; all field/stream/tool shapes);
   2. Pi (existing live reference; keep optional);
   3. OpenCode, Hermes Agent (same OpenAI-compatible orchestration surfaces);
   4. Claude Code (Anthropic Messages), Codex CLI (Responses);
   5. Cline/Roo Code, Continue, Goose, Aider, OpenHands/LiteLLM, Cursor/Zed only
      when a wire fixture/recipe is added and tested. Each gets: a fixture in
      the hermetic suite (including streaming and tool-call/tool-result turns),
      a recipe snippet, and a live certification record or an explicit “recipe
      only” label.

6. **Compatibility policy stays strict where it matters:** add safe accepted
   no-op fields only with a documented reason and `/v1/capabilities` exposure;
   reject unsupported feature fields with 400 naming the field; never silently
   drop a field that changes behaviour. The capability document remains the
   authoritative contract.

7. **Optional config writers only where necessary.** A harness that needs a
   config file merge can get a `outfall connect <harness>` helper later (backup
   \+ 0600, same safety as Pi), but the default path is environment/URL
   configuration. `outfall connect` is not required to “support” a harness.

8. **Priority over the Knowledge Box.** 0.4.0 slice A = base-URL onboarding,
   harness conformance/recipes and capability/copy output; 0.4.0 slice B =
   Knowledge Box + Quick learning (ADR-003); 0.5.0 = eval-gated adapters. The
   base URL work must not wait for the knowledge box or Songe/Songe-like
   integration.

## Rejected options

| Option                                                  | Why not                                                                                                           |
| ------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------- |
| **Pi-first onboarding / `connect pi` as the main path** | Limits users, makes Outfall look Pi-specific; harnesses that speak OpenAI/Anthropic need only a URL and key.      |
| **Per-harness branches or forks in the router**         | Maintenance explosion, violates the protocol-conformance architecture; breaks the one-control-plane thesis.       |
| **Support only OpenAI Chat**                            | Loses Claude Code/Anthropic clients and Codex/Responses clients; the three surfaces are already a differentiator. |
| **Silently accepting unknown fields**                   | Hides capability gaps and produces different behaviour than the harness asked for.                                |
| **Claiming every matrix row is tested today**           | False; only the wire contracts and Pi have recorded evidence. Use Certified / Recipe / Gap labels.                |
| **Building our own agent runtime/chat UI**              | Outfall is the control plane; the harness remains the client.                                                     |
| **Native plugins per harness first**                    | Slow and brittle; base URL + protocol conformance reaches many harnesses at once.                                 |

## Consequences

- **Onboarding rewrite:** README/quickstart, `outfall`/`serve` startup output
  and the dashboard need a “Connect any harness” block (base URL, auth, model
  ids, OpenAI Chat / Responses / Anthropic snippets, matrix link) with Pi moved
  to reference status.
- **Test growth:** new wire-fixture conformance tests for representative harness
  payloads and streaming/tool shapes; live certification runs recorded in docs
  with date/version; the compatibility matrix gets status labels.
- **No change to the boundary:** tool relay stays local, strict unsupported
  fields still 400, auth/private/guide/local-only promises unchanged.
- **Knowledge Box remains scheduled** (ADR-003/plan) but is slice B of 0.4.0;
  base URL/harness reach is slice A now.
- **0.3.1 is unaffected:** its release is tagged; PyPI publish remains blocked
  on the founder trusted-publisher fix.

## Implementation

Task graph:
[`../plans/2026-12-17-base-url-harness.md`](../plans/2026-12-17-base-url-harness.md).

## Status

Accepted 2026-12-17 on the founder's direction: “pushing more towards the base
url right now and support for more harness, bcz it limits the user if we go with
pi only.” No product code in this decision.
