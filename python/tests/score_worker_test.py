"""The worker scorecard runner: runtime line, three views, hermetic host.

respx fakes an OpenAI-compatible endpoint (it patches httpx globally, which is
what ``evaluate.run_openai`` builds), so this needs no GPU and no network. The
fake answers a tool_call row with the native call its ``expect`` describes and a
prose row with its ``target``.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Iterator
from pathlib import Path

import httpx
import pytest
import respx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

import score_worker  # noqa: E402
from rewrite_dataset import evaluate  # noqa: E402

BASE_URL = "http://host:8000/v1"
API_KEY = "sk-scorecard-must-not-print-me"

RUNTIME = (
    "--gpu",
    "H100",
    "--vllm",
    "0.6.3",
    "--revision",
    "deadbeef",
    "--max-model-len",
    "32768",
    "--kv-dtype",
    "fp8",
    "--parser",
    "qwen3_xml",
)


def _argv(tmp_path: Path, limit: int, runtime: tuple[str, ...] = RUNTIME) -> list[str]:
    return [
        "--base-url",
        BASE_URL,
        "--api-key",
        API_KEY,
        "--model",
        "worker",
        "--out",
        str(tmp_path / "scorecard.json"),
        "--md",
        str(tmp_path / "SCORECARD.md"),
        "--limit",
        str(limit),
        *runtime,
    ]


def _handler(rows: list[dict]) -> object:
    """One reply per request, in the order run_openai sends the rows."""
    remaining: Iterator[dict] = iter(rows)

    def handle(request: httpx.Request) -> httpx.Response:
        row = next(remaining)
        if row["kind"] == "tool_call" and row.get("expect"):
            want = row["expect"]
            message = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {
                            "name": want["name"],
                            "arguments": json.dumps(want["arguments"]),
                        },
                    }
                ],
            }
        else:
            message = {"role": "assistant", "content": row["target"]}
        return httpx.Response(
            200,
            json={
                "choices": [{"message": message}],
                "usage": {"prompt_tokens": 11, "completion_tokens": 7},
            },
        )

    return handle


def test_the_scorecard_carries_the_runtime_and_the_three_views(tmp_path: Path) -> None:
    limit = 40  # a slice that reaches both call rows and prose rows
    rows = evaluate._select_chat_rows(evaluate.DEFAULT_DATASET, None, limit)

    with respx.mock:
        respx.post(f"{BASE_URL}/chat/completions").mock(side_effect=_handler(rows))
        assert score_worker.main(_argv(tmp_path, limit)) == 0

    raw = (tmp_path / "scorecard.json").read_text(encoding="utf-8")
    payload = json.loads(raw)
    assert payload["runtime"] == {
        "gpu": "H100",
        "vllm": "0.6.3",
        "revision": "deadbeef",
        "max_model_len": 32768,
        "kv_dtype": "fp8",
        "parser": "qwen3_xml",
    }
    assert payload["required"] is False

    bar = payload["arms"]["bar"]
    assert isinstance(bar["six_tool_call%"], (int, float))
    assert isinstance(bar["n"], int) and bar["n"] == limit
    six = payload["arms"]["six_only"]
    assert isinstance(six["n"], int) and six["n"] > 0

    seeds = payload["arms"]["per_seed"]
    assert seeds
    assert all(set(entry) == {"passed", "total"} for entry in seeds.values())

    timing = payload["timing"]
    assert timing["calls"] == limit
    assert timing["completion_tokens"] == 7 * limit
    assert "elapsed_s" in timing and "output_tok_s" in timing

    # The key is an input, never an output.
    assert API_KEY not in raw
    assert API_KEY not in (tmp_path / "SCORECARD.md").read_text(encoding="utf-8")

    # The runtime is the first thing a reader sees, in the report too.
    first_line = (tmp_path / "SCORECARD.md").read_text(encoding="utf-8").splitlines()[0]
    assert first_line.startswith("Runtime:")
    assert "gpu=H100" in first_line and "parser=qwen3_xml" in first_line


@pytest.mark.parametrize("missing", ["--parser", "--gpu"])
def test_a_missing_runtime_label_exits_2_without_a_request(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    called: list[bool] = []

    def refuse(*args: object, **kwargs: object) -> None:
        called.append(True)
        raise AssertionError("no request may be made without the runtime line")

    monkeypatch.setattr(evaluate, "run_openai", refuse)
    runtime = list(RUNTIME)
    at = runtime.index(missing)
    del runtime[at : at + 2]

    assert score_worker.main(_argv(tmp_path, 5, tuple(runtime))) == 2
    assert not called
