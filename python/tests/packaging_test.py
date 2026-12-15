"""Phase 3 — what an *installed* outfall must still be able to do.

The suite runs from a source checkout, so everything here passes trivially in
development and is exactly where installed-only failures hide. Two were found
by installing the wheel into a clean venv and running it:

* `outfall train` died with a `ModuleNotFoundError` three frames down, because
  the dataset builder lives in `tools/rewrite_dataset` and the wheel packages
  `src/outfall` only. That is a deliberate decision — every training doc starts
  from a clone — so the failure now says so;
* `OUTFALL_DASHBOARD_DIR` never applied. `_dashboard_root` checked the packaged
  `site/` first and the override only if that was missing, and on a real
  install the packaged directory always exists. An override that fires only
  when the thing it overrides is absent is not an override, and two docs
  described it as working.

These tests do not build a wheel: a build in the suite would be slow and would
drag the build backend in. They pin the *invariants* a build depends on —
where runtime assets live, what the entry point is, and how each
installed-only path fails.
"""

from __future__ import annotations

import tomllib
from pathlib import Path

import pytest

from outfall.core.errors import SourceCheckoutRequired
from outfall.gateway.api import FALLBACK_HTML, dashboard_file

PYTHON_ROOT = Path(__file__).resolve().parents[1]
PACKAGE_ROOT = PYTHON_ROOT / "src" / "outfall"


@pytest.fixture(scope="module")
def pyproject() -> dict:
    return tomllib.loads((PYTHON_ROOT / "pyproject.toml").read_text(encoding="utf-8"))


# ---------------------------------------------------------------------------
# the wheel has to carry the things the product reads at runtime
# ---------------------------------------------------------------------------

#: Files the running gateway reads from disk. hatchling ships everything under
#: the packaged tree, so "inside src/outfall" is the same statement as "in the
#: wheel" — and moving one out is how the dashboard would silently become the
#: fallback page on every install.
RUNTIME_ASSETS = (
    "gateway/site/index.html",
    "gateway/site/app.js",
    "gateway/site/styles.css",
)


@pytest.mark.parametrize("rel", RUNTIME_ASSETS)
def test_every_runtime_asset_lives_inside_the_packaged_tree(rel: str, pyproject: dict) -> None:
    packages = pyproject["tool"]["hatch"]["build"]["targets"]["wheel"]["packages"]
    assert packages == ["src/outfall"], (
        "the wheel's packaged tree changed; RUNTIME_ASSETS below assumes everything "
        f"the product reads lives under src/outfall, but packages is {packages!r}"
    )
    asset = PACKAGE_ROOT / rel
    assert asset.is_file(), f"{rel} is missing from the package tree, so no install would have it"
    assert asset.stat().st_size > 0, f"{rel} is empty"


def test_the_dashboard_serves_the_real_asset_not_the_fallback() -> None:
    """The fallback is a diagnostic, never the normal path.

    It says "Dashboard assets not found" and names the directory, so a broken
    install is visible rather than silent — but a working one must never reach
    it.
    """
    for rel in ("index.html", "app.js", "styles.css"):
        served = dashboard_file(rel)
        assert served is not None, f"{rel} did not resolve"
        body, mime = served
        assert body != FALLBACK_HTML, f"{rel} fell back; the packaged site/ was not found"
        assert body.strip()
        assert mime


def test_the_fallback_page_says_what_is_wrong_and_where() -> None:
    """A diagnostic that does not name the fix is just a blank dashboard."""
    assert "not found" in FALLBACK_HTML
    assert "gateway/site" in FALLBACK_HTML
    assert "OUTFALL_DASHBOARD_DIR" in FALLBACK_HTML


def test_an_unknown_dashboard_asset_is_not_served() -> None:
    assert dashboard_file("../config.json") is None
    assert dashboard_file("nope.js") is None


# ---------------------------------------------------------------------------
# the dashboard override, which was dead on every install
# ---------------------------------------------------------------------------


def test_the_dashboard_override_takes_precedence_over_the_packaged_site(tmp_path, monkeypatch) -> None:
    """The bug this file was written for.

    The packaged `site/` always exists on an install, so checking it first made
    `OUTFALL_DASHBOARD_DIR` unreachable — while `AGENTS.md` and
    `docs/MODEL-RUNNERS.md` both documented it as an override.
    """
    mine = tmp_path / "site"
    mine.mkdir()
    (mine / "index.html").write_text("<h1>my dashboard</h1>", encoding="utf-8")
    monkeypatch.setenv("OUTFALL_DASHBOARD_DIR", str(mine))

    served = dashboard_file("index.html")
    assert served is not None
    assert "my dashboard" in served[0]


def test_an_override_pointing_nowhere_falls_back_to_the_packaged_site(tmp_path, monkeypatch) -> None:
    """A typo in the env var must not take the dashboard down."""
    monkeypatch.setenv("OUTFALL_DASHBOARD_DIR", str(tmp_path / "does-not-exist"))
    served = dashboard_file("index.html")
    assert served is not None
    assert served[0] != FALLBACK_HTML


def test_an_override_without_the_requested_file_still_answers(tmp_path, monkeypatch) -> None:
    """A partial override directory is a likely state while editing the SPA."""
    mine = tmp_path / "site"
    mine.mkdir()
    (mine / "index.html").write_text("<h1>mine</h1>", encoding="utf-8")
    monkeypatch.setenv("OUTFALL_DASHBOARD_DIR", str(mine))

    assert "mine" in (dashboard_file("index.html") or ("", ""))[0]
    # app.js is not in the override, and the override wins, so it is simply
    # absent — the page will 404 it, which is visible, rather than mixing two
    # versions of the SPA.
    assert dashboard_file("app.js") is None


# ---------------------------------------------------------------------------
# commands that cannot run from a wheel say so
# ---------------------------------------------------------------------------


def test_the_train_failure_names_the_fix_not_the_import() -> None:
    """An installed `outfall train` used to raise ModuleNotFoundError.

    The message has to carry what to do, because the cause — the dataset
    builder ships with the repo, not the wheel — is not guessable from an
    import error.
    """
    from outfall.core.worker_train import _NO_DATASET_PACKAGE

    assert "source checkout" in _NO_DATASET_PACKAGE
    assert "tools/rewrite_dataset" in _NO_DATASET_PACKAGE
    assert "TRAINING-SETUP.md" in _NO_DATASET_PACKAGE
    # And it must say what *does* work, or it reads like a broken install.
    assert "serve" in _NO_DATASET_PACKAGE


def test_unavailable_is_a_distinct_type_from_a_bug() -> None:
    """Catching bare RuntimeError in the CLI would discard real tracebacks."""
    assert issubclass(SourceCheckoutRequired, RuntimeError)
    assert SourceCheckoutRequired is not RuntimeError


def test_the_cli_reports_an_unavailable_command_as_a_message(monkeypatch, capsys) -> None:
    from outfall import cli

    async def boom(cmd: str, args: list[str], config: str | None) -> None:
        raise SourceCheckoutRequired("needs a checkout: do X")

    monkeypatch.setattr(cli, "_run", boom)
    monkeypatch.setattr("sys.argv", ["outfall", "train"])

    with pytest.raises(SystemExit) as exit_info:
        cli.main()

    assert exit_info.value.code == 2
    err = capsys.readouterr().err
    assert "needs a checkout: do X" in err
    assert "Traceback" not in err


def test_a_real_failure_inside_a_command_keeps_its_traceback(monkeypatch) -> None:
    """The reason the exception type is narrow."""
    from outfall import cli

    async def boom(cmd: str, args: list[str], config: str | None) -> None:
        raise RuntimeError("something actually broke")

    monkeypatch.setattr(cli, "_run", boom)
    monkeypatch.setattr("sys.argv", ["outfall", "status"])

    with pytest.raises(RuntimeError, match="something actually broke"):
        cli.main()


# ---------------------------------------------------------------------------
# the install surface itself
# ---------------------------------------------------------------------------


def test_the_console_script_points_at_something_callable(pyproject: dict) -> None:
    assert pyproject["project"]["scripts"] == {"outfall": "outfall.cli:main"}
    from outfall.cli import main

    assert callable(main)


def test_the_runtime_dependency_set_stays_small(pyproject: dict) -> None:
    """Four deps is a decision, recorded in pyproject's own comment.

    A fifth is allowed, but it should be a choice someone made rather than
    something that arrived with an editor import.
    """
    deps = pyproject["project"]["dependencies"]
    names = sorted(d.split(">")[0].split("[")[0].strip() for d in deps)
    assert names == ["fastapi", "httpx", "pydantic", "uvicorn"], names


def test_training_dependencies_are_an_extra_not_a_runtime_requirement(pyproject: dict) -> None:
    """torch must never be on the path of someone who only wants the gateway."""
    runtime = " ".join(pyproject["project"]["dependencies"])
    assert "torch" not in runtime
    assert "transformers" not in runtime
    assert "torch" in " ".join(pyproject["project"]["optional-dependencies"]["train"])


def test_the_package_declares_the_python_it_needs(pyproject: dict) -> None:
    """`uv tool install` provisions an interpreter from this."""
    assert pyproject["project"]["requires-python"] == ">=3.12"


def test_dependencies_are_a_list_of_strings() -> None:
    """A TOML table inserted mid-`[project]` silently swallows the keys after it.

    Adding `[project.urls]` above `dependencies` once absorbed the dependency
    list into the urls table, and the build failed with
    `URL 'dependencies' ... must be a string` — a message that does not mention
    ordering. This catches the shape before a build does.
    """
    import tomllib

    project = tomllib.loads((PYTHON_ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    assert isinstance(project["dependencies"], list)
    assert all(isinstance(d, str) for d in project["dependencies"])
    assert isinstance(project["urls"], dict)
    assert all(isinstance(v, str) for v in project["urls"].values())


def test_the_typing_marker_ships_with_the_package(pyproject: dict) -> None:
    """`Typing :: Typed` is a lie without py.typed, and the package is mypy-strict."""
    assert "Typing :: Typed" in pyproject["project"]["classifiers"]
    assert (PACKAGE_ROOT / "py.typed").is_file()


def test_the_declared_status_matches_what_the_readme_claims(pyproject: dict) -> None:
    """Two places claiming different stability is how a package oversells itself."""
    classifiers = pyproject["project"]["classifiers"]
    status = [c for c in classifiers if c.startswith("Development Status")]
    assert status == ["Development Status :: 4 - Beta"], status
    readme = (PYTHON_ROOT.parent / "README.md").read_text(encoding="utf-8")
    assert "**Beta**" in readme


def test_the_project_links_somewhere_a_user_can_go(pyproject: dict) -> None:
    """The source is private and there is no changelog, so neither is a public URL.

    Every advertised link has to lead somewhere a user can actually go: the
    public site, not a 404 or a login wall.
    """
    urls = pyproject["project"]["urls"]
    assert urls["Homepage"] == "https://outfall.operivora.com"
    assert urls["Documentation"] == "https://outfall.operivora.com"
    for name, url in urls.items():
        assert url.startswith("https://"), f"{name} is not https: {url}"
        assert "github.com/6yte96" not in url, f"{name} leaks the private repository: {url}"
        assert "changelog" not in url.lower(), f"{name} points at a changelog that does not exist: {url}"


# ---------------------------------------------------------------------------
# the published artifact's metadata
# ---------------------------------------------------------------------------


def test_the_license_is_apache_2_0_and_ships_with_the_package(pyproject: dict) -> None:
    """An expression without the file is metadata only; PyPI shows no license text.

    The canonical text lives at the repository root. The copy under `python/`
    exists because the build root is `python/`, and this test is what keeps the
    two byte-identical.
    """
    project = pyproject["project"]
    assert project["license"] == "Apache-2.0"
    assert "LICENSE" in project["license-files"]
    assert "NOTICE" in project["license-files"]
    packaged = (PYTHON_ROOT / "LICENSE").read_bytes()
    canonical = (PYTHON_ROOT.parent / "LICENSE").read_bytes()
    assert packaged == canonical, "python/LICENSE drifted from the repository LICENSE"
    assert b"Apache License" in packaged and b"Version 2.0" in packaged
    notice_packaged = (PYTHON_ROOT / "NOTICE").read_bytes()
    notice_canonical = (PYTHON_ROOT.parent / "NOTICE").read_bytes()
    assert notice_packaged == notice_canonical, "python/NOTICE drifted from the repository NOTICE"


def test_the_sdist_carries_the_license(pyproject: dict) -> None:
    """A source distribution that cannot show its license is not redistributable."""
    sdist = pyproject["tool"]["hatch"]["build"]["targets"]["sdist"]
    assert "LICENSE" in sdist["include"]
    assert "NOTICE" in sdist["include"]


def test_the_readme_describes_this_release() -> None:
    """Soft checks on the PyPI page: no stale count, and the guide id is real."""
    readme = (PYTHON_ROOT / "README.md").read_text(encoding="utf-8")
    assert "1014" not in readme and "1,014" not in readme, "the README still carries the pre-0.3.0 test count"
    assert "model: guide" in readme, "the harness quickstart does not name the guide id"


def test_the_train_message_names_the_real_repository() -> None:
    """Two drafts of this message got it wrong in opposite directions.

    The first cloned `6yte96/outfall` when the repo was still `alone-router`;
    the second was corrected to `alone-router` and then the repo was renamed to
    `outfall`. A clone command is copy-pasted, so it is pinned here — including
    the directory, because `git clone` names it after the repo and the message
    once said to `cd` somewhere that would not exist.
    """
    from outfall.core.worker_train import _NO_DATASET_PACKAGE

    assert "6yte96/outfall" in _NO_DATASET_PACKAGE
    assert "alone-router" not in _NO_DATASET_PACKAGE
    assert "cd outfall/python" in _NO_DATASET_PACKAGE
