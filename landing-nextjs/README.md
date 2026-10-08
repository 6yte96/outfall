# Landing page (Next.js)

The marketing site for Alone Router. Static export — no Node runtime needed to serve it.

```bash
npm install
npm run dev      # http://localhost:3000
npm run build    # -> out/  (static HTML, deployable to any CDN)
```

## The one rule

**The simulator must show real output.** Every "after" string in `lib/simulator.ts` is captured
from a real run of the privacy gate, not written by hand. The page's credibility rests entirely on
that being true.

Changing a pattern in `python/src/alone_router/privacy/` can break that silently. So a script
re-derives every string from the actual code and exits non-zero on drift:

```bash
cd python && uv run python ../landing-nextjs/tools/verify_simulator.py
```

Run it after touching either side. It is not wired into the build — a drifted claim is a content
bug, and a failed deploy is the wrong response to a typo in a string literal.

## What the demo deliberately shows

- Real placeholders (`[file]`, `[REDACTED:phone]`), not a prettified paraphrase. The gate replaces
  machine context; it does not summarise code.
- A PII case where a **name and date of birth survive**, marked with red "kept" chips. The gate
  removes recognised patterns, not identity in prose. Showing only the wins would misrepresent it.

## Deliberately absent

No cost-savings calculator. The product does not estimate savings, and a percentage on a marketing
page would be fiction — the number depends entirely on the workload.

No "zero-knowledge" or "impenetrable" claims. This is deterministic pattern substitution, not
cryptographic privacy.

## Boundary with the Python project

This is a self-contained Node project. It shares no code with `python/`, is not part of the Python
distribution, and `python/pyproject.toml` must never gain a dependency on it. See the root
`AGENTS.md` for the reasoning.