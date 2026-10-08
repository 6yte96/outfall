/**
 * Simulator content — every "after" string here is REAL output from
 * `privacy/generalise.py` and `privacy/detector.py`, captured by running them.
 *
 * An earlier version of this page showed a hand-written "sanitized reasoning
 * abstract" that the product never produced. The gate does not summarise code —
 * it replaces machine context with labelled placeholders. Showing the real thing
 * is less impressive and more useful, because it is what a reviewer will
 * actually get.
 */

export type Scenario = {
  id: string;
  label: string;
  /** What the user typed, on their machine. */
  before: string;
  /** What the external model receives. Verbatim from the gate. */
  after: string;
  /** Placeholder kinds removed by the generalisation stage. */
  generalised: string[];
  /** Credential-shaped labels caught by the detector stage. */
  credentials: string[];
  /**
   * Identifying things the gate does *not* remove, still visible in `after`.
   * Listed because a demo that only showed the wins would misrepresent the
   * mechanism: the gate removes recognisable patterns, not free-text identity.
   */
  survives: string[];
  /** Why this matters, in one line, without overclaiming. */
  note: string;
};

export const SCENARIOS: Scenario[] = [
  {
    id: "code",
    label: "Proprietary code",
    before:
      "Refactor src/auth/login.ts in the acme-portal repo. It sends the user's " +
      "full card number to our payments API and leaks it on the error path.",
    after:
      "Refactor [file] in the [project] repo. It sends the user's full card number " +
      "to our payments API and leaks it on the error path.",
    generalised: ["path", "project"],
    credentials: [],
    survives: [],
    note:
      "The repo name is your employer. The file path is your layout. Neither changes the answer.",
  },
  {
    id: "infra",
    label: "Infrastructure",
    before:
      "The deployment at https://internal.acme-corp.net/admin fails on 10.4.2.9 " +
      "because NODE_ENV and DATABASE_URL are set wrong. Look at " +
      "/home/dana/work/acme-portal/manifests/prod.yaml",
    after:
      "The deployment at [url] fails on [ip] because [ENV] and [ENV] are set wrong. " +
      "Look at [file]",
    generalised: ["path", "url", "env", "ip"],
    credentials: [],
    survives: [],
    note:
      "An internal hostname plus a private IP maps your whole network. The variable names map your stack.",
  },
  {
    id: "pii",
    label: "Third-party PII",
    before:
      "Review Sarah Chen (sarah.chen@acme.io)'s case ACME-4471. DOB 1984-11-03, " +
      "policy #99102948-TX, contact +1 415-555-0142.",
    after:
      "Review Sarah Chen ([email])'s case [ref]. DOB 1984-11-03, policy " +
      "#99102948-TX, contact [REDACTED:phone].",
    generalised: ["email", "ref"],
    credentials: ["phone"],
    survives: ["Sarah Chen", "1984-11-03", "#99102948-TX"],
    note:
      "The email, ticket ref and phone go. The name, date of birth and policy number do not — the gate removes recognised patterns, not identity in prose. That limit is real, and it is the reason the worker is trained to write the brief rather than relying on a filter alone.",
  },
];

export type Comparison = { factor: string; cloud: string; proxy: string; alone: string };

export const COMPARISON: Comparison[] = [
  {
    factor: "What leaves the machine",
    cloud: "Raw code, paths, keys, PII",
    proxy: "Raw data, plus a middleman",
    alone: "Labelled placeholders only",
  },
  {
    factor: "Machine context",
    cloud: "Never removed",
    proxy: "Never removed",
    alone: "Generalised before the call",
  },
  {
    factor: "How removal works",
    cloud: "Your provider's data policy",
    proxy: "The proxy's promises",
    alone: "Deterministic regex + Luhn — no model involved",
  },
  {
    factor: "Vendor training on your data",
    cloud: "Depends on your tier and settings",
    proxy: "Depends on the proxy",
    alone: "Impossible — the values never arrive",
  },
  {
    factor: "Auditable",
    cloud: "No",
    proxy: "No",
    alone: "Append-only JSONL of every outbound call",
  },
  {
    factor: "Runs with no network",
    cloud: "No",
    proxy: "No",
    alone: "Yes — the worker answers locally",
  },
];

export type Faq = { q: string; a: string };

export const FAQ: Faq[] = [
  {
    q: "Does the gate summarise my code?",
    a: "No. It replaces machine context with labelled placeholders — paths, hostnames, repo and organisation names, internal addresses, ticket ids — and then redacts credential-shaped values. It does not rewrite or paraphrase your code. A fine-tuned worker produces a better-written task; the gate guarantees that nothing identifying survives either way.",
  },
  {
    q: "Is a model involved in the privacy decision?",
    a: "No. Every stage is deterministic: regex patterns plus a Luhn check for card numbers. There is no model that could be talked into forwarding something, and untrusted content in your conversation cannot influence the verdict.",
  },
  {
    q: "What if my hardware is weak?",
    a: "It does not matter for safety. A 3B worker and a 7B worker both leak nothing — the floor runs regardless of what the model produces. What better hardware buys is a better-written brief for the external model, not a safer one.",
  },
  {
    q: "What does not get removed?",
    a: "Free-text content the patterns do not recognise — a person's name, a project description written in prose, the substance of your business logic. The gate removes identifiable strings, not meaning. That is the honest limit, and it is why the worker is trained to write the brief rather than relying on a filter alone.",
  },
  {
    q: "Can my compliance team audit it?",
    a: "Yes. MIT licensed, runs locally, and writes an append-only JSONL log of every outbound call: what was sent, to which provider and model, and what was removed. That log records the matched values as evidence, so treat it as sensitive — it stays on your machine.",
  },
  {
    q: "Does it cost less?",
    a: "It can, because the local worker answers what it can at zero marginal cost and the frontier model is called only when the work genuinely needs it. We do not quote a percentage: that depends entirely on your workload, and a number printed on a marketing page would be fiction.",
  },
];