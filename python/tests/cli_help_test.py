"""`outfall <cmd> --help` must print usage, not run the command.

Every one of these was broken at once by a single line: `_extract_global`
dropped `--help` from the argument list without reporting it, so the
`has_help` check downstream could never fire. `outfall status --help` ran
status, and `outfall chat --help` started an interactive session that then
crashed on EOF from a pipe.

These are pinned because the failure is invisible until someone runs the flag:
no import error, no warning, just the wrong thing happening.
"""

from __future__ import annotations

import io
from contextlib import redirect_stdout

from outfall.cli import _extract_global, main


def _run(argv: list[str]) -> str:
    buf = io.StringIO()
    with redirect_stdout(buf):
        main(argv)
    return buf.getvalue()


def test_extract_global_reports_help_instead_of_dropping_it() -> None:
    config, rest, help_requested = _extract_global(["status", "--help"])
    assert rest == ["status"]
    assert help_requested is True
    assert config is None

    config, rest, help_requested = _extract_global(["--config", "c.json", "chat", "-h"])
    assert config == "c.json"
    assert rest == ["chat"]
    assert help_requested is True

    # A run without help must not claim it was asked for.
    _, rest, help_requested = _extract_global(["status"])
    assert rest == ["status"]
    assert help_requested is False


def test_help_prints_usage_and_bare_outfall_starts_the_product() -> None:
    """Bare `outfall` is the product now, not the help screen.

    `docs/USER-JOURNEY.md` §1: no subcommand must find a worker and serve. The
    help text is still one flag away — which is the only form that can be tested
    without a worker on the machine.
    """
    assert "outfall <command>" in _run(["help"])
    assert "outfall <command>" in _run(["--help"])


def test_status_help_prints_usage_instead_of_probing_the_gateway() -> None:
    # The tell is that no worker/provider status appears — `--help` must not
    # reach Outfall.init at all.
    out = _run(["status", "--help"])
    assert "outfall <command>" in out
    assert "worker:" not in out.lower()


def test_chat_help_prints_its_own_usage_without_loading_a_worker() -> None:
    out = _run(["chat", "--help"])
    assert "outfall chat" in out
    assert "[delegate]" in out
    # Nothing was constructed, so nothing logged a worker line.
    assert "worker:" not in out.lower()


def test_train_help_prints_its_own_usage() -> None:
    out = _run(["train", "--help"])
    assert "outfall train" in out
    assert "plan" in out


def test_config_is_still_extracted_for_help_invocation() -> None:
    # `--config` and `--help` can appear in either order.
    assert _extract_global(["--config", "a.json", "status", "--help"])[0] == "a.json"
    assert _extract_global(["status", "--config", "b.json", "--help"])[0] == "b.json"
