"""`outfall connect pi` — the provider block pi needs, merged into its file.

pi is a harness, not a dependency: these tests pin the block's shape (the
compat switches that keep pi's request inside the router's honoured surface)
and the merge/write behaviour (other providers survive, the file stays
owner-only, a broken file is never clobbered).
"""

from __future__ import annotations

import json
import stat

import pytest

from outfall.cli import connect


def _mode(path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def test_base_url_gets_v1_once() -> None:
    assert connect.normalise_base_url("http://127.0.0.1:8890") == "http://127.0.0.1:8890/v1"
    assert connect.normalise_base_url("http://127.0.0.1:8890/") == "http://127.0.0.1:8890/v1"
    assert connect.normalise_base_url("http://127.0.0.1:8890/v1") == "http://127.0.0.1:8890/v1"
    assert connect.normalise_base_url("http://127.0.0.1:8890/v1/") == "http://127.0.0.1:8890/v1"


def test_the_provider_block_enables_what_the_router_honours_and_disables_the_rest() -> None:
    block = connect.provider_block(
        base_url="http://127.0.0.1:8890",
        api_key="k",
        context_window=4096,
        max_tokens=1024,
    )
    assert block["api"] == "openai-completions"
    assert block["baseUrl"] == "http://127.0.0.1:8890/v1"
    assert block["authHeader"] is True
    # developer → system and include_usage are honoured; store:true,
    # reasoning_effort and any other stream_options key are not.
    assert block["compat"] == {
        "supportsStore": False,
        "supportsDeveloperRole": True,
        "supportsReasoningEffort": False,
        "supportsUsageInStreaming": True,
        "maxTokensField": "max_tokens",
        "supportsFinishReason": True,
    }
    model = block["models"][0]
    assert model["id"] == "router"
    # pi clamps max_tokens to contextWindow - prompt - safety, so the window
    # carries headroom; the router still enforces the worker's real nCtx.
    assert model["contextWindow"] == connect.pi_window_for(4096) == connect.PI_MIN_WINDOW
    assert model["maxTokens"] == 1024
    assert model["input"] == ["text"]


def test_the_window_leaves_room_for_pis_safety_reserve_and_the_answer() -> None:
    """pi reserves 4096 for safety, then clamps the output request to the rest.

    A window of exactly `nCtx` made pi ask for **1** output token on a task near
    the worker's limit, and the router carries that cap to the remote — so the
    specialist answered in one token. The headroom must therefore cover pi's
    reserve plus the output budget we advertise, or the clamp eats the answer.
    """
    pi_safety = 4096  # CONTEXT_SAFETY_TOKENS in pi-ai/api/simple-options.js
    block = connect.provider_block(
        base_url="http://127.0.0.1:8890",
        api_key="k",
        context_window=4096,
        max_tokens=4096,
    )
    model = block["models"][0]
    # Worst case: the prompt fills the worker's whole window.
    available = model["contextWindow"] - 4096 - pi_safety
    assert available >= model["maxTokens"]


def test_the_window_is_large_enough_for_pis_own_project_prompt() -> None:
    """A project prompt is part of pi's budget even though Outfall drops it.

    pi sends the project's AGENTS.md/CLAUDE.md plus tool schemas in its system
    prompt. Outfall keeps a bounded excerpt of it as caller context, but pi still
    clamps `max_tokens` to 1 against a 12K window. The advertised window must
    leave real room for that prompt and the answer.
    """
    window = connect.pi_window_for(4096)
    # pi reserve (4096) + the answer we advertise (4096) still leaves 20K for
    # pi's own project context; below this a real AGENTS.md can clamp to one.
    assert window - 8192 >= 20_000


def test_the_pi_window_can_be_overridden() -> None:
    block = connect.provider_block(
        base_url="http://127.0.0.1:8890",
        api_key="k",
        context_window=4096,
        max_tokens=1024,
        pi_window=16384,
    )
    assert block["models"][0]["contextWindow"] == 16384


def test_the_key_can_be_an_environment_reference() -> None:
    block = connect.provider_block(
        base_url="http://h:1",
        api_key_env="OUTFALL_API_KEY",
        context_window=4096,
        max_tokens=1024,
    )
    assert block["apiKey"] == "$OUTFALL_API_KEY"


def test_a_block_needs_a_key_and_a_model() -> None:
    with pytest.raises(connect.PiConfigError):
        connect.provider_block(base_url="http://h:1", context_window=4096, max_tokens=1024)
    with pytest.raises(connect.PiConfigError):
        connect.provider_block(
            base_url="http://h:1", api_key="k", models=(), context_window=4096, max_tokens=1024
        )


def test_merging_keeps_every_other_provider_and_top_level_key() -> None:
    existing = {
        "$schema": "https://pi.dev/schemas/models.schema.json",
        "settings": {"theme": "dark"},
        "providers": {
            "openai": {"baseUrl": "https://api.openai.com/v1"},
            "outfall": {"baseUrl": "http://stale/v1", "models": []},
        },
    }
    block = connect.provider_block(
        base_url="http://127.0.0.1:8890", api_key="k", context_window=4096, max_tokens=1024
    )
    merged = connect.merge_models(existing, block)
    assert merged["settings"] == {"theme": "dark"}
    assert merged["providers"]["openai"] == {"baseUrl": "https://api.openai.com/v1"}
    assert merged["providers"]["outfall"]["baseUrl"] == "http://127.0.0.1:8890/v1"
    # The input document is not mutated.
    assert existing["providers"]["outfall"]["baseUrl"] == "http://stale/v1"


def test_a_providers_value_that_is_not_an_object_is_refused() -> None:
    with pytest.raises(connect.PiConfigError):
        connect.merge_models({"providers": []}, {"baseUrl": "http://h/v1"})


def test_a_broken_file_is_refused_not_overwritten(tmp_path) -> None:
    path = tmp_path / "models.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(connect.PiConfigError):
        connect.read_models(path)
    assert path.read_text(encoding="utf-8") == "{not json"


def test_write_is_owner_only_and_leaves_a_backup(tmp_path) -> None:
    path = tmp_path / "models.json"
    path.write_text('{"providers": {}}', encoding="utf-8")
    path.chmod(0o644)

    backup = connect.write_models(path, {"providers": {"outfall": {}}})

    assert backup is not None and backup.exists()
    assert _mode(path) == 0o600
    assert _mode(backup) == 0o600
    assert json.loads(path.read_text(encoding="utf-8"))["providers"] == {"outfall": {}}
    assert json.loads(backup.read_text(encoding="utf-8")) == {"providers": {}}


def test_the_agent_dir_honours_pis_env_override(monkeypatch, tmp_path) -> None:
    monkeypatch.setenv(connect.PI_AGENT_DIR_ENV, str(tmp_path))
    assert connect.pi_models_path() == tmp_path / "models.json"


async def test_connect_pi_writes_a_callable_provider(tmp_path, capsys) -> None:
    path = tmp_path / "models.json"
    await connect.main(
        [
            "pi",
            "--url",
            "http://127.0.0.1:8890",
            "--api-key",
            "secret-key",
            "--model",
            "router",
            "--model",
            "local",
            "--pi-config",
            str(path),
            "--context",
            "4096",
        ]
    )
    document = json.loads(path.read_text(encoding="utf-8"))
    provider = document["providers"]["outfall"]
    assert provider["apiKey"] == "secret-key"
    assert [m["id"] for m in provider["models"]] == ["router", "local"]
    assert provider["models"][0]["maxTokens"] == 4096
    assert _mode(path) == 0o600
    out = capsys.readouterr().out
    assert "provider:   outfall" in out
    assert "next:       pi --provider outfall --model router" in out


async def test_connect_pi_defaults_to_router_local_guide(tmp_path) -> None:
    path = tmp_path / "models.json"
    await connect.main(
        ["pi", "--api-key", "k", "--pi-config", str(path), "--context", "4096"]
    )
    document = json.loads(path.read_text(encoding="utf-8"))
    provider = document["providers"]["outfall"]
    assert [m["id"] for m in provider["models"]] == ["router", "local", "guide"]
    assert provider["models"][2]["name"] == "Outfall guide (frontier consult)"


async def test_rerunning_without_url_keeps_the_existing_base_url(tmp_path, capsys) -> None:
    """A tunnel setup must survive a plain rerun.

    `connect pi` is the command people run again after a worker change; if it
    silently reset the provider to localhost, Pi would stop reaching the
    gateway with no error anywhere.
    """
    path = tmp_path / "models.json"
    path.write_text(
        json.dumps(
            {
                "providers": {
                    "outfall": {
                        "baseUrl": "https://tunnel.example/v1",
                        "apiKey": "old",
                        "models": [],
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    await connect.main(["pi", "--api-key", "k", "--pi-config", str(path), "--context", "4096"])

    provider = json.loads(path.read_text(encoding="utf-8"))["providers"]["outfall"]
    assert provider["baseUrl"] == "https://tunnel.example/v1"
    assert "kept; pass --url to change" in capsys.readouterr().out

    await connect.main(
        ["pi", "--url", "http://127.0.0.1:9000", "--api-key", "k", "--pi-config", str(path), "--context", "4096"]
    )
    provider = json.loads(path.read_text(encoding="utf-8"))["providers"]["outfall"]
    assert provider["baseUrl"] == "http://127.0.0.1:9000/v1"


async def test_connect_pi_print_writes_nothing(tmp_path, capsys) -> None:
    path = tmp_path / "models.json"
    await connect.main(
        ["pi", "--api-key", "k", "--pi-config", str(path), "--print"]
    )
    assert not path.exists()
    printed = json.loads(capsys.readouterr().out)
    assert printed["providers"]["outfall"]["baseUrl"] == "http://127.0.0.1:8787/v1"


async def test_an_unknown_harness_is_a_usage_error(capsys) -> None:
    with pytest.raises(SystemExit) as err:
        await connect.main(["claude-code", "--api-key", "k"])
    assert err.value.code == 2
    assert "supported: pi" in capsys.readouterr().err
