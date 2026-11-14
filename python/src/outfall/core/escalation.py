"""The escalation policy — pure, and driven by what the eval measured.

`docs/history/MEASURING-DECISIONS.md` put numbers on the three candidate signals:

* the router's own complexity estimate was **flat** (0.00 on every task, including
  the hard ones), so it cannot be the trigger;
* the worker's **declared** move discriminated (escalation followed it, never the
  score);
* **recovery** turns — a relay turn that arrives after a failed tool — happened
  and were retried blind, which is the case Mode 1 exists for.

So this module decides with those, and keeps the score as a recorded prior. It is
deliberately small and pure: the policy is the product's judgement about when to
spend money and cross a boundary, so it should be reviewable in one screen and
testable without a model.

Where it runs: `Outfall._relay_guide` consults `decide()` for a recovery turn —
the one place the router used to repeat this rule inline. A prose `DELEGATE` is
still the worker's own protocol line rather than a policy guess; `Signals.declared`
names that move so the shadow decision log and the policy speak about it the same
way. Do not add a second copy of this ordering to the router: change it here and
let the tests in `relay_help_test.py` move with it.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Mode = Literal["answer", "help", "delegate"]

#: The score above which a turn is *recorded* as complex. It does not switch the
#: mode: the eval showed it does not predict escalation, and a router that
#: overrides a worker's own answer on a heuristic is worse than one that does not.
COMPLEX_PRIOR = 0.75


@dataclass(frozen=True)
class Signals:
    """Everything the policy is allowed to look at."""

    #: A relay turn: the harness owns the loop, so the work stays local.
    relay: bool = False
    #: A tool has already failed in this conversation.
    recovered: bool = False
    #: What the worker said it chose — "delegate", "answer", or None.
    declared: str | None = None
    #: The router's complexity estimate (a prior, not a trigger).
    score: float = 0.0
    #: Whether a teacher chain exists to answer a help request.
    teacher: bool = False


@dataclass(frozen=True)
class Decision:
    mode: Mode
    #: Why this mode won. Recorded verbatim in the decision log, so a policy change
    #: is visible in the data rather than inferred from behaviour.
    rule: str


def decide(signals: Signals) -> Decision:
    """Pick the mode for one turn.

    Order matters and encodes the product's priorities: a recovery turn is the
    cheapest win (borrow instruction, keep the work), a declared delegation is the
    worker exercising its own judgement, everything else is answered locally.
    """
    if signals.relay and signals.recovered:
        if signals.teacher:
            return Decision("help", "recovery-help")
        return Decision("answer", "recovery-no-teacher")

    if not signals.relay and signals.declared == "delegate":
        return Decision("delegate", "worker-declared")

    if signals.relay:
        return Decision("answer", "relay")

    if signals.score >= COMPLEX_PRIOR:
        return Decision("answer", "answered-despite-complexity")

    return Decision("answer", "worker-answered")


__all__ = ["COMPLEX_PRIOR", "Decision", "Mode", "Signals", "decide"]
