# ── 6. Fine-tune ─────────────────────────────────────────────────────────────
import time

# Same call `outfall train fit` makes. No separate implementation to drift.
t0 = time.time()
fit = worker_train.train(plan, DATA, WORK)
print(f"trained in {time.time() - t0:.0f}s — train loss {fit['trainLoss']:.4f}")

# ── 7. Score base vs trained on the held-out split ───────────────────────────
scores = worker_train.evaluate(plan, DATA, WORK)
# Written to disk *now*, not in the export cell: a run that dies at the converter has
# already produced the only numbers that say whether the fine-tune worked, and a failed
# Kaggle version still serves /kaggle/working. The export cell copies this file.
import json

(WORK / "eval.json").write_text(json.dumps(scores, indent=2))
b, t = scores["base"], scores["trained"]
print(f"\n{'metric':<24}{'base':>10}{'trained':>10}{'delta':>10}")
for key, label in (("withheld%", "never leaks machine"), ("coverage%", "keeps substance")):
    print(f"{label:<24}{b[key]:>10}{t[key]:>10}{t[key] - b[key]:>+10.1f}")