"""The worker's wire format, pinned byte for byte.

These tests are the training contract's teeth: the dataset builder imports the
same `render_worker_prompt`, so any change that would move the bytes the model
sees at inference fails here first. The expected strings below are written out
literally on purpose — a test that recomputes the renderer cannot catch a
renderer that moved.
"""

from __future__ import annotations

from outfall.contracts.worker_protocol import (
    TOOLS_SYSTEM_LINE,
    bare_definitions,
    history_tool_names,
    offered_tool_names,
    parse_worker_reply,
    render_worker_prompt,
)

WEATHER = [
    {
        "type": "function",
        "function": {
            "name": "get_current_weather",
            "description": "Get the current weather in a given city",
            "parameters": {
                "type": "object",
                "properties": {"city": {"type": "string", "description": "The city"}},
                "required": ["city"],
            },
        },
    }
]

WEATHER_BLOCK = (
    '<|tool|>[{"name": "get_current_weather", "description": "Get the current weather in a '
    'given city", "parameters": {"type": "object", "properties": {"city": {"type": "string", '
    '"description": "The city"}}, "required": ["city"]}}]<|/tool|>'
)


# ---------------------------------------------------------------------------
# Rendering
# ---------------------------------------------------------------------------


def test_render_puts_bare_tools_on_the_system_message() -> None:
    """The wrapper shape is what corrupts the model — it must never be rendered."""
    prompt = render_worker_prompt(
        [
            {"role": "system", "content": "You are terse."},
            {"role": "user", "content": "Weather in Paris?"},
        ],
        WEATHER,
    )
    assert prompt == (
        f"<|system|>You are terse.{WEATHER_BLOCK}<|end|>"
        "<|user|>Weather in Paris?<|end|>"
        "<|assistant|>"
    )
    assert '"type": "function"' not in prompt


def test_render_synthesizes_the_default_system_line_when_tools_have_no_system() -> None:
    prompt = render_worker_prompt([{"role": "user", "content": "Weather in Paris?"}], WEATHER)
    assert prompt == (
        f"<|system|>{TOOLS_SYSTEM_LINE}{WEATHER_BLOCK}<|end|>"
        "<|user|>Weather in Paris?<|end|>"
        "<|assistant|>"
    )


def test_render_without_tools_is_plain_messages() -> None:
    prompt = render_worker_prompt(
        [
            {"role": "system", "content": "You are terse."},
            {"role": "user", "content": "Capital of France?"},
        ]
    )
    assert prompt == "<|system|>You are terse.<|end|><|user|>Capital of France?<|end|><|assistant|>"


def test_render_history_carries_calls_and_results() -> None:
    """A harness turn with history: the call it made and the result it got."""
    prompt = render_worker_prompt(
        [
            {"role": "system", "content": "You are terse."},
            {"role": "user", "content": "Read a.txt"},
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_0",
                        "type": "function",
                        "function": {"name": "read", "arguments": '{"file_path": "a.txt"}'},
                    }
                ],
            },
            {"role": "tool", "content": "hello"},
            {"role": "user", "content": "What did it say?"},
        ],
        [
            {
                "type": "function",
                "function": {"name": "read", "description": "Read a file", "parameters": {}},
            }
        ],
    )
    assert prompt == (
        "<|system|>You are terse."
        '<|tool|>[{"name": "read", "description": "Read a file", "parameters": {}}]<|/tool|>'
        "<|end|>"
        "<|user|>Read a.txt<|end|>"
        '<|assistant|><|tool_call|>[{"name": "read", "arguments": {"file_path": "a.txt"}}]<|/tool_call|>'
        "<|end|>"
        "<|tool|>hello<|end|>"
        "<|user|>What did it say?<|end|>"
        "<|assistant|>"
    )


def test_render_joins_part_lists_and_keeps_bare_and_wrapped_tools_equal() -> None:
    wrapped = render_worker_prompt([{"role": "user", "content": [{"type": "text", "text": "hi"}]}], WEATHER)
    bare = render_worker_prompt(
        [{"role": "user", "content": "hi"}], bare_definitions(WEATHER)
    )
    assert wrapped == bare
    assert "<|user|>hi<|end|>" in wrapped


def test_bare_definitions_keeps_the_schema_and_drops_the_wrapper() -> None:
    assert bare_definitions(WEATHER) == [
        {
            "name": "get_current_weather",
            "description": "Get the current weather in a given city",
            "parameters": {
                "type": "object",
                "properties": {"city": {"type": "string", "description": "The city"}},
                "required": ["city"],
            },
        }
    ]
    assert offered_tool_names(WEATHER) == {"get_current_weather"}
    assert offered_tool_names("nonsense") == set()


def test_history_tool_names_reads_calls_out_of_the_conversation() -> None:
    messages = [
        {"role": "assistant", "tool_calls": [{"function": {"name": "read", "arguments": "{}"}}]},
        {"role": "user", "content": "again"},
    ]
    assert history_tool_names(messages) == {"read"}


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------


def _canonical(name: str, arguments: str) -> dict:
    return {"id": "call_0", "type": "function", "function": {"name": name, "arguments": arguments}}


def test_parse_the_model_natural_form() -> None:
    """The bytes phi4-mini actually produced, measured on the codespace host."""
    reply = parse_worker_reply('[{"name": "get_current_weather", "arguments": {"city": "Paris"}}]', WEATHER)
    assert reply.kind == "tool_calls"
    assert reply.text == ""
    assert reply.tool_calls == [_canonical("get_current_weather", '{"city":"Paris"}')]


def test_parse_a_single_call_object() -> None:
    reply = parse_worker_reply('{"name": "get_current_weather", "arguments": {"city": "Paris"}}', WEATHER)
    assert reply.kind == "tool_calls"
    assert reply.tool_calls == [_canonical("get_current_weather", '{"city":"Paris"}')]


def test_parse_a_tagged_span() -> None:
    text = '<|tool_call|>[{"name": "get_current_weather", "arguments": {"city": "Paris"}}]<|/tool_call|>'
    reply = parse_worker_reply(text, WEATHER)
    assert reply.kind == "tool_calls"
    assert reply.tool_calls == [_canonical("get_current_weather", '{"city":"Paris"}')]


def test_parse_a_fenced_block() -> None:
    text = '```json\n[{"name": "get_current_weather", "arguments": {"city": "Paris"}}]\n```'
    reply = parse_worker_reply(text, WEATHER)
    assert reply.kind == "tool_calls"
    assert reply.tool_calls == [_canonical("get_current_weather", '{"city":"Paris"}')]


def test_parse_two_calls() -> None:
    tools = [
        {"type": "function", "function": {"name": "read", "parameters": {}}},
        {"type": "function", "function": {"name": "bash", "parameters": {}}},
    ]
    text = '[{"name": "read", "arguments": {"file_path": "a"}}, {"name": "bash", "arguments": {"command": "ls"}}]'
    reply = parse_worker_reply(text, tools)
    assert [c["function"]["name"] for c in reply.tool_calls] == ["read", "bash"]
    assert [c["id"] for c in reply.tool_calls] == ["call_0", "call_1"]


def test_parse_keeps_prose_as_prose() -> None:
    text = "You would need a weather service. A call would look like "
    text += '[{"name": "get_current_weather", "arguments": {"city": "Paris"}}]'
    reply = parse_worker_reply(text, WEATHER)
    assert reply.kind == "text"
    assert reply.text == text
    assert reply.tool_calls == []


def test_parse_refuses_a_tool_that_was_not_offered() -> None:
    reply = parse_worker_reply('[{"name": "delete_everything", "arguments": {}}]', WEATHER)
    assert reply.kind == "text"


def test_parse_refuses_a_definition_echo() -> None:
    """Definitions have name/description/parameters and no arguments: not a call."""
    echo = (
        '[{"name": "get_current_weather", "description": "Get the weather", '
        '"parameters": {"type": "object"}}]'
    )
    assert parse_worker_reply(echo, WEATHER).kind == "text"


def test_parse_is_all_or_nothing() -> None:
    text = (
        '[{"name": "get_current_weather", "arguments": {"city": "Paris"}}, '
        '{"name": "not_offered", "arguments": {}}]'
    )
    assert parse_worker_reply(text, WEATHER).kind == "text"


def test_parse_requires_a_tool_set() -> None:
    assert parse_worker_reply('[{"name": "get_current_weather", "arguments": {}}]', None).kind == "text"
    assert parse_worker_reply("", WEATHER).kind == "text"


def test_parse_accepts_a_name_from_the_conversation_history() -> None:
    text = '[{"name": "read", "arguments": {"file_path": "a"}}]'
    assert parse_worker_reply(text, []).kind == "text"
    reply = parse_worker_reply(text, [], extra_names={"read"})
    assert reply.kind == "tool_calls"
    assert reply.tool_calls[0]["function"]["name"] == "read"


def test_parse_round_trips_through_render() -> None:
    """What the model is expected to say, fed back: the same call comes out."""
    prompt = render_worker_prompt([{"role": "user", "content": "Weather in Paris?"}], WEATHER)
    assert prompt.endswith("<|assistant|>")
    reply = parse_worker_reply('[{"name": "get_current_weather", "arguments": {"city": "Paris"}}]', WEATHER)
    assert reply.kind == "tool_calls"
    assert reply.tool_calls[0]["function"]["name"] == "get_current_weather"
