"""vLLM runner tests — engine order, argv, binary detection, launch patch, snapshot."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
import respx

from outfall.core.runners.engines import ENGINES
from outfall.core.runners.manager import RunnerManager
from outfall.core.runners.vllm import VllmRunner, launch_arg_error, serve_command

MODEL = "Qwen/Qwen3-Coder-30B-A3B-Instruct-FP8"


def test_engine_order_is_vllm_then_llama_cpp() -> None:
    """llama.cpp is engine number two; vLLM is number one."""
    assert [(e.id, e.rank, e.provider, e.target) for e in ENGINES] == [
        ("vllm", 1, "openai", "server"),
        ("llama.cpp", 2, "completions", "laptop"),
    ]


def test_serve_command_defaults_and_options() -> None:
    full = serve_command(
        "/usr/bin/vllm",
        MODEL,
        port=8123,
        n_ctx=262144,
        tool_parser="qwen3_xml",
        kv_dtype="fp8",
        tensor_parallel=2,
    )
    assert full == [
        "/usr/bin/vllm",
        "serve",
        MODEL,
        "--host",
        "127.0.0.1",
        "--port",
        "8123",
        "--served-model-name",
        MODEL,
        "--max-model-len",
        "262144",
        "--enable-auto-tool-choice",
        "--tool-call-parser",
        "qwen3_xml",
        "--kv-cache-dtype",
        "fp8",
        "--tensor-parallel-size",
        "2",
    ]
    minimal = serve_command(
        "/usr/bin/vllm", MODEL, port=8124, n_ctx=32768, tool_parser=None, kv_dtype=None, tensor_parallel=1
    )
    assert "--enable-auto-tool-choice" not in minimal
    assert "--tool-call-parser" not in minimal
    assert "--kv-cache-dtype" not in minimal
    assert "--tensor-parallel-size" not in minimal
    assert minimal[-4:] == ["--served-model-name", MODEL, "--max-model-len", "32768"]


def test_launch_arg_error() -> None:
    assert launch_arg_error("", None, None, None)
    assert launch_arg_error("-oops", None, None, None)
    assert launch_arg_error("org/model", "bad parser!", None, None)
    assert launch_arg_error("org/model", None, "fp8!", None)
    assert launch_arg_error("org/model", None, None, 0)
    assert launch_arg_error("org/model", None, None, True)  # type: ignore[arg-type]
    assert launch_arg_error(MODEL, "qwen3_xml", "fp8", 2) is None
    assert launch_arg_error(MODEL, "", "", 1) is None


def test_vllm_binary_detection(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OUTFALL_VLLM_BIN", raising=False)
    monkeypatch.setattr("shutil.which", lambda name: None)
    assert VllmRunner().binary is None

    exe = tmp_path / "vllm"
    exe.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    exe.chmod(0o755)
    monkeypatch.setenv("OUTFALL_VLLM_BIN", str(exe))
    assert VllmRunner().binary == str(exe)

    monkeypatch.delenv("OUTFALL_VLLM_BIN", raising=False)
    monkeypatch.setattr("shutil.which", lambda name: "/opt/vllm/bin/vllm" if name == "vllm" else None)
    assert VllmRunner().binary == "/opt/vllm/bin/vllm"


def test_start_without_binary(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OUTFALL_VLLM_BIN", raising=False)
    monkeypatch.setattr("shutil.which", lambda name: None)
    runner = VllmRunner(binary_hint="/nonexistent/vllm", log_dir=str(tmp_path))
    assert runner.binary is None
    ok = asyncio.run(runner.start(MODEL, n_ctx=4096))
    assert ok is False
    assert runner.last_error is not None
    assert "OUTFALL_VLLM_BIN" in runner.last_error


def test_start_reports_the_log_when_the_process_exits(tmp_path) -> None:
    script = tmp_path / "fake-vllm"
    script.write_text('#!/bin/sh\necho "vllm boom" >&2\nexit 3\n', encoding="utf-8")
    script.chmod(0o755)
    runner = VllmRunner(binary_hint=str(script), log_dir=str(tmp_path / "logs"), startup_timeout=10)
    ok = asyncio.run(runner.start(MODEL, n_ctx=4096))
    assert ok is False
    assert runner.last_error is not None
    assert "vllm exited before it was ready (code 3)" in runner.last_error
    assert runner.log_path is not None
    assert "vllm boom" in "\n".join(runner.tail_log())


def test_probe_completion_requires_choices(tmp_path) -> None:
    async def run() -> None:
        runner = VllmRunner(log_dir=str(tmp_path))
        with respx.mock:
            respx.post("http://127.0.0.1:8123/v1/completions").mock(
                return_value=httpx.Response(200, json={"choices": [{"text": "1"}]})
            )
            assert await runner.probe_completion(8123) is None
        with respx.mock:
            respx.post("http://127.0.0.1:8123/v1/completions").mock(
                return_value=httpx.Response(200, json={"choices": []})
            )
            err = await runner.probe_completion(8123)
            assert err is not None and "no choices" in err
        await runner.aclose()

    asyncio.run(run())


class _Cfg:
    provider = "openai"
    model_path = "m"
    n_ctx = 8192
    n_gpu_layers = -1
    base_url = "http://127.0.0.1:11434/v1"


class _Router:
    local = None
    config = SimpleNamespace(local=_Cfg())


def test_snapshot_orders_vllm_first_and_llama_cpp_second(tmp_path) -> None:  # noqa: ANN001
    class _StubLlama:
        binary = None
        models_dir = str(tmp_path / "models")

        def running(self) -> bool:
            return False

        def server_url(self) -> str | None:
            return None

        def list_models(self) -> list:
            return []

        async def aclose(self) -> None:
            pass

    class _StubUnsloth:
        python = None

        def available(self) -> bool:
            return False

        async def available_async(self) -> bool:
            return False

        def install_hint(self) -> list:
            return []

    class _StubVllm:
        binary = None

        def running(self) -> bool:
            return False

        def server_url(self) -> str | None:
            return None

        async def aclose(self) -> None:
            pass

    m = RunnerManager(_Router())  # type: ignore[arg-type]
    m.llamacpp = _StubLlama()  # type: ignore[assignment]
    m.unsloth = _StubUnsloth()  # type: ignore[assignment]
    m.vllm = _StubVllm()  # type: ignore[assignment]

    async def run() -> None:
        snap = await m.snapshot_async()
        assert [r["id"] for r in snap["runners"]] == ["vllm", "llama.cpp", "unsloth"]
        assert [r.get("rank") for r in snap["runners"][:2]] == [1, 2]
        assert [r.get("target") for r in snap["runners"][:2]] == ["server", "laptop"]
        assert any("pip install vllm" in h for h in snap["runners"][0]["installHint"])
        await m.aclose()

    asyncio.run(run())


def test_launch_vllm_patches_an_openai_host(tmp_path) -> None:  # noqa: ANN001
    applied: list[dict] = []

    class StubRouter:
        local = None
        config = None

        async def apply_config(self, patch: dict) -> None:
            applied.append(patch)

    class _NoModels:
        def find_model(self, name: str) -> None:
            return None

    class FakeVllm:
        binary: str | None = "/usr/bin/vllm"
        last_error: str | None = None

        def __init__(self) -> None:
            self.called: dict[str, Any] | None = None

        @staticmethod
        def free_port() -> int:
            return 8123

        async def start(
            self,
            model: str,
            *,
            port: int,
            n_ctx: int,
            tool_parser: str | None,
            kv_dtype: str | None,
            tensor_parallel: int | None,
        ) -> bool:
            self.called = {
                "model": model,
                "port": port,
                "n_ctx": n_ctx,
                "tool_parser": tool_parser,
                "kv_dtype": kv_dtype,
                "tensor_parallel": tensor_parallel,
            }
            return True

        async def aclose(self) -> None:
            pass

    m = RunnerManager(StubRouter())  # type: ignore[arg-type]
    fake = FakeVllm()
    m.vllm = fake  # type: ignore[assignment]
    m.llamacpp = _NoModels()  # type: ignore[assignment]

    out = asyncio.run(m.launch(MODEL, "vllm", n_ctx=262144))
    assert out["ok"] is True
    assert out["runner"] == "vllm"
    assert out["endpoint"] == "http://127.0.0.1:8123/v1"
    assert fake.called == {
        "model": MODEL,
        "port": 8123,
        "n_ctx": 262144,
        "tool_parser": "qwen3_xml",
        "kv_dtype": None,
        "tensor_parallel": None,
    }
    assert applied == [
        {
            "local": {
                "provider": "openai",
                "modelPath": MODEL,
                "nCtx": 262144,
                "nGpuLayers": -1,
                "baseUrl": "http://127.0.0.1:8123/v1",
                "apiKey": None,
            }
        }
    ]


def test_launch_vllm_options_and_refusals() -> None:
    class StubRouter:
        local = None
        config = None

        async def apply_config(self, patch: dict) -> None:
            pass

    class _NoModels:
        def find_model(self, name: str) -> None:
            return None

    class FakeVllm:
        binary: str | None = "/usr/bin/vllm"
        last_error: str | None = None

        def __init__(self) -> None:
            self.called: dict[str, Any] | None = None

        @staticmethod
        def free_port() -> int:
            return 8125

        async def start(self, model: str, **kwargs: Any) -> bool:
            self.called = {"model": model, **kwargs}
            return True

    m = RunnerManager(StubRouter())  # type: ignore[arg-type]
    fake = FakeVllm()
    m.vllm = fake  # type: ignore[assignment]
    m.llamacpp = _NoModels()  # type: ignore[assignment]

    out = asyncio.run(
        m.launch("org/model", "vllm", n_ctx=4096, tool_parser="hermes", kv_dtype="fp8", tensor_parallel=2)
    )
    assert out["ok"] is True
    assert fake.called is not None
    assert fake.called["tool_parser"] == "hermes"
    assert fake.called["kv_dtype"] == "fp8"
    assert fake.called["tensor_parallel"] == 2

    gguf = asyncio.run(m.launch("x.gguf", "vllm", n_ctx=4096))
    assert gguf["ok"] is False and "GGUF model" in gguf["error"]
    bad = asyncio.run(m.launch("-oops", "vllm", n_ctx=4096))
    assert bad["ok"] is False and "must not start with '-'" in bad["error"]
    bad_parser = asyncio.run(m.launch("org/model", "vllm", n_ctx=4096, tool_parser="bad parser"))
    assert bad_parser["ok"] is False and "toolParser" in bad_parser["error"]

    fake.binary = None
    missing = asyncio.run(m.launch("org/model", "vllm", n_ctx=4096))
    assert missing["ok"] is False and "no vllm binary" in missing["error"]


def test_stop_stops_vllm_and_llamacpp() -> None:
    class _FakeRunner:
        def __init__(self) -> None:
            self.stopped = False

        def running(self) -> bool:
            return True

        async def stop(self) -> None:
            self.stopped = True

        async def aclose(self) -> None:
            pass

    m = RunnerManager(_Router())  # type: ignore[arg-type]
    vllm = _FakeRunner()
    llama = _FakeRunner()
    m.vllm = vllm  # type: ignore[assignment]
    m.llamacpp = llama  # type: ignore[assignment]

    out = asyncio.run(m.stop())
    assert out["ok"] is True and out["runnerStopped"] is True
    assert vllm.stopped and llama.stopped


def test_boot_vllm_validates_its_binary() -> None:
    class _NoVllm:
        binary = None

    class _HasVllm:
        binary = "/opt/vllm/bin/vllm"
        async def aclose(self) -> None:
            pass

    m = RunnerManager(_Router())  # type: ignore[arg-type]
    m.vllm = _NoVllm()  # type: ignore[assignment]
    assert asyncio.run(m.boot("vllm"))["ok"] is False
    m.vllm = _HasVllm()  # type: ignore[assignment]
    assert asyncio.run(m.boot("vllm")) == {"ok": True, "runner": "vllm", "binary": "/opt/vllm/bin/vllm"}


def test_connect_endpoint_detects_vllm_as_an_openai_host() -> None:
    """A manually started vLLM box is wired as `openai`, not `completions`."""
    applied: list[dict] = []

    class StubRouter:
        config = None
        _local = None

        @property
        def local(self):  # noqa: ANN202
            return self._local

        async def apply_config(self, patch: dict) -> None:
            applied.append(patch)
            self._local = SimpleNamespace(model_id=patch["local"]["modelPath"])

    m = RunnerManager(StubRouter())  # type: ignore[arg-type]

    async def run() -> dict:
        with respx.mock:
            respx.get("http://127.0.0.1:8000/api/tags").mock(return_value=httpx.Response(404))
            version = respx.get("http://127.0.0.1:8000/version").mock(
                return_value=httpx.Response(200, json={"version": "0.35.0"})
            )
            out = await m.connect_endpoint(
                "http://127.0.0.1:8000/v1", MODEL, api_key="wk-test.ws-secret", n_ctx=262144
            )
            assert version.calls.last.request.headers["authorization"] == "Bearer wk-test.ws-secret"
            return out

    out = asyncio.run(run())
    assert out["ok"] is True
    patch = applied[0]["local"]
    assert patch["provider"] == "openai"
    assert patch["baseUrl"] == "http://127.0.0.1:8000/v1"
    assert patch["modelPath"] == MODEL


def test_vllm_worker_config_builds_and_relays_native_tool_calls() -> None:
    """The config a vLLM launch writes must be a valid Outfall worker config.

    vLLM serves the OpenAI-compatible chat endpoint with native tool calls, so
    the `openai` provider path must accept a model id with a slash, honor nCtx,
    and relay a native tool call unchanged.
    """
    import json

    from outfall.contracts.types import LocalModelConfig
    from outfall.core.router import Outfall
    from outfall.providers.local.base import GenerateOptions
    from outfall.providers.local.remote_worker import RemoteWorkerProvider

    tools = [
        {
            "type": "function",
            "function": {
                "name": "bash",
                "description": "run a command",
                "parameters": {"type": "object", "properties": {"command": {"type": "string"}}},
            },
        }
    ]
    call = {
        "id": "call_vllm_1",
        "type": "function",
        "function": {"name": "bash", "arguments": '{"command": "ls"}'},
    }
    cfg = LocalModelConfig(
        provider="openai",
        modelPath=MODEL,
        nCtx=262144,
        baseUrl="http://127.0.0.1:8000/v1",
        apiKey="wk-test.ws-secret",
    )

    async def run() -> None:
        provider = await Outfall._build_local(cfg)
        assert isinstance(provider, RemoteWorkerProvider)
        assert provider.type == "openai"
        assert provider.stats().context_max == 262144
        with respx.mock:
            route = respx.post("http://127.0.0.1:8000/v1/chat/completions").mock(
                return_value=httpx.Response(
                    200,
                    json={
                        "model": MODEL,
                        "choices": [
                            {"message": {"role": "assistant", "content": "", "tool_calls": [call]}}
                        ],
                        "usage": {"prompt_tokens": 10, "completion_tokens": 5},
                    },
                )
            )
            result = await provider.generate(
                [{"role": "user", "content": "list files"}],
                GenerateOptions(tools=tools, tool_choice="auto", max_tokens=64),
            )
        body = json.loads(route.calls.last.request.content)
        assert body["model"] == MODEL
        assert body["tools"] == tools
        assert body["tool_choice"] == "auto"
        assert route.calls.last.request.headers["authorization"] == "Bearer wk-test.ws-secret"
        assert result.tool_calls == [call]
        await provider.unload()

    asyncio.run(run())
