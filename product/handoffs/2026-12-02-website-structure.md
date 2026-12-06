# Outfall website — structure and content map

> **Current scope (2026-12-02): not this file.** Outfall is not released yet, so the
> build order below is deferred. What ships now is **one page, no pricing**, in
> `product/handoffs/2026-12-02-prelaunch-one-pager.md`. This seven-page structure
> becomes the plan the day the beta opens; the Pricing page is deferred until
> there is something to price.

**2026-12-02. Owner: Product Designer. Audience: the site team, then the lead.**
This is the **site structure**, not the landing page. It answers two questions a
visitor has in the first five seconds — *what do you do?* and *what does it cost?* —
in language a non-technical buyer can repeat to their boss.

Copy rules and the claim list live in `product/releases/0.3.0.md`; this file adds
the pages, the navigation, the plain-language rules, and the build order.

---

## 1. The site's job

| | |
|---|---|
| **One sentence the site must land** | *Outfall decides what your AI assistant may take out of your computer, and keeps a receipt for everything that does.* |
| **What we do** | We sit between the AI tools you already use and the AI companies. A small model on your machine answers first; only a short task it writes — cleaned of names, paths and secrets — is ever sent on. Every send is recorded before it happens. |
| **What we sell** | **Today: nothing.** It is free and open source (MIT). Later: **team control** — approval before anything leaves, per-team rules, and the record — never the safety features. |
| **Primary action** | See it in 5 minutes (the offline demo). Second: install. |
| **Not the job** | Explaining the architecture. A visitor who needs the mechanism gets one page (§3.2) and a link to the docs. |

**Two readers, two paths.** The site must serve both without the first one having
to read developer material:

| Reader | Arrives asking | Path |
|---|---|---|
| **The builder** — runs an AI coding tool on work they cannot send away | "will this work with my setup, and can I try it now?" | Home → Get started → Docs |
| **The approver** — signs off on AI traffic in a company | "what leaves, who decides, and can I prove it?" | Home → Trust → FAQ → Pricing |

The approver does **not** install anything. Their conversion is *believing the
record*. That is why Trust is a whole page, not a section.

---

## 2. Sitemap

Seven content pages and three utility pages. Nothing else until there is a reason.

| # | URL | Page | Job | Primary CTA |
|---|---|---|---|---|
| 1 | `/` | Home | land the sentence, prove it exists, route to the right path | See it in 5 minutes |
| 2 | `/how-it-works` | How it works | the whole product in plain language, four steps, one picture | Get started |
| 3 | `/trust` | Trust & receipts | the approver's page: what leaves, what doesn't, what we measure, where we stop | Read the source |
| 4 | `/get-started` | Get started | demo, install, connect your tool, what you need, if it fails | Install |
| 5 | `/pricing` | Pricing | the honest answer: free today; what we will sell later | Get started |
| 6 | `/faq` | FAQ | the eight questions the other pages raise | Get started |
| 7 | `/about` | About | why we are building this; what we are not; who is behind it | Get started |
| u1 | `/privacy` | Privacy | what the **site** collects (not the product) | — |
| u2 | `/terms` | Terms | licence and use | — |
| u3 | `/license` | License | MIT, in plain words | — |

**Deliberately not in the sitemap:** an enterprise page, a "book a demo" page, a
blog, a careers page, an integrations directory, a changelog. Each one is either
a promise we cannot keep this quarter or a page with nothing true to say yet.
A changelog becomes worth building the first time the product changes after
release — not before.

---

## 3. Page by page

Each section has **one sentence it must land**. If a section does not land its
sentence, cut it; do not shorten it.

### 3.1 Home (`/`)

| # | Section | The sentence it lands |
|---|---|---|
| 1 | Hero | *Your AI assistant can do your work without handing your work away.* |
| 2 | The problem | *Today, using AI means sending your files, customers and code to someone else's computer — with no way to prove what left.* |
| 3 | Three beats | *It answers on your machine; it asks for expert help only when the work needs it; and what it sends is a short task it wrote, not your conversation.* |
| 4 | What leaves, exactly | *Your conversation: never. The task it writes: yes, cleaned first. A document the task needs: only if you allow it.* |
| 5 | The receipt | *Every send has a receipt, written before it happens — not reconstructed afterwards.* |
| 6 | Works with what you use | *If your AI tool can talk to OpenAI or Anthropic, it can talk to Outfall. No rewrite.* |
| 7 | Beta, honestly | *The privacy boundary is measured. The small model's tool choice is not good enough yet, and we publish the number.* |
| 8 | Who it is for | *Built for people whose work cannot leave, and for the person who has to approve it.* |
| 9 | Price | *Free and open source today. You pay your AI provider directly; we add no markup.* |
| 10 | Closing CTA | *See it in five minutes, on your machine, with no account.* |

Hero copy, non-technical, approved options:

1. **Your AI does the work. You decide what leaves.**
   *A small model runs on your computer and answers first. When the work needs
   more, it writes a short task — never your conversation — and you get a receipt
   before anything is sent.*
2. **Keep the work. Borrow the power.**
   *Outfall sits between your AI tools and the AI companies, so the only thing
   that leaves is a task your own model wrote.*
3. **Own your intelligence.**
   *The model that answers first runs with you. The biggest models are borrowed,
   one clean task at a time, with a record of every send.*

Use **one** line above and **one** sub-line. No fourth sentence.

### 3.2 How it works (`/how-it-works`)

Four steps, a single simple picture, no architecture vocabulary. This is the page
a non-technical decision-maker reads, then forwards.

| # | Step | Plain line | Proof line |
|---|---|---|---|
| 1 | Ask | *You ask your AI tool for something, as usual.* | — |
| 2 | Answer locally | *A small model on your computer tries first. Most requests end here — nothing left, nothing cost.* | The worker is the default, not the fallback. |
| 3 | Write the task | *For harder work, your model writes a short brief: what to produce, what is going wrong, what a good answer looks like. Not your files. Not your chat.* | The router refuses an empty, whole-conversation, or over-long handover. |
| 4 | Clean and record | *Fixed rules remove names, paths, addresses and passwords. The exact text is recorded before it is sent. Then one expert model does the work.* | The record is written first; an unwritable record blocks the send. |

Then two short blocks:

- **Your tools stay yours.** *Your AI tool still runs the steps and touches the
  files. Outfall never runs a tool or acts on your computer.*
- **If it never needs help, it never phones out.** *With no AI provider
  configured, it works fully locally and says so.*

CTA: Get started.

### 3.3 Trust & receipts (`/trust`)

The approver's page. Written for someone who will be asked "is this safe?" and
must answer with evidence, not adjectives.

| # | Section | The sentence it lands |
|---|---|---|
| 1 | What leaves | the three tiers, as three plain rows: conversation (never) · task (yes, cleaned) · document (only if allowed, size-capped) |
| 2 | The rules are fixed | *The cleaning is a fixed set of rules, not another AI. No model decides what may leave.* |
| 3 | The receipt | *Before each send: the cleaned text, the model receiving it, and why. After: what came back. The record is append-only.* |
| 4 | Private means private | *Mark a request private and it is handled locally or not at all — no cleaning, no teacher, no provider, even if the model fails.* |
| 5 | What we measure | 1,014 tests · 0 known leaks in our 23-case test set · 432 of 4,574 characters left in one measured run |
| 6 | Where it stops | *It removes recognised sensitive detail, not every fact a person would call sensitive. A brief does leave. The small model is not good at tools yet.* |
| 7 | How to check us | *Read the rules, run the demo, read the tests. Every claim on this site has a command behind it.* |

This page carries the beta number (37.5 % against our 80 % bar) in a bordered
block, verbatim from `releases/0.3.0.md` §8. It is the most credible thing on the
site.

### 3.4 Get started (`/get-started`)

Ordered by effort, not by feature.

1. **See it (5 minutes, no account, no install)** — the offline demo command and
   the one line to paste. This is the primary action.
2. **Install (one command)** — `pip install outfall` then `outfall`, or the source
   checkout if the package is not published yet. **Toggle 1** in the release brief
   decides which.
3. **Connect your AI tool** — `outfall connect pi` (or the base URL and key for
   anything else).
4. **What you need** — a computer with 8–16 GB of memory; your own AI provider
   account if you want expert help; no account with us.
5. **If it does not work** — the four plain symptoms and fixes: model not
   reachable, no provider key (local-only is fine), rate-limited provider, a task
   too large for the model's window.

### 3.5 Pricing (`/pricing`)

One plan, stated plainly. A page that refuses to invent tiers is a trust signal.

| | |
|---|---|
| **Free** | Everything the product does today. MIT licence. Your own AI provider account, billed by them. No seat fee, no usage markup, no account. |
| **Later: Team control** | Approval before anything leaves · per-team rules · a reviewable record for compliance. **Not built, not dated, not priced.** |
| **Never** | Charging for the privacy boundary. The rules and the receipt are why the product exists; they will not be the paid tier. |

The page must say **"we are pre-revenue and this is a beta"** in one line. That is
not weakness; it is the reason a visitor can trust the rest.

### 3.6 FAQ (`/faq`)

Eight questions, each answered in under 60 words, no jargon:

1. Does my data ever leave my computer? — *A short task does. Your conversation,
   files and repository do not. Here is exactly what can leave.*
2. Do I need a powerful computer? — *8 GB works for the smallest model; 16 GB for
   a 4B model. It also works with a local model you already run.*
3. Do I need an AI provider account? — *No. Without one it answers locally and
   says so.*
4. Will it work with my AI tool? — *If the tool speaks OpenAI or Anthropic, yes —
   three formats are tested. Not every tool is.*
5. Is it really free? — *Yes, MIT. You pay your AI provider directly.*
6. Can I use it with my team? — *Not yet. One person, one install. Team control is
   the next thing we would build.*
7. Is the small model as good as the big ones? — *No, and it is not meant to be.
   It answers what it can and borrows the rest. Its tool choice is below our own
   bar today; we publish the number.*
8. Can it learn my work? — *That is the direction, and it is not built. Today it
   records the decisions that would become lessons; the learning part is next.*

### 3.7 About (`/about`)

Short. Three parts:

1. **Why** — *The intelligence built on your work should be yours. Today using AI
   means renting it, and the memory stays with the landlord.*
2. **What we are not** — not a chatbot, not a model, not an AI tool that replaces
   yours. The layer underneath.
3. **Who** — `«FILL»` founder name, one line of background, one line of contact.
   Do not invent a team.

---

## 4. Navigation and footer

**Top bar (four items + one button):**

`How it works` · `Trust` · `Pricing` · `FAQ` — **[See it in 5 minutes]**

Why this order: the approver goes Home → Trust; the builder goes Home → How it
works → Get started. "Get started" lives in the button, not the nav, so the nav
stays about understanding, and the button stays about acting.

**Footer:** About · Get started · Docs · Privacy · Terms · License · GitHub ·
*a line: "Outfall is a beta. It is free and open source. We publish what we
measure."*

No newsletter capture. No cookie banner if the site sets no cookies — verify
before launch; do not ship a banner as decoration.

---

## 5. Plain-language rules (this is what "not technical" means)

| Do not say | Say |
|---|---|
| router · gateway · proxy | *the layer between your AI tools and the AI companies* |
| local-first (as the lead) | *runs on your computer first* |
| harness | *the AI tool you already use* |
| frontier model | *the most powerful AI models* |
| deterministic gate | *fixed rules, not another AI* |
| crossing · egress | *what leaves* · *each send* |
| ledger | *the receipt* (the record) |
| token · context window | *word* · *how much it can read at once* |
| inference | *thinking* (rarely needed) |
| SSE · streaming · API | *live answers* · *a connection* |
| agent loop · tool call | *the steps your AI tool takes* |
| BYOK | *you use your own AI account* |
| orchestration · policy engine | (omit — there is no sentence that needs it) |

**Keep three technical words, defined once on the site and used consistently:**
**worker** (the small model on your computer), **brief** (the short task it
writes), **frontier** (the biggest AI models, borrowed). They are defined in the
footer glossary or on How it works, and never used before they are defined.

**Never** use a percentage without the sentence next to it. Never say "never
leaves". Never say "learns your work" in the present tense.

---

## 6. What the site sells, in the order it sells it

1. **Relief** — the work stops leaving by default. (Home, first screen.)
2. **Proof** — there is a receipt, written first. (Trust.)
3. **Compatibility** — it fits the tools already in use, with no rewrite.
   (How it works.)
4. **Honesty** — the beta states its limits, including the weak number. (Home §7,
   Trust §5–6.)
5. **Price** — free now, and the reason it is free. (Pricing.)
6. **Direction** — ownership of the intelligence, later. (About, one paragraph.
   Never a product claim.)

If a page is not serving one of those six, it is not in the sitemap.

---

## 7. Build order (aligned to the beta window)

The window closes **Fri 2026-12-19**; today is day 2 of week 1.

| When | Pages | Why now |
|---|---|---|
| **This week (Dec 2–5)** | Home with the floor copy · Get started (demo first) · Trust skeleton | the hero and the install path are the two things the release cannot launch without |
| **Dec 8–12** | Trust with the numbers · FAQ · Pricing | the approver's path must be complete before screenshots exist |
| **Dec 15–18** | About · legal pages · resolve the six toggles · screenshots | screenshots come from the T−7 build, not from staging |
| **Dec 19** | publish | after the tag, not before |

**Floor copy is final now.** The hero, the three beats, the three tiers, the
receipt and the beta block do not change when toggles land — only the numbers
and the install command do (toggles 1–6 in `releases/0.3.0.md` §8a).

---

## 8. What is absent, and why

| Absent | Reason |
|---|---|
| Enterprise page | no multi-user, no approval flow, no SSO. A page would be a promise |
| "Book a demo" | there is no sales motion and no one to take the call |
| Pricing tiers | there is one plan. Inventing tiers signals the opposite |
| Blog / changelog | nothing to say yet; the first post should be the beta report |
| Integrations directory | three formats are tested; a logo wall would imply more |
| Customer logos / testimonials | there are none. This is the one thing a reviewer will check |
| A tool-loop demo | the worker does not clear the bar; a video would be the first thing to age badly |
| Team page with advisors | do not invent a team |

---

## 9. Handover checklist for the site team

- [ ] Hero: one line + one sub-line, from §3.1, no fourth sentence
- [ ] Every number on the site matches `releases/0.3.0.md` §9 exactly
- [ ] The beta block appears verbatim on Home and Trust
- [ ] Trust page: the three tiers, the receipt, the limits — in that order
- [ ] Pricing: one plan, "pre-revenue and beta", no invented tiers
- [ ] FAQ: eight answers, each under 60 words
- [ ] Plain-language table applied to every page; jargon is defined before use
- [ ] Primary CTA is the 5-minute demo; install is secondary *until* toggle 1 is green
- [ ] No page from §8
- [ ] Legal pages exist before launch, even if short
- [ ] No site code, Node tooling, or build step in the Outfall repo

---

*The site's whole argument is one sentence: your AI can be useful without your
work becoming someone else's. Every page either supports that sentence or is
marketing for something we do not have.*
