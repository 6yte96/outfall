"""Shape heuristics for a prose request — pure, no model, no I/O.

Only one question: does this read like a build task that a single local answer
rarely satisfies? It is used to give a worker that answered too briefly **one**
nudge to delegate; the worker still writes the brief, so authorship is intact.

Deliberately crude. A false positive costs one local turn; a false negative
leaves the old behaviour. It never triggers a remote call by itself.
"""

from __future__ import annotations

import re

#: Verbs that ask for something to be produced, not merely discussed.
_BUILD_VERB = re.compile(
    r"\b(build|create|implement|develop|design|make|scaffold)\b", re.IGNORECASE
)
#: Artifacts that are a whole deliverable rather than a one-line snippet.
_ARTIFACT = re.compile(
    r"\b(app|application|website|webapp|site|page|component|dashboard|game|"
    r"backend|frontend|api|service)\b",
    re.IGNORECASE,
)
_MIN_CHARS = 30


def looks_complex(task: str) -> bool:
    text = task.strip()
    return (
        len(text) >= _MIN_CHARS
        and _BUILD_VERB.search(text) is not None
        and _ARTIFACT.search(text) is not None
    )


__all__ = ["looks_complex"]
