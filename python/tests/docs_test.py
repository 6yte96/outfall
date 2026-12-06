"""Documentation that cannot rot silently.

`docs/README.md` states two rules: a current doc describes the tree as it is, and
history is not documentation. Both are checkable, so they are checked here
instead of trusted:

- **links** — every relative link in a tracked page resolves;
- **index** — every page in `docs/` is listed in `docs/README.md`, and every page
  in `docs/history/` is listed in `docs/history/README.md`;
- **paths** — every repository path a *current* doc names in backticks exists.

The path check is the useful one: it turns a renamed module or a deleted script
into a failing test instead of an instruction a reader cannot follow. History
pages are exempt on purpose — they describe a tree that no longer exists.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"
HISTORY = DOCS / "history"

# Written as (base directory, files) so a link is resolved from the page that
# contains it, not from the repository root.
CURRENT_FILES: tuple[Path, ...] = (
    ROOT / "README.md",
    ROOT / "AGENTS.md",
    ROOT / "python" / "README.md",
    *sorted(p for p in DOCS.glob("*.md") if p.name != "README.md"),
)
HISTORY_FILES: tuple[Path, ...] = tuple(
    sorted(p for p in HISTORY.glob("*.md") if p.name != "README.md")
)
ALL_FILES = CURRENT_FILES + HISTORY_FILES + (DOCS / "README.md", HISTORY / "README.md")

_LINK = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
_TOKEN = re.compile(r"`([^`\s]+)`")
_REPO_PATH = re.compile(r"^(?:python|kaggle|docs|\.github)/")
_EXTERNAL = ("http://", "https://", "mailto:", "#")

# Paths a doc names *because they do not exist* — an open gap, stated as one.
# `docs/FAILURES.md` §5 says there is no tools-publishing script and gives the
# recipe for writing it; that sentence must not be deleted to satisfy a test.
_DELIBERATELY_ABSENT = {"kaggle/publish_tools.sh"}


def _relative_target(page: Path, link: str) -> Path | None:
    target = link.split("#", 1)[0].strip()
    if not target or target.startswith(_EXTERNAL):
        return None
    return (page.parent / target).resolve()


def test_every_relative_link_resolves() -> None:
    broken: list[str] = []
    for page in ALL_FILES:
        for link in _LINK.findall(page.read_text(encoding="utf-8")):
            resolved = _relative_target(page, link)
            if resolved is not None and not resolved.exists():
                broken.append(f"{page.relative_to(ROOT)} -> {link}")
    assert not broken, "broken relative links:\n  " + "\n  ".join(broken)


def test_every_current_doc_is_indexed() -> None:
    index = (DOCS / "README.md").read_text(encoding="utf-8")
    missing = [p.name for p in CURRENT_FILES if p.parent == DOCS and p.name not in index]
    assert not missing, f"docs/README.md does not list: {missing}"


def test_every_history_doc_is_indexed() -> None:
    index = (HISTORY / "README.md").read_text(encoding="utf-8")
    missing = [p.name for p in HISTORY_FILES if p.name not in index]
    assert not missing, f"docs/history/README.md does not list: {missing}"


def test_every_doc_opens_with_a_title() -> None:
    untitled = [
        str(p.relative_to(ROOT))
        for p in ALL_FILES
        if not p.read_text(encoding="utf-8").lstrip().startswith("# ")
    ]
    assert not untitled, f"docs without a top-level heading: {untitled}"


def test_current_docs_name_only_paths_that_exist() -> None:
    """A backticked repo path is an instruction to open something.

    Only current pages are checked. `history/` describes a tree that has been
    replaced, and holding it to today's paths would force deleting the record.
    """
    missing: list[str] = []
    for page in CURRENT_FILES:
        for raw in _TOKEN.findall(page.read_text(encoding="utf-8")):
            token = raw.strip().rstrip(".,;:")
            if token in _DELIBERATELY_ABSENT or not _REPO_PATH.match(token):
                continue
            if any(ch in token for ch in "*?<>|"):
                continue
            if not (ROOT / token).exists():
                missing.append(f"{page.relative_to(ROOT)} names missing `{token}`")
    assert not missing, "\n  ".join(["docs name paths that do not exist:", *missing])
