# Architecture diagrams — the code, end to end

Three artefacts, in order of fidelity:

| Artefact | What it is | Open it |
|---|---|---|
| `graphify-out/graph.html` | every node and edge the extractor found (3,750 nodes), interactive | `xdg-open graphify-out/graph.html` |
| `graphify-out/ARCHITECTURE-TREE.html` | the same graph as a collapsible D3 tree, symbol inspector, per-symbol outbound edges | `xdg-open graphify-out/ARCHITECTURE-TREE.html` |
| This document | the *designed* architecture — the boxes and arrows a person reads, plus a prompt to render it | — |

Regenerate the first two after code changes:

```bash
graphify update .                                   # AST, no API cost
graphify cluster-only . --no-label                  # rebuild graph.html
graphify tree --output graphify-out/ARCHITECTURE-TREE.html --label outfall
graphify god-nodes --top 12                         # the hubs, for the diagram's centre
```

Current hubs (these are the things a diagram should make visually central):

```
Outfall (router) · RunnerManager · ConfigManager · CodespaceRunner ·
acquire() · parse_worker_reply() · ProviderCallResult · ProviderCallOptions
```

---

## 1. System diagram (Mermaid — renders on GitHub)

```mermaid
flowchart TB
  subgraph clients["Clients — the harness owns the loop"]
    PI["pi CLI"]
    SDK["OpenAI / Anthropic SDK"]
    UI["Dashboard SPA<br/>gateway/site"]
  end

  subgraph gateway["Gateway — FastAPI (gateway/)"]
    OA["openai.py<br/>/v1/chat/completions"]
    AN["anthropic.py<br/>/v1/messages"]
    CAP["/v1/capabilities"]
    API["api.py · runners_api.py · providers_api.py<br/>/api/*"]
    RES["resolve.py<br/>model → target"]
  end

  subgraph core["Router (core/)"]
    CM["chat_messages()<br/>wrapper: writes the decision record"]
    AG{"tool turn?<br/>tools or tool history"}
    RELAY["_relay_local()<br/>no worker prompt, verbatim relay"]
    WORK["_run_worker()<br/>worker prompt"]
    ASK["_ask_help()<br/>Mode 1 envelope"]
    DEL["_delegate()<br/>brief → gate → chain"]
    CHAIN["_build_chain()<br/>pattern → provider"]
    ESC["escalation.py<br/>decide(mode, rule)"]
  end

  subgraph worker["Worker host (providers/local)"]
    OLL["Ollama · provider: openai<br/>native tool calls — default"]
    LLC["llama.cpp · provider: completions<br/>Outfall renders the protocol"]
    CS["Codespace runner<br/>remote box"]
  end

  subgraph privacy["Privacy (privacy/)"]
    SAN["sanitizer.py<br/>generalise → detect → redact → rescan → block"]
    GEN["generalise.py<br/>paths · hosts · repos · internal IPs"]
    DET["detector.py<br/>12 credential/PII patterns"]
    VAULT["vault.py<br/>reversible placeholders"]
    LEDGER["crossing.py<br/>prepared BEFORE the call"]
  end

  subgraph remote["Frontier providers (providers/)"]
    REG["registry.py<br/>accounts · round-robin · failover"]
    HEALTH["health.py<br/>error class → backoff"]
    QUOTA["core/quota.py<br/>5h · daily · monthly"]
    COST["core/cost.py"]
  end

  subgraph store["On disk — all beside the config"]
    CFG[("config.json")]
    CX[("crossings.jsonl")]
    AUD[("audit.jsonl")]
    DEC[("decisions.jsonl")]
    REQ[("requests.jsonl")]
    KNO[("knowledge/")]
  end

  PI --> OA
  SDK --> OA
  SDK --> AN
  UI --> API
  OA --> RES
  AN --> RES
  RES --> CM
  CM --> AG
  AG -- yes --> RELAY
  AG -- no --> WORK
  RELAY -- "failed tool + teacher.autoAsk" --> ASK
  WORK -- "DELEGATE <brief>" --> DEL
  ASK --> SAN
  DEL --> SAN
  SAN --> GEN --> DET --> VAULT
  SAN --> LEDGER
  LEDGER --> CHAIN --> REG
  REG --> HEALTH
  REG --> QUOTA
  REG --> COST
  RELAY --> OLL
  RELAY --> LLC
  RELAY --> CS
  WORK --> OLL
  WORK --> LLC
  ESC -. "records the rule" .-> CM
  CM --> DEC
  LEDGER --> CX
  SAN --> AUD
  CM --> REQ
  ASK --> KNO
  CM --> CFG
```

## 2. The two escalation paths (sequence)

```mermaid
sequenceDiagram
  autonumber
  participant H as Harness (pi)
  participant G as Gateway
  participant W as Worker (Ollama)
  participant P as Privacy gate
  participant L as Crossing ledger
  participant F as Frontier model

  Note over H,F: Mode 1 — the worker borrows instruction
  H->>G: tools + a failed tool result
  G->>W: relay (verbatim, tools included)
  G->>P: ASK envelope {goal, tools, attempt, errorClass}
  P-->>G: written to audit
  G->>L: prepared (kind: ask)
  G->>F: envelope only
  F-->>G: instruction
  G->>L: result
  G->>W: instruction appended, regenerate
  W-->>H: tool call or answer — the work stayed local

  Note over H,F: Mode 2 — the worker hands over the work
  H->>G: prose turn (no tools)
  G->>W: worker prompt
  W-->>G: DELEGATE <brief>
  G->>P: generalise → redact → rescan
  P-->>G: sanitized brief (or block)
  G->>L: prepared (kind: delegation, exact payload)
  G->>F: brief only
  F-->>G: answer
  G->>L: result (tokens, cost, kept fraction)
  G-->>H: answer, rehydrated
```

---

## 3. The prompt — paste this into an image or diagram model

> Draw a **technical architecture diagram** of a local-first AI router called
> **Outfall**. Style: clean engineering blueprint, light paper background
> (#f7f6f2), thin dark-grey hairlines, one orange accent (#ff5c1f) reserved for
> the boundary-crossing path, flat (no 3D, no gradients, no drop shadows), 16:9,
> high resolution, legible labels at 100%. Use a monospaced font for code-ish
> labels and a clean grotesque for prose. No decorative icons, no logos, no
> people, no cloud clip-art.
>
> **Layout — four horizontal bands, top to bottom.**
>
> 1. **Clients** (top): three boxes side by side — `pi CLI`, `OpenAI/Anthropic
>    SDK`, `Dashboard SPA (gateway/site)`. One caption above the band:
>    *"the harness owns the agent loop; the router never executes a tool"*.
>
> 2. **Gateway** (second band): one wide container labelled
>    `FastAPI gateway (gateway/)` containing five small boxes: `openai.py →
>    /v1/chat/completions`, `anthropic.py → /v1/messages`, `resolve.py (model →
>    target)`, `api.py (dashboard control plane)`, `/v1/capabilities`.
>
> 3. **Router core** (third band, the centre of the picture, drawn largest): one
>    container labelled `core/` containing, left to right: `chat_messages()
>    wrapper` → a decision diamond `tool turn?`; the **no** branch goes to
>    `_run_worker()` (worker prompt) which has one outgoing arrow labelled
>    `DELEGATE <brief>`; the **yes** branch goes to `_relay_local()` (verbatim
>    relay) which has one dashed outgoing arrow labelled `failed tool +
>    teacher.autoAsk`. Both `_ask_help()` and `_delegate()` funnel into the
>    privacy band. Add a small box `escalation.py — decide(mode, rule)` with a
>    dotted arrow to the wrapper labelled *"records the rule"*. Add a small box
>    `decision record → decisions.jsonl` inside this band.
>
> 4. **Two bands below, side by side.** Left: **Privacy gate** — a single
>    container with four boxes in a row and arrows between them:
>    `generalise.py (paths, hosts, repos, internal IPs)` → `detector.py (12
>    credential/PII patterns)` → `vault.py (reversible placeholders)` →
>    `sanitizer.py (block if critical survives)`. Under it, one box
>    `crossing.py — prepared record BEFORE the call` with the caption *"an
>    unwritable record blocks the crossing"*. Right: **Frontier providers** —
>    `registry.py (accounts, round-robin, failover)`, `health.py (error class →
>    backoff)`, `quota.py (5h/daily/monthly)`, `cost.py`.
>
> **Bottom band — Worker host**, three boxes: `Ollama (provider: openai) —
> native tool calls, default`, `llama.cpp (provider: completions) — Outfall
> renders the protocol`, `Codespace runner (remote box)`. Draw the worker band
> *inside* a dashed boundary labelled **"your machine — nothing leaves without a
> record"**, and make the frontier band sit *outside* that boundary. The one
> arrow that crosses the boundary must be the orange accent, labelled
> **"worker-authored brief, after the gate"**.
>
> **Storage strip (bottom edge, small):** `config.json · crossings.jsonl ·
> audit.jsonl · decisions.jsonl · requests.jsonl · knowledge/`, each with a thin
> arrow from the component that writes it.
>
> **Rules:** label every arrow with the data that moves, not the call. Never
> invent a component that is not listed. Keep arrow directions from top
> (clients) to bottom (worker/providers). Maximum 3 levels of nesting. Text must
> not overlap lines. If a label does not fit, shorten the label, not the
> component.

### If you would rather have it drawn by a human or a diagram tool

Give them the two Mermaid blocks above plus the band list. They are the
authoritative content; the prompt is only styling.

---

## 4. What a reader should be able to answer from the diagram

- Where does a request enter, and which function decides its shape?
- Which two paths can leave the machine, and what crosses in each?
- What is written *before* a crossing, and what happens if it cannot be?
- Where do tool calls go, and why can they not cross?
- Which file on disk answers "what left this machine?"
