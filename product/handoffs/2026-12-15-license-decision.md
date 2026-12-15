# License decision for Outfall

**Date:** 2026-12-15. **Owner:** lead. **Status:** 0.3.0 is MIT (published); this
is about the next version.

## What is already true

- `python/pyproject.toml` declares `license = "MIT"`; the wheel and sdist carry
  `LICENSE`; PyPI shows MIT for 0.3.0.
- A published release cannot be relicensed. Anyone who has 0.3.0 keeps it under
  MIT. A change applies to the next release.
- The dependencies are not vendored into the wheel: Pi (MIT), vLLM
  (Apache-2.0), Songe (Apache-2.0), mistral.rs (MIT) are separate programs.
  Their licenses do not force Outfall's.
- The Pi extension is a separate repo, MIT, and can carry a different decision.

## The options

| License | Type | Adoption | Protection | Enterprise buyer | Notes |
|---|---|---|---|---|---|
| **MIT** (now) | permissive | best | none | best | simplest, ecosystem-matched |
| **Apache-2.0** | permissive | best | patent grant | best | adds a patent grant, trademark clause, contribution terms |
| **AGPL-3.0** | strong copyleft | low | forces hosted forks open | often banned | protects a SaaS fork, scares security/compliance teams |
| **BSL 1.1 / FSL** | source-available | medium | commercial-use limit until a change date | mixed | not OSI "open source"; the docs say MIT today |
| **PolyForm / Elastic** | source-available | medium | narrow | mixed | not open source |

## Criteria

1. **The buyer.** Security/platform owners and their legal teams. They are
   comfortable with MIT/Apache-2.0; AGPL and BSL need legal review and often lose.
2. **The moat.** The differentiation is the boundary, the receipt, the assembly
   and the trust: not the source lines. A permissive core spreads the standard;
   the enterprise control plane (policy, approval, multi-user, audit retention)
   can be a separate commercial layer.
3. **The ecosystem.** Pi, Songe, mistral.rs are MIT; vLLM and Qwen are
   Apache-2.0. A permissive license keeps the hybrid composable.
4. **The contributor model.** Apache-2.0's patent grant and contribution terms
   are the standard for multi-contributor projects; MIT is simpler for a solo
   founder.
5. **Reversibility.** You can go permissive → more protective for *future*
   versions (you own the code), but you cannot take back a permissive release.
   So the first decision should be the one you can live with.

## Recommendation

- **Keep the client/router core permissive.** Apache-2.0 if you expect
  contributors, patents or standards participation (the Interoperable Context
  angle); MIT if you want maximum simplicity. My pick is **Apache-2.0** for the
  next version: same adoption profile as MIT, plus an explicit patent grant and
  a clearer company posture.
- **Do not put AGPL or BSL on the core** while the go-to-market is a security
  buyer and the ecosystem is permissive. It buys protection against a fork you
  are unlikely to lose to, and costs the buyers you want.
- **Protect the commercial layer separately**: the enterprise control plane can
  be a commercial edition or a source-available license while the core stays
  open. That is the common shape (open core + paid control plane).
- **The Pi extension** can stay MIT; it is a client, not the product.

## The decision to make

Pick one before the next publish:

- [ ] MIT (keep)
- [ ] Apache-2.0
- [ ] Other: ______

If Apache-2.0: add the `LICENSE` text, set `license = "Apache-2.0"` and
`license-files = ["LICENSE"]`, update the classifier, and note the change in the
release notes. The 0.3.0 yank/delete does not change its MIT terms.
