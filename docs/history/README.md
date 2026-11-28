# history

Superseded documentation, kept for provenance only. Nothing here is maintained,
and nothing here should be used as a description of the current tree. Git history
has the full text even for the pages that were removed outright.

| doc | what it was |
|---|---|
| [`HANDOFF.md`](HANDOFF.md) | the build log: decisions and failed attempts through 2026-10-29. Current state: [`../STATUS.md`](../STATUS.md) |
| [`CHANGELOG.md`](CHANGELOG.md) | release notes in Keep a Changelog form; git tags are the record |
| [`PRODUCT.md`](PRODUCT.md) | the original product description, from the first Python release |
| [`PYTHON-MIGRATION.md`](PYTHON-MIGRATION.md) | the TS→Python migration map and milestone status |
| [`ROADMAP.md`](ROADMAP.md) | the phase plan from 2026-10-22; current work is in [`../STATUS.md`](../STATUS.md) |
| [`NEXT-SESSION.md`](NEXT-SESSION.md) | the 2026-10-29 pickup brief; its actions were merged into [`../STATUS.md`](../STATUS.md) |
| [`REVIEW-SUGGESTIONS.md`](REVIEW-SUGGESTIONS.md) | the 2026-10-21 architecture review and its resolutions |
| [`MEASURING-DECISIONS.md`](MEASURING-DECISIONS.md) | the first decision-log measurement, 2026-11-01 |
| [`COLAB-MEASURE.md`](COLAB-MEASURE.md) | the Phase 2 two-arm grammar measurement runbook |
| [`WORKER-T4.md`](WORKER-T4.md) | the 2026-10-10 T4 fine-tune run and its scores |
| [`DEMO-2026-10-28.md`](DEMO-2026-10-28.md) | the permission-boundary runs; the numbers are summarised in [`../DEMO.md`](../DEMO.md) |
| [`DEMO-2026-11-10.md`](DEMO-2026-11-10.md) | the Colab T4 demo run; summarised in [`../DEMO.md`](../DEMO.md) |
| [`DEMO-LOCAL.md`](DEMO-LOCAL.md) | the earlier local demo runbook; superseded by [`../DEMO.md`](../DEMO.md) |
| [`QUICK-TRAIN.md`](QUICK-TRAIN.md) | the short training-setup page; merged into [`../TRAINING-SETUP.md`](../TRAINING-SETUP.md) |
| [`SETUP-TRAINING.md`](SETUP-TRAINING.md) | the longer training-setup page; its Colab option (`pip install outfall[train]`) could not run `train` because the dataset builder is not in the wheel. Current setup: [`../TRAINING-SETUP.md`](../TRAINING-SETUP.md) |

`ARCHITECTURE-DIAGRAM.md` was removed: it described `graphify-out/` artifacts that
are gitignored and not shipped, and its Mermaid diagram duplicated
[`../ARCHITECTURE-LENS.md`](../ARCHITECTURE-LENS.md).
