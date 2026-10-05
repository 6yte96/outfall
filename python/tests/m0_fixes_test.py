"""Regression tests for the M0 fixes (tool schemas, protocol tolerance, leaks,
num_ctx, hardware advisory)."""

from __future__ import annotations

import asyncio
import json

import httpx

from alone_router.core.runners.hardware import HardwareProbe, advise, estimate_cpu_tps
from alone_router.providers.local.base import GenerateOptions
from alone_router.providers.local.ollama import OllamaProvider
from alone_router.tools.protocol import (
    extract_tool_calls,
    normalise_tool_name,
    strip_tool_control_lines,
)
from alone_router.tools.registry import StandardToolRegistry, ToolRegistryOptions


def _registry() -> StandardToolRegistry:
    return StandardToolRegistry(
        ToolRegistryOptions(cwd="/tmp", allow_list=["file.read", "file.list", "shell.env"])
    )


# ---------------------------------------------------------------------------
# 1. worker prompt must carry tool argument schemas
# ---------------------------------------------------------------------------


def test_registry_exposes_descriptions_with_arg_schemas():
    descs = dict(_registry().descriptions())
    assert "file.read" in descs
    assert "path" in descs["file.read"]


def test_descriptions_cover_every_enabled_tool():
    reg = _registry()
    assert sorted(n for n, _ in reg.descriptions()) == sorted(reg.list())


# ---------------------------------------------------------------------------
# 3. tolerant TOOL parsing
# ---------------------------------------------------------------------------


def test_attached_json_args_are_parsed():
    calls = extract_tool_calls('TOOL file.read{"path":"README.md"}')
    assert len(calls) == 1
    assert calls[0].name == "file.read"
    assert calls[0].args == {"path": "README.md"}


def test_spaced_json_args_still_parsed():
    calls = extract_tool_calls('TOOL file.read {"path": "README.md"}')
    assert len(calls) == 1
    assert calls[0].args == {"path": "README.md"}


def test_doubled_tool_prefix_is_normalised():
    calls = extract_tool_calls('TOOL TOOL.file.read{"path":"a"}')
    assert len(calls) == 1
    assert calls[0].name == "file.read"


def test_normalise_tool_name_strips_repeated_prefix():
    assert normalise_tool_name("TOOL.TOOL.file.read") == "file.read"


def test_plain_prose_is_not_parsed_as_a_tool_call():
    assert extract_tool_calls("The TOOL is broken, use ls instead.") == []


# ---------------------------------------------------------------------------
# 4. malformed control lines never reach the user
# ---------------------------------------------------------------------------


def test_malformed_tool_line_is_stripped():
    text = 'TOOL TOOL.file.read{"filename":"main"}'
    assert strip_tool_control_lines(text) == ""


def test_attached_json_tool_line_is_stripped():
    assert strip_tool_control_lines('TOOL file.read{"filename":"main"}') == ""


def test_valid_tool_line_is_stripped():
    assert strip_tool_control_lines('TOOL file.read {"path":"a"}') == ""


def test_prose_around_a_tool_line_survives():
    out = strip_tool_control_lines('I will read it.\nTOOL file.read{"filename":"main"}\nDone.')
    assert "TOOL" not in out
    assert "I will read it." in out
    assert "Done." in out


def test_prose_mentioning_tool_is_preserved():
    text = "The TOOL command failed because the path was wrong."
    assert strip_tool_control_lines(text) == text


def test_empty_text_is_safe():
    assert strip_tool_control_lines("") == ""


# ---------------------------------------------------------------------------
# 5. num_ctx reaches the ollama runtime
# ---------------------------------------------------------------------------


def _mock_ollama(captured: dict, n_ctx: int = 8192) -> OllamaProvider:
    """Provider wired to a mock transport, without touching the network in load()."""

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(request.content))
        return httpx.Response(200, json={"response": "ok", "eval_count": 1, "prompt_eval_count": 1})

    provider = OllamaProvider()
    provider.model_id = "qwen2.5:3b"
    provider._loaded = True
    provider._context_max = n_ctx
    provider._client = httpx.AsyncClient(
        base_url="http://mock", transport=httpx.MockTransport(handler)
    )
    return provider


def test_ollama_request_includes_num_ctx():
    captured: dict = {}

    async def run() -> None:
        provider = _mock_ollama(captured, n_ctx=8192)
        await provider.generate([{"role": "user", "content": "hi"}], GenerateOptions(max_tokens=32))
        await provider.aclose()

    asyncio.run(run())
    assert captured["options"]["num_ctx"] == 8192


def test_ollama_drops_empty_stop_sequences():
    captured: dict = {}

    async def run() -> None:
        provider = _mock_ollama(captured)
        await provider.generate([{"role": "user", "content": "hi"}], GenerateOptions(stop=[""]))
        await provider.aclose()

    asyncio.run(run())
    assert "stop" not in captured["options"]


def test_ollama_keeps_real_stop_sequences():
    captured: dict = {}
    marker = chr(60) + "|im_end|" + chr(62)

    async def run() -> None:
        provider = _mock_ollama(captured)
        await provider.generate([{"role": "user", "content": "hi"}], GenerateOptions(stop=[marker]))
        await provider.aclose()

    asyncio.run(run())
    assert captured["options"]["stop"] == [marker]


# ---------------------------------------------------------------------------
# 6. hardware viability advisory
# ---------------------------------------------------------------------------


def test_parses_parameter_counts():
    assert estimate_cpu_tps("qwen2.5:7b", HardwareProbe(cpu_cores=4)) == 2.24
    assert estimate_cpu_tps("qwen2.5:0.5b", HardwareProbe(cpu_cores=4)) is not None


def test_unknown_model_has_no_estimate():
    assert estimate_cpu_tps("some-custom-model", HardwareProbe(cpu_cores=4)) is None


def test_no_gpu_produces_a_cpu_warning():
    out = advise(HardwareProbe(gpu=False, cpu_cores=8, mem_gb=32.0), "qwen2.5:3b")
    assert out["warnings"]
    assert any("No GPU" in w for w in out["warnings"])


def test_thin_cpu_gets_the_severe_warning():
    out = advise(HardwareProbe(gpu=False, cpu_cores=2, mem_gb=8.0), "qwen2.5:3b")
    assert any("minutes per turn" in w for w in out["warnings"])


def test_small_ram_large_model_warns():
    out = advise(HardwareProbe(gpu=False, cpu_cores=4, mem_gb=4.0), "qwen2.5:14b")
    assert any("swapping" in w for w in out["warnings"])


def test_gpu_machine_has_no_cpu_warning():
    out = advise(
        HardwareProbe(gpu=True, gpu_name="RTX 4090", gpu_memory_gb=24.0, cpu_cores=16, mem_gb=64.0),
        "qwen2.5:7b",
    )
    assert not any("No GPU" in w for w in out["warnings"])


def test_advisory_reports_estimate():
    out = advise(HardwareProbe(gpu=False, cpu_cores=4, mem_gb=16.0), "qwen2.5:3b")
    assert out["estimatedTokensPerSec"] is not None
    assert out["cpuCores"] == 4


# ---------------------------------------------------------------------------
# 7. bare DELEGATE + JSON-wrapped reasons
# ---------------------------------------------------------------------------


def test_bare_delegate_is_a_signal():
    from alone_router.core.decision import has_delegate_signal

    assert has_delegate_signal("DELEGATE")
    assert has_delegate_signal("DELEGATE:")
    assert has_delegate_signal("  DELEGATE  ")


def test_bare_delegate_is_stripped():
    from alone_router.core.decision import strip_control_tokens

    assert strip_control_tokens("DELEGATE") == ""
    assert strip_control_tokens("DELEGATE:") == ""


def test_bare_delegate_gets_a_default_reason():
    from alone_router.core.decision import extract_delegate_reason

    assert "without a reason" in extract_delegate_reason("DELEGATE")


def test_json_wrapped_reason_is_unwrapped():
    from alone_router.core.decision import extract_delegate_reason

    got = extract_delegate_reason('DELEGATE {"reason": "needs a schema review"}')
    assert got == "needs a schema review"


def test_plain_reason_is_untouched():
    from alone_router.core.decision import extract_delegate_reason

    assert extract_delegate_reason("DELEGATE too complex") == "too complex"


def test_ordinary_answer_is_not_a_delegate_signal():
    from alone_router.core.decision import has_delegate_signal

    assert not has_delegate_signal("The answer is Paris.")
    assert not has_delegate_signal("Use DELEGATE when you are stuck.")


# ---------------------------------------------------------------------------
# 8. the suite must not depend on a live Ollama
# ---------------------------------------------------------------------------


def _cfg(tmp_path, local: dict | None = None) -> str:
    import json

    payload = {
        "local": local if local is not None else {"provider": "ollama", "modelPath": "qwen2.5:3b"},
        "providers": [],
        "delegation": {
            "targets": [],
            "fallback": [],
            "defaults": {"maxCost": 0.1, "maxIterations": 3, "timeoutSec": 120},
        },
        "privacy": {"enabled": False, "mode": "redact"},
        "tools": {"cwd": str(tmp_path), "allowList": []},
        "legacyDelegation": False,
    }
    p = tmp_path / "config.json"
    p.write_text(json.dumps(payload))
    return str(p)


def test_explicit_deps_never_load_a_real_worker(tmp_path):
    """Passing RouterDeps means the caller owns the local provider.

    Regression guard: this used to build a live OllamaProvider, so the whole
    suite silently depended on whether a daemon happened to be running.
    """
    import asyncio

    from alone_router.core.router import AloneRouter, RouterDeps

    async def run() -> None:
        router = await AloneRouter.init(_cfg(tmp_path), RouterDeps())
        assert router.local is None
        await router.stop()

    asyncio.run(run())


def test_auto_load_local_false_skips_the_worker(tmp_path):
    import asyncio

    from alone_router.core.router import AloneRouter

    async def run() -> None:
        router = await AloneRouter.init(_cfg(tmp_path), auto_load_local=False)
        assert router.local is None
        await router.stop()

    asyncio.run(run())


def test_auto_load_local_defaults_true_without_deps(tmp_path, monkeypatch):
    import asyncio

    from alone_router.core import router as router_mod
    from alone_router.core.router import AloneRouter
    from tests.helpers import FakeLocal

    sentinel = FakeLocal(["built"])

    async def fake_build(_cfg):
        return sentinel

    monkeypatch.setattr(AloneRouter, "_build_local", staticmethod(fake_build))

    async def run() -> None:
        router = await AloneRouter.init(_cfg(tmp_path))
        assert router.local is sentinel
        await router.stop()

    assert router_mod is not None
    asyncio.run(run())
