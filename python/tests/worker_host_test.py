"""The Worker tab's host endpoint — what the dashboard needs to be useful.

Before this, the tab listed GGUF files and launched llama.cpp. On the default
host (Ollama) that list is empty, so a user with a working worker had nothing to
click — the onboarding gap in `docs/USER-JOURNEY.md` §3.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import httpx
import pytest
import respx

from outfall.contracts.types import LocalModelConfig
from outfall.gateway.runners_api import handle_worker_host


def _gw(local: LocalModelConfig) -> SimpleNamespace:
    router = SimpleNamespace(config=SimpleNamespace(local=local))
    llamacpp = SimpleNamespace(list_models=lambda: [{"id": "w.gguf"}])
    return SimpleNamespace(router=router, runners=SimpleNamespace(llamacpp=llamacpp))


@pytest.mark.asyncio
async def test_an_ollama_host_lists_its_models() -> None:
    local = LocalModelConfig(
        provider="openai", modelPath="qwen3:4b", nCtx=16384, baseUrl="http://127.0.0.1:11434/v1"
    )
    with respx.mock:
        respx.get("http://127.0.0.1:11434/api/tags").mock(
            return_value=httpx.Response(
                200,
                json={"models": [{"name": "qwen3:4b"}, {"name": "phi4-mini:latest"}]},
            )
        )
        res = await handle_worker_host(_gw(local))
    body = json.loads(res.body)
    assert body["host"] == "ollama"
    assert body["current"] == "qwen3:4b"
    assert body["models"] == ["qwen3:4b", "phi4-mini:latest"]
    assert body["switchable"] is True


@pytest.mark.asyncio
async def test_an_unreachable_host_lists_nothing_rather_than_failing() -> None:
    local = LocalModelConfig(
        provider="openai", modelPath="qwen3:4b", nCtx=16384, baseUrl="http://127.0.0.1:11434/v1"
    )
    with respx.mock:
        respx.get("http://127.0.0.1:11434/api/tags").mock(side_effect=httpx.ConnectError("down"))
        respx.get("http://127.0.0.1:11434/v1/models").mock(side_effect=httpx.ConnectError("down"))
        respx.get("http://127.0.0.1:11434/version").mock(side_effect=httpx.ConnectError("down"))
        res = await handle_worker_host(_gw(local))
    body = json.loads(res.body)
    assert body["models"] == []
    assert body["host"] == "openai"
    assert body["switchable"] is False


@pytest.mark.asyncio
async def test_a_vllm_host_lists_its_served_model_and_is_not_switchable() -> None:
    model = "Qwen/Qwen3-Coder-30B-A3B-Instruct-FP8"
    local = LocalModelConfig(
        provider="openai",
        modelPath=model,
        nCtx=262144,
        baseUrl="http://127.0.0.1:8000/v1",
        apiKey="wk-test.ws-secret",
    )
    with respx.mock:
        respx.get("http://127.0.0.1:8000/api/tags").mock(return_value=httpx.Response(404))
        models_route = respx.get("http://127.0.0.1:8000/v1/models").mock(
            return_value=httpx.Response(200, json={"data": [{"id": model}]})
        )
        respx.get("http://127.0.0.1:8000/version").mock(
            return_value=httpx.Response(200, json={"version": "0.35.0"})
        )
        res = await handle_worker_host(_gw(local))
    body = json.loads(res.body)
    assert body["host"] == "vllm"
    assert body["models"] == [model]
    assert body["switchable"] is False
    assert models_route.calls.last.request.headers["authorization"] == "Bearer wk-test.ws-secret"


@pytest.mark.asyncio
async def test_a_completions_host_reports_its_gguf_models_and_is_not_switchable() -> None:
    local = LocalModelConfig(
        provider="completions", modelPath="w.gguf", nCtx=4096, baseUrl="http://127.0.0.1:8899/v1"
    )
    res = await handle_worker_host(_gw(local))
    body = json.loads(res.body)
    assert body["host"] == "llama.cpp"
    assert body["models"] == ["w.gguf"]
    assert body["switchable"] is False


@pytest.mark.asyncio
async def test_the_connect_endpoint_prints_this_gateways_port_and_key(tmp_path) -> None:  # noqa: ANN001
    """`docs/USER-JOURNEY.md` §4: connecting a harness is a command.

    The dashboard knows the real port and key; asking a person to assemble the
    line themselves is the onboarding gap this closes.
    """
    from outfall.core.router import Outfall, RouterDeps
    from outfall.gateway.gateway import LlmGateway

    from .helpers import FakeLocal

    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"privacy": {"enabled": True}}))
    router = await Outfall.init(str(cfg), RouterDeps(local=FakeLocal(["ok"])))
    gw = LlmGateway(router, port=0, auth_token="test-token")
    await gw.start()
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            res = await client.get(
                f"{gw.url}/api/connect", headers={"Authorization": "Bearer test-token"}
            )
        body = res.json()
        assert body["apiKey"] == "test-token"
        assert body["baseUrl"].endswith("/v1")
        pi = next(h for h in body["harnesses"] if h["id"] == "pi")
        assert "outfall connect pi" in pi["setup"]
        assert gw.url in pi["setup"]
        assert "--model router" in pi["run"]
    finally:
        await gw.close()
        await router.stop()
