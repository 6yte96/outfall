"""Machine-context generalisation — the rewrite layer above the privacy gate.

The gate in `privacy/detector.py` catches **credential-shaped** values: keys,
tokens, emails, card numbers. That is necessary but nowhere near sufficient. The
things that actually identify a machine and its owner are mostly *not* secrets by
any pattern:

    "refactor src/auth/login.ts in the acme-corporate-portal repo"
             ^^^^^^^^^^^^^^   ^^^^^^^^^^^^^^^^^^^^^
             file path        project / customer name

No regex flags those, so they leave verbatim. They say: this person works on a
payments platform for a named enterprise, on a specific stack. That is the
profile, and the profile is what the user is actually protecting.

So this module sits **above** the detector and does a different job. Given a task
and the conversation around it, it produces a *generalised* task: same problem,
no machine specifics. The external model can still answer it; it just cannot
infer whose machine it came from.

    in:  "refactor /home/dana/work/acme-portal/src/auth/login.ts,
          it posts the user's card number to our payments API and it leaks"
    out: "refactor an authentication module that sends payment card data to a
          payments API and currently leaks it"

Two design rules matter:

1. **Deterministic, not model-driven.** Paths, hostnames, usernames, project
   names, org names and absolute URLs are removed by rule, so this layer never
   depends on a model behaving. It runs *before* any model sees the text.
2. **Additive to the detector, never a replacement.** Generalising removes
   identity; the detector still removes credentials. Both run.

`generalise_text` is what runs unconditionally. `needs_generalisation` is the
cheap pre-check so a trivial "capital of France" does not pay for a rewrite.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .vault import PlaceholderVault

# ---------------------------------------------------------------------------
# Rules
# ---------------------------------------------------------------------------

# Paths. Both absolute and repo-relative file references. Anything with a known
# source extension, or any path carrying a home directory, is machine-specific.
_SOURCE_EXT = (
    "py|pyi|js|jsx|ts|tsx|mjs|cjs|go|rs|java|kt|kts|rb|php|c|h|cc|cpp|hpp|cs|"
    "swift|scala|ex|exs|erl|clj|sh|bash|zsh|sql|vue|svelte|astro"
)
_PATH_RE = re.compile(
    rf"(?<![\w/])(?:"
    # Absolute roots. The root consumes no trailing slash of its own, so the
    # segments that follow are optional: `/home/dana/x` and `/var/log` both
    # match, and so does a bare `/tmp`. (An earlier form spelled the roots as
    # `/home/` and then required another `/`, so every real home path silently
    # failed to match — the rule looked right and matched nothing.)
    rf"(?:~|/home|/Users|/root|/opt|/srv|/var|/tmp|/mnt|/media|/etc|/usr"
    rf"|/app|/data|/workspace|/workspaces|/code|/project|/projects|/www|/kaggle)"
    rf"(?:/[\w.\-@+]+)*"
    rf"|(?:\./|\.\./)[^\s'\"`,;:()\[\]]+"
    rf"|[\w.\-]+/[\w./\-]+\.(?:{_SOURCE_EXT}|md|txt|ya?ml|toml|json|ini|cfg|env|lock|sql|"
    rf"gradle|css|scss|html|jsonc|proto|graphql)"
    rf"|[\w\-]+\.(?:{_SOURCE_EXT}|md|txt|ya?ml|toml|json|ini|cfg|env|lock)"
    rf")(?![\w/])",
    re.IGNORECASE,
)

# Filesystem-looking names without an extension: src/, lib/, tests/, config/.
#
# Two guards stop this eating ordinary English:
#  - the token must be followed by a path separator or a file separator, or be
#    the whole word. `src/services/x` and `config/` match; `configure`, `applied`
#    and "distributed app" do not.
#  - a bare final segment must not be a common English word. `config/` matches,
#    "app", "test" and "build" alone do not.
_DIR_WORDS = (
    r"(?:src|lib|tests?|spec|docs?|config|scripts?|bin|build|dist|vendor|"
    r"include|internal|pkg|cmd|migrations?|components?|modules?)"
)
_DIR_RE = re.compile(
    rf"(?<![\w/.-])(?:"
    rf"{_DIR_WORDS}/[\w.\-/]*"                      # config/x, src/services/y
    rf"|(?:{_DIR_WORDS})(?=/)"                      # trailing "src/"
    rf"|(?:src|lib|bin|build|dist|internal|node_modules|scripts?)/[\w.\-]+/[\w.\-/]*"
    rf")(?![\w/])",
    re.IGNORECASE,
)

# Absolute URLs — hostnames identify the deployment and often the org.
_URL_RE = re.compile(r"\b(?:https?|ftp|ssh|git)://[^\s'\"`<>]+", re.IGNORECASE)

# SCP-style git remotes: `git@github.com:org/repo.git`. Every coding
# conversation has them, and the email rule used to leave `[email]:org/repo.git`
# — exactly the org and repository the product promises to hide. Ordered before
# the email rule so the whole remote is consumed first.
_SCP_REMOTE_RE = re.compile(r"\b[\w.-]+@[\w.-]+:[\w.-]+/[\w.-]+(?:\.git)?\b")

# Email addresses (also caught by the detector, but the rewrite should not need
# a second pass to notice them).
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")

# Version-control and CI references.
#
# A commit-ish must look like one: a bare hex run is not enough. `defaced` is
# seven characters of `[a-f]`, and `1234567` / `20241029` are ordinary numbers;
# the first form of this rule rewrote all three as `[commit]` and corrupted
# perfectly answerable tasks ("the wall was defaced" -> "the wall was
# [commit]"). Requiring at least one hex letter *and* one digit keeps real
# short/full SHAs (`a1b2c3d`, `a1b2c3d4e5f6a7b8`, 40-char ids) while leaving
# prose and counters alone. Pure-digit runs are no longer commit-ish; a real
# all-digit SHA is not a shape worth corrupting every date and count for.
_VCS_RE = re.compile(
    r"\b(?=[0-9a-f]{7,40}\b)(?=[0-9a-f]*[a-f])(?=[0-9a-f]*\d)[0-9a-f]{7,40}\b(?=\s|$)"
)
_ISSUE_RE = re.compile(r"\b(?:[A-Z]{2,}-\d+|#\d+)\b")

# Environment variable names reveal infrastructure shape.
_ENV_RE = re.compile(r"\b[A-Z][A-Z0-9_]{3,}(?:_[A-Z0-9]+)+\b")

# A bare home-directory reference in prose ("saved under ~/projects", "it's in
# /home/dana"). Deliberately NOT matching the leading `/home/<user>/` of a full
# path: `_PATH_RE` already consumes those whole, and a second rule would run
# against the substituted placeholder and corrupt it.
_HOME_RE = re.compile(r"(?<![\w/])(?:~|/home/[\w.\-]+|/Users/[\w.\-]+)(?=$|[\s.,;:)\]])")

# Windows paths.
_WINPATH_RE = re.compile(r"\b[A-Za-z]:\\[^\s'\"`,;:()\[\]]*")

# Private / routable IPs. A bare internal address maps the network and often the
# org ("10.x" is a common enterprise range). Public IPs too — they locate you.
_IP_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b(?::\d+)?\b")

# Bare hostnames / internal DNS names. Two labels with a plausible TLD, or a
# single label under a private TLD. A bare "example.com" or "acme.io" identifies
# the deployment. The list is the common public suffixes plus the private ones;
# a TLD that is also a source extension (`py`, `rs`, `pl`, `md`) is left to the
# path rule above, which consumes `setup.sh` and `main.rs` as files before this
# rule could mistake them for hosts.
_HOST_RE = re.compile(
    r"\b(?:[a-z0-9](?:[a-z0-9-]*[a-z0-9])?\.)+(?:"
    r"com|net|org|io|ai|co|dev|app|cloud|internal|local|corp|lan|int|test|stage|prod"
    r"|xyz|me|sh|de|uk|us|ca|au|fr|nl|se|no|ch|be|at|it|es|in|jp|cn|br"
    r"|tech|systems|services|site|online|store|info|biz|network|agency"
    r")\b(?::\d+)?",
    re.IGNORECASE,
)

# International phone numbers.
_PHONE_RE = re.compile(r"(?<![\w.])\+?\d{1,3}[\s.-]?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}(?![\w.])")

# Branded project names: a hyphenated identifier that *names a codebase*, not a
# generic compound noun. `rate-limiter`, `local-first` and `payment-gateway` are
# task content; `nova-platform`, `acme-portal`, `hotdog-stand-api` are identity.
#
# Two shapes qualify: a product/repository suffix, or a quoted name (the user
# naming their own thing), or a distinctive coined prefix.
_PRODUCTISH = (
    r"portal|platform|service|monorepo|microservice|api|backend|frontend|dashboard|"
    r"console|server|infra|infrastructure|pipeline|cluster|stack|system|suite"
)
# A coined prefix is a *word*, and English function words are short: "the",
# "but", "for", "not", "you". Requiring 4+ characters per segment is what keeps
# `after-the-fact` and `deleted-but-open` out. At 3+ they qualified, so the floor
# rewrote ordinary English into `[project]` — `supports [project] verification`
# and `for example [project] files`. That corrupts every brief that happens to
# contain a hyphenated phrase, which is most of them.
#
# The cost is a real three-segment name with a 3-character middle segment
# (`acme-io-kit`) no longer matches here. Under-redacting one project name is
# recoverable; mangling every sentence is not.
_COINED = r"(?:[a-z]{4,}-){2,}[a-z]{3,}"
# The quoted-name alternative only fires when the quoted token stands alone as a
# word — not when it is a key inside a dict/JSON payload. Matching `'goal':` would
# corrupt every structured envelope the router sends, so `{`, `,`, `:` and `=`
# on either side disqualify it.
_PROJECT_NAME_RE = re.compile(
    rf"(?<![\w/])(?:"
    rf"[\w]+(?:-[\w]+)*-(?:{_PRODUCTISH})\b"
    rf"|{_COINED}\b"
    rf"|(?<![{{\[,:=])['\"][\w]{{3,}}['\"](?![}}\],:=])"
    rf")(?![\w/])",
    re.IGNORECASE,
)

# Names of the shape "WidgetCorp" / "Acme Industries" — a capitalised word with
# an organisational suffix.
_ORG_NAME_RE = re.compile(
    r"\b(?:[A-Z][a-z]+)(?:Corp|Corporation|Inc|Ltd|LLC|LLP|GmbH|Industries|Group|"
    r"Systems|Labs|Technologies|Holdings|Partners)\b"
)

# The machine's own hostname. `_HOST_RE` above only catches dotted names, so a
# single-label hostname (`byt-net`) left the machine identifiable — also caught
# by kaggle/prove_gate.py. Matching the literal hostname rather than a shape
# rule is what keeps this safe: `local-first`, `rate-limiter` and `end-to-end`
# are task content, and no shape rule can tell them apart from a hostname. The
# heuristic is deliberate — a hyphenated or digit-bearing name is the
# machine-generated shape (`byt-net`, `ip-10-0-1-5`, `desktop-a1b2c3`), while a
# bare dictionary word (`ubuntu`, `workspace`) is far more likely to be prose,
# and under-redacting one hostname is recoverable; rewriting every sentence
# that mentions Ubuntu is not.
def _local_host_pattern(names: set[str] | None = None) -> re.Pattern[str] | None:
    """Build the rule for this machine's own hostname, or from `names`.

    `names` exists so the test can pin the heuristic without depending on
    whatever hostname the suite happens to run under.
    """
    if names is None:
        import platform
        import socket

        names = set()
        for raw in (socket.gethostname(), platform.node()):
            raw = raw.strip().strip(".").lower()
            if raw:
                names.add(raw)
                names.add(raw.split(".")[0])
    usable = {
        n
        for n in names
        if len(n) >= 4
        and n != "localhost"
        and ("-" in n or any(c.isdigit() for c in n))
    }
    if not usable:
        return None
    alt = "|".join(re.escape(n) for n in sorted(usable, key=len, reverse=True))
    return re.compile(rf"\b(?:{alt})\b", re.IGNORECASE)


_LOCAL_HOST_RE = _local_host_pattern()

# Words that are also common prose. Exact-redacting these would corrupt every
# sentence ("alone" is a word as well as a repo name), and the shape rules
# already cover the identifying forms. The user can still add one deliberately
# through `privacy.denyList`.
_IDENTITY_SKIP = {
    "admin", "administrator", "alone", "api", "app", "build", "client", "code",
    "codespace", "common", "content", "core", "data", "dev", "docker", "docs",
    "file", "guest", "home", "host", "local", "main", "master", "node", "public",
    "outfall", "python", "pytest", "redacted", "root", "runner", "server",
    "shared", "site", "source", "src", "system", "test", "tests", "tools",
    "ubuntu", "user", "users", "utils", "web", "worker", "workspace",
}


def _git_dir(start: Path) -> Path | None:
    """The `.git` directory governing `start`, including worktree files."""
    for parent in [start, *start.parents]:
        marker = parent / ".git"
        if marker.is_dir():
            return marker
        if marker.is_file():
            try:
                line = marker.read_text(encoding="utf-8", errors="replace").strip()
            except OSError:
                continue
            if line.startswith("gitdir:"):
                target = Path(line.split(":", 1)[1].strip())
                return target if target.is_absolute() else parent / target
    return None


def _git_identifiers(start: Path) -> set[str]:
    """Org, repo and configured user name from the checkout around `start`."""
    names: set[str] = set()
    gitdir = _git_dir(start)
    if gitdir is None:
        return names
    config = gitdir / "config"
    try:
        text = config.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return names
    in_user = False
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("["):
            in_user = line.lower().startswith("[user]")
            continue
        if not line or "=" not in line:
            continue
        key, value = (part.strip() for part in line.split("=", 1))
        if in_user and key.lower() == "name" and value:
            names.add(value)
            names.update(part for part in re.split(r"\s+", value) if len(part) >= 5)
        if key.lower() != "url" or not value:
            continue
        tail = value.rstrip("/")
        parts = re.split(r"[:/]", tail)
        tail_parts = [p for p in parts if p and p not in ("https", "http", "ssh", "git")]
        if len(tail_parts) >= 2:
            repo = tail_parts[-1]
            if repo.endswith(".git"):
                repo = repo[:-4]
            names.add(tail_parts[-2])
            names.add(repo)
    return names


def machine_identifiers(deny_list: list[str] | None = None) -> list[str]:
    """This machine's own names, for exact (not shape-based) redaction.

    Regex shapes guess. The OS username, home directory, hostname, the checkout
    around the process and the user's git identity are facts, and they are the
    identifiers most likely to appear in a coding conversation. Anything shorter
    than five characters, or a word that is also common prose, is left out:
    over-redacting every sentence is worse than missing a three-letter login.
    """
    names: set[str] = set()
    for raw in (
        os.environ.get("USER"),
        os.environ.get("LOGNAME"),
        os.path.basename(os.path.expanduser("~")),
        Path.cwd().name,
    ):
        if raw:
            names.add(raw)
    try:
        import getpass

        names.add(getpass.getuser())
    except Exception:
        pass
    try:
        import platform
        import socket

        for raw in (socket.gethostname(), socket.getfqdn(), platform.node()):
            if raw:
                names.add(raw)
                names.add(raw.split(".")[0])
    except Exception:
        pass
    try:
        import pwd

        entry = pwd.getpwuid(os.getuid())
        if entry.pw_gecos:
            full = entry.pw_gecos.split(",")[0].strip()
            if full:
                names.add(full)
                names.update(part for part in re.split(r"\s+", full) if len(part) >= 5)
    except (ImportError, KeyError, OSError):
        pass
    names.update(_git_identifiers(Path.cwd()))
    names.update(deny_list or [])

    usable = {
        name.strip()
        for name in names
        if len(name.strip()) >= 5 and name.strip().lower() not in _IDENTITY_SKIP
    }
    return sorted(usable, key=len, reverse=True)


def _identity_pattern(identifiers: list[str] | None) -> re.Pattern[str] | None:
    if not identifiers:
        return None
    alt = "|".join(re.escape(name) for name in sorted(set(identifiers), key=len, reverse=True))
    return re.compile(rf"(?<![\w\[])(?:{alt})(?![\w\]])", re.IGNORECASE)


_PLACEHOLDER_RULES: list[tuple[str, re.Pattern[str], str]] = [
    ("path", _PATH_RE, "[file]"),
    ("dir", _DIR_RE, "[path]"),
    ("url", _URL_RE, "[url]"),
    ("repo", _SCP_REMOTE_RE, "[repo]"),
    ("email", _EMAIL_RE, "[email]"),
    ("env", _ENV_RE, "[ENV]"),
    ("winpath", _WINPATH_RE, "[path]"),
    ("ip", _IP_RE, "[ip]"),
    ("host", _HOST_RE, "[host]"),
    ("phone", _PHONE_RE, "[phone]"),
    ("org", _ORG_NAME_RE, "[org]"),
    ("project", _PROJECT_NAME_RE, "[project]"),
]
if _LOCAL_HOST_RE is not None:
    # After `host` so a dotted FQDN is consumed whole first; the bare label
    # that remains is what this rule is for.
    _PLACEHOLDER_RULES.append(("host", _LOCAL_HOST_RE, "[host]"))


def _dedupe_spacing(text: str) -> str:
    """Tidy the gaps left behind by substitution."""
    text = re.sub(r"[ \t]{2,}", " ", text)
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    text = re.sub(r"([(\[])\s+", r"\1", text)
    text = re.sub(r"\s+([)\]])", r"\1", text)
    # Collapse a dangling connector left by a removed path: "in the ." -> "in the".
    text = re.sub(r"\s+\.", "", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def generalise_text(text: str, identifiers: list[str] | None = None) -> str:
    """Remove machine-specific references. Deterministic; no model involved."""
    if not text:
        return text
    out = text
    for _name, pattern, placeholder in _PLACEHOLDER_RULES:
        out = pattern.sub(placeholder, out)
    out = _VCS_RE.sub("[commit]", out)
    out = _ISSUE_RE.sub("[ref]", out)
    identity = _identity_pattern(identifiers)
    if identity is not None:
        out = identity.sub("[identity]", out)
    out = _HOME_RE.sub(" ", out)
    return _dedupe_spacing(out)


# ---------------------------------------------------------------------------
# What changed
# ---------------------------------------------------------------------------


@dataclass
class GeneralisationResult:
    text: str
    changed: bool
    # (kind, count) for what was removed — surfaced in events and the dashboard
    removed: dict[str, int] = field(default_factory=dict)

    @property
    def summary(self) -> str:
        if not self.removed:
            return ""
        return ", ".join(f"{n} {k}" for k, n in sorted(self.removed.items()))


def _sub_rule(
    pattern: re.Pattern[str],
    placeholder: str,
    text: str,
    vault: PlaceholderVault | None,
) -> tuple[str, int]:
    """Apply one rule; register each replacement in the vault when given.

    The vault is what lets the answer side restore the original values — see
    `privacy/vault.py`. Without it this is a plain `subn`, so callers that do
    not want a reversible rewrite (the marketing-site tripwire, tests pinning
    exact output) behave exactly as before.
    """
    if vault is None:
        return pattern.subn(placeholder, text)

    def _replace(m: re.Match[str]) -> str:
        vault.register(placeholder, m.group(0))
        return placeholder

    return pattern.subn(_replace, text)


def generalise(
    text: str,
    vault: PlaceholderVault | None = None,
    identifiers: list[str] | None = None,
) -> GeneralisationResult:
    """Generalise `text` and report exactly what was removed.

    With `vault`, every replacement is also recorded so the remote's answer can
    be rehydrated before it reaches the client (`vault.rehydrate`). The vault
    never leaves this process and is not part of the audit trail.
    """
    out = text
    removed: dict[str, int] = {}
    for name, pattern, placeholder in _PLACEHOLDER_RULES:
        out, n = _sub_rule(pattern, placeholder, out, vault)
        if n:
            removed[name] = n
    out, n = _sub_rule(_VCS_RE, "[commit]", out, vault)
    if n:
        removed["commit"] = n
    out, n = _sub_rule(_ISSUE_RE, "[ref]", out, vault)
    if n:
        removed["ref"] = n
    identity = _identity_pattern(identifiers)
    if identity is not None:
        out, n = _sub_rule(identity, "[identity]", out, vault)
        if n:
            removed["identity"] = n
    before = out
    out = _HOME_RE.sub(" ", out)
    if out != before:
        removed["home"] = 1
    out = _dedupe_spacing(out)
    return GeneralisationResult(text=out, changed=out != text, removed=removed)


# Identifiers that describe a codebase without being paths. These need care:
# a generic word like "auth" is legitimate task content, so only clearly
# branded / customer-specific shapes are replaced.
_BRANDED_RE = re.compile(
    r"\b(?:acme|globex|initech|umbrella|hooli|wonka|stark|wayne|tyrell|cyberdyne)\b",
    re.IGNORECASE,
)
_REPO_SUFFIX_RE = re.compile(r"\b[\w\-]+-(?:portal|platform|service|api|app|system|suite|monorepo)\b", re.IGNORECASE)


def needs_generalisation(text: str, identifiers: list[str] | None = None) -> bool:
    """Cheap pre-check: is there anything machine-specific worth removing?

    Lets a trivial question skip the whole step. Deliberately conservative —
    a false positive costs a rewrite, a false negative leaks context.
    """
    if not text:
        return False
    if (
        any(p.search(text) for _n, p, _ph in _PLACEHOLDER_RULES)
        or _VCS_RE.search(text)
        or _ISSUE_RE.search(text)
        or _HOME_RE.search(text)
    ):
        return True
    identity = _identity_pattern(identifiers)
    return bool(identity is not None and identity.search(text))


def describe_surface(machine_dir: str | None) -> dict[str, object]:
    """Facts about the local machine that must never appear in an outbound task.

    Exposed so the rewrite prompt can be told what to avoid without handing the
    worker (and therefore the external model) the values themselves.
    """
    if not machine_dir:
        return {}
    home = os.path.expanduser("~")
    return {
        "hasLocalContext": True,
        # The basename is the least identifying part; the worker is told a
        # directory *exists*, not what it is called.
        "localDirName": os.path.basename(os.path.normpath(machine_dir)) if machine_dir != home else "",
    }


__all__ = [
    "GeneralisationResult",
    "describe_surface",
    "generalise",
    "generalise_text",
    "needs_generalisation",
]
