"""Regression suite for the generalisation floor.

Written after wiring the floor into the privacy gate, and it pins the failures
found during that work:

- absolute home paths did not match at all (the pattern spelled `/home/` and then
  required a *second* slash, so every real path fell through) — the rule looked
  correct and matched nothing;
- `_HOME_RE` ran after `_PATH_RE` and re-stripped the leading `/home/<user>/`
  from an already-substituted placeholder, corrupting it;
- the quoted-project-name rule matched dict and JSON keys, mangling every
  structured envelope the router sends (`{'goal': ...}` -> `{[project]: ...}`);
- a bare `/etc` path was not in the root list.

The floor is security-relevant: it runs on everything outbound, so both
directions matter. A false positive corrupts a task; a false negative leaks the
machine.
"""

from __future__ import annotations

import pytest

from outfall.privacy.generalise import (
    generalise,
    generalise_text,
    needs_generalisation,
)

# (input, must_change)
LEAKS = [
    "error in /home/dana/work/acme-portal/src/auth/login.ts",
    "the file /Users/dana/dev/x/main.go line 40",
    "config at /etc/nginx/nginx.conf",
    "saved under ~/projects/thing",
    "look in src/auth/login.ts please",
    "check https://internal.acme-corp.net/admin/panel",
    "our postgres is on 10.4.2.9",
    "the dashboard at admin.acme.io shows revenue",
    "mail alice@corp.com about it",
    "call +1 415-555-0142 about invoice",
    "review PR ACME-4471 in the payments repo",
    "commit a1b2c3d4e5f6a7b8 broke the build",
    "our NODE_ENV and DATABASE_URL are wrong",
    "at WidgetCorp we hit this last quarter",
    "my repo is called 'nova-platform'",
    "error in C:\\Users\\dana\\project\\main.go",
]

# (input, must_not_change)
SAFE = [
    "What is the capital of France?",
    "explain how OAuth2 refresh tokens work",
    "design a rate limiter using Redis",
    "write a Python function that reverses a linked list",
    "how do I configure nginx to proxy websockets?",
    "compare PostgreSQL and SQLite for a local-first app",
    "the login page needs a password reset flow with email verification",
    "sort the array in place and return the new head",
    "refactor our authentication module to use refresh tokens",
    "call web_search with the city name",
    "the app.config file is malformed",
    "build a library for parsing",
    "my password is hunter2, is it strong enough?",
    # Shapes the old commit rule ate: an ordinary word made only of [a-f], and
    # plain counters/dates. They are not machine context and must survive.
    "The wall was defaced over the weekend.",
    "We now have 1234567 active users.",
    "Release 20241029 shipped on Friday.",
]

# Structured payloads the router sends internally. Corrupting these breaks the
# ASK envelope and the delegation contract, not just privacy.
STRUCTURED = [
    "ASK envelope: {'goal': 'find weather in berlin', 'tools': []}",
    '{"goal": "x", "attempt": null, "errorClass": null}',
    '{"model": "gpt-4o", "messages": [{"role": "user"}]}',
    "{'a': 1, 'b-c': 2}",
]


@pytest.mark.parametrize("text", LEAKS)
def test_machine_context_is_removed(text: str) -> None:
    assert generalise(text).changed, f"leaked: {text!r}"


@pytest.mark.parametrize("text", SAFE)
def test_task_content_is_untouched(text: str) -> None:
    res = generalise(text)
    assert not res.changed, f"over-generalised {text!r} -> {res.text!r}"


@pytest.mark.parametrize("text", STRUCTURED)
def test_structured_payloads_are_not_mangled(text: str) -> None:
    res = generalise(text)
    assert not res.changed, f"corrupted payload {text!r} -> {res.text!r}"


def test_substituted_placeholders_are_not_re_substituted() -> None:
    """`_HOME_RE` used to eat `/home/<user>/` out of an existing `[file]`."""
    res = generalise("error in /home/dana/x/main.py")
    assert res.text == "error in [file]"
    assert "[file]" in res.text


def test_home_path_is_actually_matched() -> None:
    """The double-slash bug: the rule matched nothing at all."""
    assert generalise("/home/dana/work/app/src/index.ts").changed
    assert generalise("/Users/dana/dev/main.go").changed


def test_generalise_text_matches_generalise() -> None:
    for text in LEAKS[:5]:
        assert generalise_text(text) == generalise(text).text


def test_needs_generalisation_is_a_cheap_superset() -> None:
    """Anything that would change must be flagged as worth checking."""
    for text in LEAKS:
        assert needs_generalisation(text), text
    for text in SAFE:
        assert not needs_generalisation(text), text


def test_removed_counts_are_reported() -> None:
    res = generalise("error in /home/dana/work/acme-portal/src/auth/login.ts")
    assert res.removed
    assert set(res.removed) <= {
        "path", "dir", "url", "email", "env", "winpath",
        "ip", "host", "phone", "org", "project", "commit", "ref", "home",
    }
    assert res.summary


def test_local_hostname_is_generalised() -> None:
    """A single-label hostname (`byt-net`) escaped every shape rule.

    Found by kaggle/prove_gate.py: the dotted `_HOST_RE` needs a `label.tld`,
    so the machine's own name crossed a real delegation verbatim. Matching the
    literal hostname is what makes this safe — no shape rule can separate a
    hostname from `local-first` or `rate-limiter`.
    """
    from outfall.privacy.generalise import _local_host_pattern

    rule = _local_host_pattern({"byt-net"})
    assert rule is not None
    assert rule.sub("[host]", "build on byt-net exits 137") == "build on [host] exits 137"
    # Case-insensitive: hostnames are not case-stable across lookups.
    assert rule.sub("[host]", "on BYT-NET") == "on [host]"


def test_local_hostname_heuristic_skips_prose_words() -> None:
    """A bare dictionary-word hostname is far more likely to be prose.

    Rewriting every sentence that mentions Ubuntu corrupts briefs; missing one
    hostname is recoverable. Only the machine-generated shape (hyphen or digit)
    qualifies.
    """
    from outfall.privacy.generalise import _local_host_pattern

    assert _local_host_pattern({"ubuntu", "workspace", "localhost"}) is None
    assert _local_host_pattern(set()) is None
    assert _local_host_pattern({"ip-10-0-1-5"}) is not None
    assert _local_host_pattern({"desktop-a1b2c3"}) is not None
    # Too short to trust as a token boundary match.
    assert _local_host_pattern({"by1"}) is None
