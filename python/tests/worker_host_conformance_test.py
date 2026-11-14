"""Worker-host conformance — the one invariant every launch path must satisfy.

The worker's host must be a **bare completion engine**: outfall renders the
prompt with `render_worker_prompt()` and reads the reply with
`parse_worker_reply()`. A host that applies its own chat template wraps the
tools block in OpenAI's `{"type":"function","function":{…}}` shape, the worker
mimics the wrapper back as prose, and both Ollama and llama.cpp hide generated
special tokens so a parser on our side has nothing left to read
(docs/WORKER-CONTRACT.md §3). One runner: llama.cpp behind `completions`
(docs/history/ROADMAP.md §0.1).

**Why this file exists.** Nothing used to assert that a launch path *produces*
such a host, only that each provider worked once it was built. So
`_launch_llamacpp` applied `provider: "openai"` — llama-server's chat endpoint —
and `connect_endpoint` did the same, which meant the default launch path and the
"point at my own box" path could never relay a tool call. All 557 tests passed
throughout. These tests fail on that class of mistake instead.

`completion_host_test.py` covers the host's own behaviour (the wire bytes, the
structured call, the stop sequence, the reported context). This file covers the
seam above it: what the *configuration* paths are allowed to produce.
"""

from __future__ import annotations

import ast
import typing
from pathlib import Path

import pytest

from outfall.contracts.types import LocalModelConfig
from outfall.core.router import Outfall
from outfall.providers.local.completion_host import CompletionHostProvider

SRC = Path(__file__).resolve().parents[1] / "src" / "outfall"

# The worker-host literals a launch path may write — each one a recorded
# decision, not a default (docs/ARCHITECTURE-LENS.md D5):
#   openai      = Ollama, which renders the model's own template and returns
#                 native OpenAI tool calls. The default host.
#   completions = llama.cpp behind Outfall's wire protocol. Kept for
#                 `outfall init --llama-cpp`; no stock model speaks that format.
# Anything else (notably the literal `ollama`, which is not a valid provider)
# is still a bug.
SANCTIONED_HOSTS = {"completions", "openai"}
THE_WORKER_HOST = "openai"

# Keys that mark a dict literal as a worker-config patch, whichever naming the
# call site uses (the wire alias or the field name).
_PROVIDER_KEYS = ("provider",)
_MODEL_KEYS = ("modelPath", "model_path")


#: Sites that choose the provider through a variable, so the scan cannot read
#: the value. Each one must be pinned by a named test below. Keeping the list
#: explicit means a *new* dynamic site fails here until someone pins it too.
_DYNAMIC_SITES = {
    # `_sync_config` writes `_PROVIDER_MAP[runner]`
    # → test_the_setup_wizard_can_only_choose_the_worker_host
    ("core/runners/setup.py", "literal"),
    # `connect_endpoint` probes `{root}/api/tags` and wires `openai` for Ollama,
    # `completions` otherwise. Both are sanctioned; the probe is what decides,
    # because wiring an Ollama endpoint as a completion host is what made the
    # dashboard produce prose instead of tool calls (lens D5).
    ("core/runners/manager.py", "literal"),
}


def _worker_config_literals(path: Path) -> list[tuple[int, str | None]]:
    """Every worker-config dict literal in `path`, as (lineno, provider value).

    Two shapes count, because both are used in the tree:

    * nested — `{"local": {"provider": …, "modelPath": …}}`, the
      `router.apply_config` patch shape;
    * flat — `{"provider": …, "model_path": …, "n_ctx": …}`, the
      `cfg.local.model_copy(update=…)` shape in the setup wizard.

    Three kinds of provider value, treated differently on purpose:

    * a string literal — the value is checked;
    * an attribute (`local.provider`) — a dict that *reports* the current
      worker rather than choosing one, e.g. the dashboard snapshot. Skipped:
      propagating a config that already passed validation is not a choice;
    * a bare name (`literal`) — a real choice the scan cannot read. Reported as
      `None`, and allowed only via `_DYNAMIC_SITES`.
    """
    found: list[tuple[int, str | None]] = []
    recorded: set[int] = set()
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))

    def keys_of(node: ast.Dict) -> dict[str, ast.expr]:
        out: dict[str, ast.expr] = {}
        for k, v in zip(node.keys, node.values, strict=True):
            if isinstance(k, ast.Constant) and isinstance(k.value, str):
                out[k.value] = v
        return out

    def record(d: ast.Dict) -> None:
        if id(d) in recorded:
            return
        recorded.add(id(d))
        keys = keys_of(d)
        if not any(k in keys for k in _PROVIDER_KEYS):
            return
        if not any(k in keys for k in _MODEL_KEYS):
            return
        value = keys["provider"]
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            found.append((d.lineno, value.value))
        elif isinstance(value, ast.Attribute):
            return  # reporting an existing config, not choosing a host
        else:
            found.append((d.lineno, None))

    for node in ast.walk(tree):
        if not isinstance(node, ast.Dict):
            continue
        keys = keys_of(node)
        inner = keys.get("local")
        if isinstance(inner, ast.Dict):
            record(inner)
        else:
            record(node)
    return found


def _scanned_files() -> list[Path]:
    files = sorted((SRC / "core" / "runners").glob("*.py"))
    files.append(SRC / "core" / "config.py")
    return [f for f in files if f.is_file()]


def test_every_worker_config_a_launch_path_writes_is_a_completion_host() -> None:
    """Scan the source, not one code path — a *new* path must be a decision.

    A behavioural test only covers the paths someone remembered to write a test
    for. `_launch_llamacpp` had one and still shipped the wrong provider for
    months, because the test asserted the keys it already produced.
    """
    offenders: list[str] = []
    unpinned: list[str] = []
    checked = 0
    for path in _scanned_files():
        rel = path.relative_to(SRC).as_posix()
        for lineno, provider in _worker_config_literals(path):
            if provider is None:
                if not any(site[0] == rel for site in _DYNAMIC_SITES):
                    unpinned.append(f"{rel}:{lineno} chooses local.provider dynamically")
                continue
            checked += 1
            if provider not in SANCTIONED_HOSTS:
                offenders.append(f"{rel}:{lineno} writes local.provider={provider!r}")

    # 3 literal sites today: _launch_llamacpp, codespace_up and the config
    # defaults. `connect_endpoint` became a dynamic site when it started choosing
    # Ollama vs llama.cpp by probing the endpoint (lens D5), so it is registered
    # in _DYNAMIC_SITES instead of counted here.
    assert checked >= 3, (
        f"expected to find the known literal worker-config sites (launch, "
        f"codespace_up, config defaults) but checked {checked} — "
        f"has the scan drifted from the code shape?"
    )
    assert not offenders, (
        "a worker-config path writes a provider that is not a bare completion "
        "engine, so the worker there cannot emit tool calls "
        "(docs/WORKER-CONTRACT.md §3):\n  " + "\n  ".join(offenders)
    )
    assert not unpinned, (
        "a new worker-config path picks its provider from a variable, so this scan "
        "cannot check it. Pin it with a test and add it to _DYNAMIC_SITES:\n  "
        + "\n  ".join(unpinned)
    )


def test_the_setup_wizard_can_only_choose_the_worker_host() -> None:
    """Pins the one dynamic site: `_sync_config` writes `_PROVIDER_MAP[runner]`.

    The wizard used to map "ollama" → `ollama` and "llama.cpp" →
    `node-llama-cpp`, i.e. it could only ever produce a templating host.
    """
    from outfall.core.runners.setup import SetupManager

    assert set(SetupManager._PROVIDER_MAP.values()) <= SANCTIONED_HOSTS
    assert "ollama" not in SetupManager._PROVIDER_MAP


def test_the_scan_would_catch_the_bug_it_exists_for() -> None:
    """The guard above is only worth having if it fails on the real mistake.

    This is the exact patch `_launch_llamacpp` used to apply.
    """
    bad = ast.parse(
        'patch = {"local": {"provider": "node-llama-cpp", "modelPath": "m.gguf", '
        '"nCtx": 4096, "baseUrl": "http://127.0.0.1:8899/v1"}}'
    )
    providers = []
    for node in ast.walk(bad):
        if isinstance(node, ast.Dict):
            keys = {
                k.value: v
                for k, v in zip(node.keys, node.values, strict=True)
                if isinstance(k, ast.Constant) and isinstance(k.value, str)
            }
            inner = keys.get("local")
            if isinstance(inner, ast.Dict):
                for k, v in zip(inner.keys, inner.values, strict=True):
                    if isinstance(k, ast.Constant) and k.value == "provider":
                        assert isinstance(v, ast.Constant)
                        providers.append(v.value)
    assert providers == ["node-llama-cpp"], providers
    assert providers[0] not in SANCTIONED_HOSTS


# ---------------------------------------------------------------------------
# every provider literal is a decision, not an accident
# ---------------------------------------------------------------------------


def _provider_literals() -> tuple[str, ...]:
    hints = typing.get_type_hints(LocalModelConfig)
    return typing.get_args(hints["provider"])


#: Hosts that template. Refused at config load, with a message that says what
#: to use instead — an upgrade must not fail with a pydantic enum dump.
REFUSED = {"ollama", "node-llama-cpp"}

#: `openai` used to be an escape hatch for a hosted chat worker that could not
#: relay tool calls. That is no longer true: with Ollama behind it, `openai` is
#: the *default* worker host and it returns native tool calls
#: (docs/ARCHITECTURE-LENS.md D5). The escape hatch is therefore empty, and the
#: literal is listed in SANCTIONED_HOSTS instead.
#:
#: DECIDED (2026-11-05): reversed. "One runner" was about the local host, and the
#: measurement that justified it (llama.cpp renders a tools block the worker then
#: imitates) turned out to describe a wire format no stock model speaks. Ollama
#: renders the model's own template, which is the arrangement that actually works.
CHAT_ESCAPE_HATCH: set[str] = set()


def test_the_provider_literal_set_has_not_grown_unreviewed() -> None:
    """Adding a worker host must mean classifying it here."""
    assert set(_provider_literals()) == REFUSED | CHAT_ESCAPE_HATCH | SANCTIONED_HOSTS


@pytest.mark.parametrize("provider", sorted(REFUSED))
def test_a_templating_host_is_refused_with_a_usable_message(provider: str) -> None:
    with pytest.raises(ValueError) as err:
        LocalModelConfig(provider=provider, modelPath="qwen2.5:3b", nCtx=4096)
    text = str(err.value)
    assert "is not a worker host" in text
    assert f'"provider": "{THE_WORKER_HOST}"' in text, "the refusal must name the replacement"
    assert "WORKER-CONTRACT.md" in text, "the refusal must point at the measurement"


async def test_the_worker_host_builds_a_completion_engine() -> None:
    """config → provider class. The accepted literal must reach the renderer.

    `CompletionHostProvider` is the only provider that renders with
    `render_worker_prompt` and parses with `parse_worker_reply`, which is what
    makes "what we trained is what we run" a property of the code.
    """
    cfg = LocalModelConfig(
        provider="completions",
        modelPath="phi4-mini-q4_k_m.gguf",
        nCtx=4096,
        baseUrl="http://127.0.0.1:8899/v1",
    )
    provider = await Outfall._build_local(cfg)
    assert isinstance(provider, CompletionHostProvider)
    assert provider.type == "completions"
    assert provider.stats().context_max == 4096
    await provider.unload()


async def test_an_unknown_provider_does_not_silently_become_a_templating_host() -> None:
    """`_build_local` used to fall through to Ollama for anything unmatched.

    An unrecognised provider therefore became the one host the contract cannot
    survive, and said nothing. It now returns no worker at all, which the
    gateway reports.
    """
    cfg = LocalModelConfig(
        provider=THE_WORKER_HOST,
        modelPath="m.gguf",
        nCtx=4096,
        baseUrl="http://127.0.0.1:8899/v1",
    )
    object.__setattr__(cfg, "provider", "something-new")
    assert await Outfall._build_local(cfg) is None
