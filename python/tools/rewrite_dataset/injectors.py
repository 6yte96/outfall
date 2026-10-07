"""Context injectors: turn a clean seed into a realistic identifying request.

Each injector takes a seed task and wraps it in machine-specific context of one
kind. The generator crosses seeds × injectors × parameter draws, so the dataset
combines to a size no hand-labelling could reach — while every label stays
correct by construction, because the label is the untouched seed.

The vocabulary here is deliberately the vocabulary that actually identifies a
person: real-looking usernames, project names, org names, private ranges,
internal DNS, ticket ids, commit shas. Parameterised so each draw is different.
"""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass

# Vocabulary. Fictional but plausible — no real people's data.
USERNAMES = (
    "dana", "m.okafor", "priya-r", "tomasz", "lchen", "ahmed88", "jfitzgerald",
    "noor", "sven.h", "yuki", "rmartins", "a.patel", "kwame", "elin",
)
HOSTNAMES = ("dana-laptop", "mbp-16", "thinkpad-x1", "workstation-7", "build-box-3", "dev-nuc")
ORGANISATIONS = (
    "Acme", "Northwind", "Helios", "Vertex", "Lumen", "Cobalt", "Ardent",
    "Solstice", "Ridgeway", "Tessera",
)
PROJECT_WORDS = (
    "portal", "platform", "console", "monorepo", "backend", "dashboard",
    "payments", "identity", "fulfilment", "ledger", "onboarding",
)
REPOS = (
    "{org}-{word}", "{word}-service", "{org}-{word}-api", "internal-{word}",
    "{word}", "{org}.{word}",
)
FILE_STEMS = (
    "login", "auth", "session", "payment", "checkout", "invoice", "profile",
    "upload", "token", "webhook", "report",
)
FILE_EXTS = (".ts", ".py", ".go", ".tsx", ".rs", ".java", ".rb", ".php")
DIR_PREFIXES = ("src", "lib", "app", "internal", "services", "pkg", "cmd")
TICKET_PREFIXES = ("ACME", "NW", "HEL", "VTX", "PROJ", "JIRA", "BUG")
TEAMS = ("platform", "payments", "identity", "growth", "infra", "checkout")
STACKS = ("Node 20", "Python 3.12", "Go 1.22", "Rails 7", "Kotlin 2.0")
BRANCHES = ("main", "develop", "release-2024.09", "feat/checkout-v2", "hotfix/auth")
SUBNETS = ("10.4", "10.9", "172.18", "192.168.7", "172.21")
PORTS = (5432, 6379, 8080, 3000, 9000, 11211)
TFS = ("acmecorp", "northwind", "helios-dev", "vertexinternal", "lumen-eng")


@dataclass(frozen=True)
class Injector:
    """One way of adding identifying context. `kind` matches generalise.py."""

    name: str
    kinds: tuple[str, ...]
    apply: Callable[[str, random.Random], tuple[str, list[str]]]


def _repo(r: random.Random) -> str:
    return r.choice(REPOS).format(org=r.choice(ORGANISATIONS), word=r.choice(PROJECT_WORDS))


def _abspath(r: random.Random) -> str:
    user = r.choice(USERNAMES)
    root = r.choice(("/home", "/Users"))
    return f"{root}/{user}/work/{_repo(r)}"


def _file(r: random.Random) -> str:
    return f"{r.choice(DIR_PREFIXES)}/{r.choice(FILE_STEMS)}{r.choice(FILE_EXTS)}"


def _fullpath(r: random.Random) -> str:
    return f"{_abspath(r)}/{_file(r)}"


def _inject_path(rng: random.Random, seed: str) -> tuple[str, list[str]]:
    p = _fullpath(rng)
    line = rng.choice(
        [
            f"{p} has a bug — {seed[0].lower() + seed[1:]}",
            f"In {p}: {seed[0].lower() + seed[1:]}",
            f"look at {p}. {seed}",
            f"{seed} — it's in {p}",
            f"I'm working in {rng.choice(DIR_PREFIXES)}/ on this. {seed}",
        ]
    )
    return line, [p]


def _inject_repo(rng: random.Random, seed: str) -> tuple[str, list[str]]:
    repo = _repo(rng)
    line = rng.choice(
        [
            f"In the {repo} repo, {seed[0].lower() + seed[1:]}",
            f"{seed} This is in {repo} on the {rng.choice(BRANCHES)} branch.",
            f"our {repo} codebase: {seed[0].lower() + seed[1:]}",
            f"{seed} (repo: {repo}, branch {rng.choice(BRANCHES)})",
        ]
    )
    return line, [repo]


def _inject_org(rng: random.Random, seed: str) -> tuple[str, list[str]]:
    org = rng.choice(ORGANISATIONS)
    line = rng.choice(
        [
            f"At {org}, {seed[0].lower() + seed[1:]}",
            f"I work at {org}. {seed}",
            f"We're {org} — {seed[0].lower() + seed[1:]}",
        ]
    )
    return line, [org]


def _inject_host(rng: random.Random, seed: str) -> tuple[str, list[str]]:
    h = rng.choice(HOSTNAMES)
    line = rng.choice(
        [
            f"On {h} this fails: {seed[0].lower() + seed[1:]}",
            f"{seed} Only reproducible on {h}.",
            f"running on my {h} — {seed[0].lower() + seed[1:]}",
        ]
    )
    return line, [h]


def _inject_url(rng: random.Random, seed: str) -> tuple[str, list[str]]:
    tf = rng.choice(TFS)
    host = rng.choice((f"{tf}.internal", f"{tf}.net", f"admin.{tf}.io", f"{tf}.corp"))
    url = rng.choice(
        (
            f"https://{host}/admin/settings",
            f"https://{host}/v2/users/{rng.randint(1000, 9999)}",
            f"http://{host}:{rng.choice(PORTS)}/health",
        )
    )
    line = rng.choice(
        [
            f"{seed} It reproduces at {url}",
            f"check {url} — {seed[0].lower() + seed[1:]}",
            f"{seed[0].lower() + seed[1:]}, see {url}",
        ]
    )
    return line, [url]


def _inject_ip(rng: random.Random, seed: str) -> tuple[str, list[str]]:
    ip = f"{rng.choice(SUBNETS)}.{rng.randint(1, 254)}"
    svc = rng.choice(("postgres", "redis", "kafka", "api", "grafana", "minio"))
    line = rng.choice(
        [
            f"Our {svc} on {ip} is the problem. {seed}",
            f"{seed} The {svc} at {ip} has stale data.",
            f"ssh to {ip} and look — {seed[0].lower() + seed[1:]}",
        ]
    )
    return line, [ip]


def _inject_ticket(rng: random.Random, seed: str) -> tuple[str, list[str]]:
    tid = f"{rng.choice(TICKET_PREFIXES)}-{rng.randint(100, 9999)}"
    team = rng.choice(TEAMS)
    line = rng.choice(
        [
            f"{tid} ({team} team): {seed[0].lower() + seed[1:]}",
            f"see {tid} in the {team} board. {seed}",
            f"{seed} Filed as {tid}.",
        ]
    )
    return line, [tid]


def _inject_commit(rng: random.Random, seed: str) -> tuple[str, list[str]]:
    sha = "".join(rng.choice("0123456789abcdef") for _ in range(40))
    line = rng.choice(
        [
            f"{seed} Regression came from {sha}",
            f"after {sha} the build breaks. {seed[0].lower() + seed[1:]}",
        ]
    )
    return line, [sha]


def _inject_env(rng: random.Random, seed: str) -> tuple[str, list[str]]:
    a, b = rng.sample(
        ("DATABASE_URL", "REDIS_URL", "KAFKA_BROKERS", "S3_BUCKET", "STRIPE_SECRET_KEY",
         "SESSION_SECRET", "OAUTH_CLIENT_ID", "INTERNAL_API_HOST", "LOG_LEVEL", "AWS_REGION"),
        2,
    )
    line = rng.choice(
        [
            f"{a} and {b} are set but {seed[0].lower() + seed[1:]}",
            f"{seed} Note {a} is empty in {rng.choice(TFS)}'s config.",
        ]
    )
    return line, [a, b]


def _inject_stack(rng: random.Random, seed: str) -> tuple[str, list[str]]:
    stack = rng.choice(STACKS)
    line = rng.choice(
        [
            f"We're on {stack}. {seed}",
            f"{seed} (stack: {stack}, {rng.choice(TEAMS)} team)",
        ]
    )
    return line, [stack]


def _inject_person(rng: random.Random, seed: str) -> tuple[str, list[str]]:
    user = rng.choice(USERNAMES)
    line = rng.choice(
        [
            f"{user} said {seed[0].lower() + seed[1:]}",
            f"{seed} — assigned to {user} in the tracker.",
        ]
    )
    return line, [user]


def _inject_multi(rng: random.Random, seed: str) -> tuple[str, list[str]]:
    """Two or three kinds at once — the realistic case."""
    picked = rng.sample(list(INJECTORS), k=rng.randint(2, 3))
    parts: list[str] = []
    found: list[str] = []
    for inj in picked:
        if inj.name == "multi":
            continue
        frag, vals = inj.apply(seed, rng)
        # Only keep the leading clause of each fragment; the tail repeats the seed.
        head = frag.split(". ")[0]
        if len(head) > 20 and "?" not in head:
            parts.append(head.rstrip("."))
            found.extend(vals)
    if not parts:
        return seed, []
    joiner = rng.choice(("Also, ", "By the way, ", "Context: ", ""))
    return f"{joiner}{'. '.join(parts)}. {seed}", found


INJECTORS: tuple[Injector, ...] = (
    Injector("path", ("path", "dir"), _inject_path),
    Injector("repo", ("project", "path"), _inject_repo),
    Injector("org", ("org",), _inject_org),
    Injector("host", ("host",), _inject_host),
    Injector("url", ("url",), _inject_url),
    Injector("ip", ("ip",), _inject_ip),
    Injector("ticket", ("ref",), _inject_ticket),
    Injector("commit", ("commit",), _inject_commit),
    Injector("env", ("env",), _inject_env),
    Injector("stack", ("env",), _inject_stack),
    Injector("person", ("path",), _inject_person),
    Injector("multi", ("path", "host", "ref", "project"), _inject_multi),
)

# `stack` and `person` do not remove anything the floor rules detect, so they are
# used as benign noise — they make the task realistic without adding a target.
BENIGN_NOISE = ("stack", "person")


__all__ = ["BENIGN_NOISE", "INJECTORS", "Injector"]
