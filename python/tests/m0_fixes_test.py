"""Regression tests for the still-relevant M0 fixes (num_ctx, hardware advisory,
delegate parsing, hermetic init).

The tool-protocol sections that used to live here were removed with the
hand-rolled harness: the router no longer parses `TOOL ...` lines out of model
text. `tests/router_tools_test.py` pins that model text can no longer execute
anything.
"""

from __future__ import annotations

import asyncio
import json

import httpx

from outfall.core.runners.hardware import HardwareProbe, advise, estimate_cpu_tps
from outfall.providers.local.base import GenerateOptions
from outfall.providers.local.ollama import OllamaProvider

# ---------------------------------------------------------------------------
# 5. num_ctx reaches the ollama runtime
# ---------------------------------------------------------------------------


def _mock_ollama(captured: dict, n_ctx: int = 8192) -> OllamaProvider:
    """Provider wired to a mock transport, without touching the network in load()."""

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "message": {"role": "assistant", "content": "ok"},
                "eval_count": 1,
                "prompt_eval_count": 1,
            },
        )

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


def test_delegate_signal_is_case_insensitive():
    """A model that means to escalate writes `Delegate:`, not always `DELEGATE`.

    Observed on qwen2.5:3b over /api/chat: the worker produced
    "Delegate: I need to contact someone…", the uppercase-only regexes missed it,
    and the control syntax leaked to the user as prose instead of routing.
    """
    from outfall.core.decision import (
        extract_delegate_reason,
        has_delegate_signal,
        strip_control_tokens,
    )

    for spelling in ("DELEGATE x", "Delegate x", "delegate x", "DeLeGaTe: x", "  delegate:  x"):
        assert has_delegate_signal(spelling), spelling
        assert extract_delegate_reason(spelling) == "x", spelling

    for bare in ("DELEGATE", "Delegate:", "delegate", "  DELEGATE  "):
        assert has_delegate_signal(bare), bare
        # The signal fires, but there is no brief: an empty reason makes the
        # router fall back to forwarding the conversation. See the note on
        # `extract_delegate_reason` — returning a placeholder string here made
        # that string the outbound payload.
        assert extract_delegate_reason(bare) == "", bare

    # And it must be stripped, never shown to the user as prose.
    assert strip_control_tokens("Delegate: needs help") == ""
    assert strip_control_tokens("thinking\nDelegate: ok") == "thinking"

    # Ordinary prose mentioning the word must not trigger delegation.
    assert not has_delegate_signal("I will delegate this to the team later.")
    assert not has_delegate_signal("Use delegate when stuck.")


def test_bare_delegate_is_a_signal():
    from outfall.core.decision import has_delegate_signal

    assert has_delegate_signal("DELEGATE")
    assert has_delegate_signal("DELEGATE:")
    assert has_delegate_signal("  DELEGATE  ")


def test_bare_delegate_is_stripped():
    from outfall.core.decision import strip_control_tokens

    assert strip_control_tokens("DELEGATE") == ""
    assert strip_control_tokens("DELEGATE:") == ""


def test_bare_delegate_yields_no_brief():
    """A bare DELEGATE authors nothing, so it must not invent a reason.

    This used to return "worker requested delegation without a reason", and that
    string became the outbound payload verbatim — the frontier model received it
    as the entire task. An untrained worker emits a bare DELEGATE often (measured
    on qwen2.5:1.5b), so this was easy to hit and hard to spot, because the
    placeholder reads like a reasonable explanation in the logs.
    """
    from outfall.core.decision import extract_delegate_reason, has_delegate_signal

    assert has_delegate_signal("DELEGATE"), "the signal itself must still fire"
    assert extract_delegate_reason("DELEGATE") == ""


def test_json_wrapped_reason_is_unwrapped():
    from outfall.core.decision import extract_delegate_reason

    got = extract_delegate_reason('DELEGATE {"reason": "needs a schema review"}')
    assert got == "needs a schema review"


def test_plain_reason_is_untouched():
    from outfall.core.decision import extract_delegate_reason

    assert extract_delegate_reason("DELEGATE too complex") == "too complex"


def test_ordinary_answer_is_not_a_delegate_signal():
    from outfall.core.decision import has_delegate_signal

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

    from outfall.core.router import Outfall, RouterDeps

    async def run() -> None:
        router = await Outfall.init(_cfg(tmp_path), RouterDeps())
        assert router.local is None
        await router.stop()

    asyncio.run(run())


def test_auto_load_local_false_skips_the_worker(tmp_path):
    import asyncio

    from outfall.core.router import Outfall

    async def run() -> None:
        router = await Outfall.init(_cfg(tmp_path), auto_load_local=False)
        assert router.local is None
        await router.stop()

    asyncio.run(run())


def test_auto_load_local_defaults_true_without_deps(tmp_path, monkeypatch):
    import asyncio

    from outfall.core import router as router_mod
    from outfall.core.router import Outfall
    from tests.helpers import FakeLocal

    sentinel = FakeLocal(["built"])

    async def fake_build(_cfg):
        return sentinel

    monkeypatch.setattr(Outfall, "_build_local", staticmethod(fake_build))

    async def run() -> None:
        router = await Outfall.init(_cfg(tmp_path))
        assert router.local is sentinel
        await router.stop()

    assert router_mod is not None
    asyncio.run(run())
