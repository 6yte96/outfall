"""The OpenAI eval adapter: native tool calls and prose over /chat/completions.

The worker host (vLLM) speaks OpenAI natively, so the scorecard's arm has to
send the dataset's own `messages` + `tools` and read the reply back through the
parser the router uses. respx fakes the host: no network, no GPU.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import httpx
import pytest
import respx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))

from rewrite_dataset import build, evaluate  # noqa: E402


def _row_dict(e) -> dict:  # noqa: ANN001
    return json.loads(json.dumps(e.__dict__, ensure_ascii=False))


def _six_tool_call_row() -> dict:
    for e in build.generate():
        if e.kind == "tool_call" and "six-tools" in e.tags:
            return _row_dict(e)
    raise AssertionError("no six-tool call row")


def _prose_row() -> dict:
    for e in build.generate():
        if e.kind == "no_tool_needed" and e.tools:
            return _row_dict(e)
    raise AssertionError("no prose row with tools")


def _dataset(tmp_path: Path, rows: list[dict]) -> Path:
    path = tmp_path / "rows.jsonl"
    path.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8"
    )
    return path


def test_a_native_tool_call_is_scored_as_the_call(tmp_path: Path) -> None:
    row = _six_tool_call_row()
    dataset = _dataset(tmp_path, [row])
    call = {
        "id": "call_1",
        "type": "function",
        "function": {
            "name": row["expect"]["name"],
            "arguments": json.dumps(row["expect"]["arguments"]),
        },
    }
    sent: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        sent.update(json.loads(request.content))
        sent["authorization"] = request.headers.get("authorization")
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [call],
                        }
                    }
                ],
                "usage": {"prompt_tokens": 321, "completion_tokens": 42},
            },
        )

    with respx.mock:
        respx.post("http://host:8000/v1/chat/completions").mock(side_effect=handler)
        results = evaluate.run_openai(
            dataset, "worker", "http://host:8000/v1", "sk-test", required=True
        )

    assert len(results) == 1
    assert results[0].structured_ok and results[0].selected_ok and results[0].call_ok
    # The native call was converted to the protocol payload the scorer reads.
    assert json.loads(results[0].output) == [
        {"name": row["expect"]["name"], "arguments": row["expect"]["arguments"]}
    ]
    # The arm sends the dataset turn as the service's own protocol.
    assert sent["model"] == "worker"
    assert sent["messages"] == row["messages"]
    assert sent["tools"] == row["tools"]
    # `required` is the constrained arm, and only a tool_call row gets it.
    assert sent["tool_choice"] == "required"
    assert sent["parallel_tool_calls"] is False
    assert sent["temperature"] == 0.0
    assert sent["max_tokens"] == 400
    assert sent["authorization"] == "Bearer sk-test"
    # Usage and wall time ride the row for the scorecard.
    assert results[0].prompt_tokens == 321
    assert results[0].completion_tokens == 42
    assert results[0].elapsed_ms is not None


def test_a_prose_reply_stays_prose(tmp_path: Path) -> None:
    from outfall.contracts.worker_protocol import parse_worker_reply

    row = _prose_row()
    dataset = _dataset(tmp_path, [row])
    sent: dict = {}

    def handler(request: httpx.Request) -> httpx.Response:
        sent.update(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"role": "assistant", "content": row["target"]}}
                ]
            },
        )

    with respx.mock:
        respx.post("http://host:8000/v1/chat/completions").mock(side_effect=handler)
        # Even the constrained arm must not force a call on a prose turn.
        results = evaluate.run_openai(
            dataset, "worker", "http://host:8000/v1", "sk-test", required=True
        )

    assert sent["tool_choice"] == "auto"
    assert results[0].call_ok
    # The content is read as text, never converted into a call.
    assert parse_worker_reply(results[0].output, row["tools"]).kind == "text"


def test_malformed_native_arguments_are_a_scored_miss(tmp_path: Path) -> None:
    row = _six_tool_call_row()
    dataset = _dataset(tmp_path, [row])

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": row["expect"]["name"],
                                        "arguments": "{not json",
                                    },
                                }
                            ],
                        }
                    }
                ]
            },
        )

    with respx.mock:
        respx.post("http://host:8000/v1/chat/completions").mock(side_effect=handler)
        results = evaluate.run_openai(dataset, "worker", "http://host:8000/v1", "sk-test")

    assert len(results) == 1
    assert not results[0].structured_ok
    assert not results[0].call_ok


def test_the_chat_selector_keeps_the_six_tool_rows() -> None:
    rows = evaluate._select_chat_rows(evaluate.DEFAULT_DATASET, None, None)
    assert rows
    assert all(r.get("messages") and r.get("tools") for r in rows)
    six = [
        r for r in rows if r["kind"] == "tool_call" and "six-tools" in (r.get("tags") or [])
    ]
    assert six, "the release fixture must be in the chat arm"
    # Those rows also carry a rendered prompt, so the completion selector is the
    # wrong one here: it drops exactly the release fixture.
    rendered_false = {
        r["seed_key"]
        for r in evaluate._select_rows(
            evaluate.DEFAULT_DATASET, None, None, rendered=False
        )
    }
    assert six[0]["seed_key"] not in rendered_false


def test_a_transient_host_status_is_retried(tmp_path: Path) -> None:
    """One 503 from a shared worker host must not lose the scorecard."""
    row = _six_tool_call_row()
    dataset = _dataset(tmp_path, [row])
    call = {
        "id": "call_1",
        "type": "function",
        "function": {
            "name": row["expect"]["name"],
            "arguments": json.dumps(row["expect"]["arguments"]),
        },
    }
    statuses = [503, 503, 200]

    def handler(request: httpx.Request) -> httpx.Response:
        status = statuses.pop(0)
        if status != 200:
            return httpx.Response(status, json={"error": "busy"})
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"message": {"role": "assistant", "content": None, "tool_calls": [call]}}
                ],
                "usage": {"prompt_tokens": 5, "completion_tokens": 2},
            },
        )

    with respx.mock:
        route = respx.post("http://host:8000/v1/chat/completions").mock(side_effect=handler)
        results = evaluate.run_openai(dataset, "worker", "http://host:8000/v1", "k")

    assert len(results) == 1 and results[0].selected_ok
    assert route.call_count == 3


def test_a_real_request_error_is_not_retried(tmp_path: Path) -> None:
    row = _six_tool_call_row()
    dataset = _dataset(tmp_path, [row])

    with respx.mock:
        route = respx.post("http://host:8000/v1/chat/completions").mock(
            return_value=httpx.Response(400, json={"error": "bad request"})
        )
        with pytest.raises(httpx.HTTPStatusError):
            evaluate.run_openai(dataset, "worker", "http://host:8000/v1", "k")

    assert route.call_count == 1
