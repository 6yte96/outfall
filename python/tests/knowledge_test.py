"""Knowledge notes hold local answers; they must be as private as the config.

The cache is the one place where a rehydrated remote answer — real paths, real
project names — is written to disk. It lives on the same machine as the privacy
gate, so the guarantee is filesystem permissions, not redaction: only the owner
may read it. Filenames themselves are derived from the goal, so the directory is
owner-only too.
"""

from __future__ import annotations

import os
import stat
from pathlib import Path

from outfall.core.knowledge import KnowledgeStore, signature_for


def _mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_notes_and_their_directory_are_owner_only(tmp_path: Path) -> None:
    directory = tmp_path / "knowledge"
    store = KnowledgeStore(str(directory))
    sig = store.write(
        "deploy /home/alice/secret-repo from acme-internal",
        ["bash"],
        "run the deployment script",
    )
    assert sig

    assert _mode(directory) == 0o700
    note = directory / f"{sig}.json"
    assert _mode(note) == 0o600


def test_touching_a_note_keeps_it_owner_only(tmp_path: Path) -> None:
    directory = tmp_path / "knowledge"
    store = KnowledgeStore(str(directory))
    sig = store.write("rotate the backups", ["cron"], "keep 7 daily")
    note = directory / f"{sig}.json"
    os.chmod(note, 0o644)  # simulate a note written by an older version

    assert store.recall("rotate the backups", ["cron"])
    assert _mode(note) == 0o600


def test_exact_signature_beats_a_fuzzy_match(tmp_path: Path) -> None:
    """A cached answer must be served for the task it was learned for.

    Fuzzy recall is useful for "same problem, different words", but it must
    never outrank the exact intent+tool signature — otherwise a note learned
    for one deployment can be served for another.
    """
    store = KnowledgeStore(str(tmp_path / "knowledge"))
    exact_sig = signature_for("deploy the staging service", ["bash"])
    store.write("deploy the staging service", ["bash"], "staging instructions")
    store.write("deploy the production service now", ["bash"], "production instructions")

    got = store.recall("deploy the staging service", ["bash"])
    assert got[0]["signature"] == exact_sig
    assert got[0]["instruction"] == "staging instructions"


def test_a_note_for_one_task_is_not_served_for_another(tmp_path: Path) -> None:
    """The measured bug: a lesson about running tests was served for "install the
    project dependencies" because both sentences share the word "the"."""
    store = KnowledgeStore(str(tmp_path / "knowledge"))
    store.write("run the test suite", ["bash"], "pytest -q")
    assert store.recall("install the project dependencies", ["bash"]) == []


def test_a_paraphrase_of_the_same_task_still_matches(tmp_path: Path) -> None:
    store = KnowledgeStore(str(tmp_path / "knowledge"))
    store.write("deploy the staging service", ["bash"], "kubectl apply -k staging")
    got = store.recall("deploy staging service", ["bash"])
    assert got and got[0]["instruction"] == "kubectl apply -k staging"
