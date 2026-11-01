"""Knowledge store — the worker's private skill directory (ASK/AID).

Notes map a normalized task signature (intent + tool set) to an instruction
obtained from a teacher model. A recall hit serves the note locally — the
second identical task costs $0 and never leaves the machine. Stale notes
(`staleness_days` passed since last use) are re-asked instead of served.
LRU rotation caps the directory at `max_notes`.
"""

from __future__ import annotations

import json
import os
import re
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from outfall.core.secure_io import write_private

_WORD_RE = re.compile(r"[a-z0-9]+")


def _norm_tokens(text: str) -> set[str]:
    return set(_WORD_RE.findall(text.lower()))


#: Words that carry no intent. They stay in the signature (changing it would
#: orphan every note already on disk) but are dropped from *similarity*, where a
#: shared "the" was enough to serve one task's lesson for another.
_STOPWORDS = frozenset(
    {
        "a", "an", "and", "at", "by", "for", "from", "in", "is", "it", "my", "of",
        "on", "or", "the", "this", "that", "to", "with",
    }
)

#: How much two goals must share before a note is served for one of them. The
#: exact signature is checked first, so this only governs paraphrase matching.
MIN_RECALL_SCORE = 0.5


def _content_tokens(text: str) -> set[str]:
    return _norm_tokens(text) - _STOPWORDS


def signature_for(goal: str, tools: list[str]) -> str:
    """Normalized intent + tool-set hash → stable note key."""
    intent = "_".join(sorted(_norm_tokens(goal)))
    tools_key = "_".join(sorted(tools))
    return f"{intent or 'any'}__{tools_key or 'notools'}"


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a and not b:
        return 1.0
    return len(a & b) / len(a | b)


@dataclass
class KnowledgeNote:
    signature: str
    goal: str
    tools: list[str] = field(default_factory=list)
    instruction: str = ""
    source: dict = field(default_factory=dict)
    ts: str = ""
    uses: int = 0
    last_used: str = ""


class KnowledgeStore:
    def __init__(
        self,
        directory: str,
        top_k: int = 3,
        max_notes: int = 500,
        staleness_days: int = 30,
    ) -> None:
        self._dir = os.path.expanduser(directory)
        self._top_k = top_k
        self._max_notes = max_notes
        self._staleness_days = staleness_days

    def _note_path(self, signature: str) -> str:
        return os.path.join(self._dir, f"{signature}.json")

    def _read(self, signature: str) -> dict | None:
        try:
            raw = json.loads(Path(self._note_path(signature)).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        return raw if isinstance(raw, dict) else None

    def _list_notes(self) -> list[dict]:
        try:
            files = os.listdir(self._dir)
        except OSError:
            return []
        out: list[dict] = []
        for f in files:
            if not f.endswith(".json"):
                continue
            note = self._read(f[:-5])
            if note:
                out.append(note)
        return out

    @staticmethod
    def _is_stale(note: dict, staleness_days: int) -> bool:
        last = note.get("last_used") or note.get("lastUsed") or note.get("ts") or ""
        try:
            dt = datetime.fromisoformat(str(last).replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=UTC)
            age_days = (datetime.now(UTC) - dt).total_seconds() / 86400
        except (ValueError, TypeError):
            return False
        return note.get("uses", 0) > 0 and age_days > staleness_days

    def _ensure_dir(self) -> None:
        Path(self._dir).mkdir(parents=True, exist_ok=True, mode=0o700)
        # The note *filenames* are derived from the goal text, so a listing is
        # already machine context. The store is private or it is not private.
        with suppress(OSError):
            os.chmod(self._dir, 0o700)

    def _touch(self, signature: str) -> None:
        note = self._read(signature)
        if not note:
            return
        now = datetime.now(UTC).isoformat().replace("+00:00", "Z")
        note["uses"] = note.get("uses", 0) + 1
        note["last_used"] = now
        with suppress(OSError):
            write_private(self._note_path(signature), json.dumps(note, indent=2) + "\n")

    def recall(self, goal: str, tools: list[str], touch: bool = True) -> list[dict]:
        """Top-K notes matching the goal, best score first. Falls back to a
        plain signature hit (takes precedence regardless of score).
        `touch=False` reads without bumping the usage counters (prompt
        injection); served recalls (touch=True) bump last_used/uses."""
        exact = self._read(signature_for(goal, tools))
        if exact and not self._is_stale(exact, self._staleness_days):
            if touch:
                self._touch(exact["signature"])
            return [exact]

        want = _content_tokens(goal)
        if not want:
            # Nothing but stopwords: no paraphrase to match on.
            return []
        want_tools = set(tools)
        scored: list[tuple[float, dict]] = []
        for note in self._list_notes():
            if self._is_stale(note, self._staleness_days):
                continue
            note_tools = set(note.get("tools") or [])
            score = _jaccard(want, _content_tokens(note.get("goal", "")))
            if want_tools and note_tools:
                score = score * 0.7 + _jaccard(want_tools, note_tools) * 0.3
            elif want_tools or note_tools:
                score *= 0.5
            if score >= MIN_RECALL_SCORE:
                scored.append((score, note))
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [note for _, note in scored[: self._top_k]]

    def write(
        self,
        goal: str,
        tools: list[str],
        instruction: str,
        source: dict | None = None,
    ) -> str:
        now = datetime.now(UTC).isoformat().replace("+00:00", "Z")
        sig = signature_for(goal, tools)
        prev = self._read(sig)
        note: dict[str, Any] = {
            "signature": sig,
            "goal": goal,
            "tools": list(tools),
            "instruction": instruction,
            "source": source or {},
            "ts": (prev or {}).get("ts") or now,
            "uses": (prev or {}).get("uses", 0) + 1,
            "last_used": now,
        }
        try:
            self._ensure_dir()
            write_private(self._note_path(sig), json.dumps(note, indent=2) + "\n")
        except OSError:
            return ""
        self._rotate()
        return str(note["signature"])

    def _rotate(self) -> None:
        notes = self._list_notes()
        if len(notes) <= self._max_notes:
            return
        notes.sort(key=lambda n: n.get("last_used") or n.get("ts") or "")
        for old in notes[: len(notes) - self._max_notes]:
            with suppress(OSError):
                Path(self._note_path(old["signature"])).unlink(missing_ok=True)


__all__ = ["KnowledgeNote", "KnowledgeStore", "signature_for"]
