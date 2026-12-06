"""The tool surface the worker is shown is sized, not dumped.

A harness's schemas are written for a frontier model. These tests pin the two
things the router must not lose when it shrinks them: every fact a call needs
(name, argument keys, required, types) and the rule that a tool the caller did
not offer is not in the surface at all.
"""

from __future__ import annotations

from outfall.contracts.tool_surface import (
    compact_tool_definitions,
    forced_tool_name,
    select_tool_definitions,
    tool_definitions_chars,
    tool_definitions_tokens,
    tool_names,
    tools_for_choice,
)


def _tool(name: str, description: str, properties: dict, required: list[str] | None = None):
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "$schema": "https://json-schema.org/draft/2020-12/schema",
                "title": f"{name} args",
                "type": "object",
                "properties": properties,
                "required": required or [],
            },
        },
    }


def test_compaction_keeps_everything_a_call_needs() -> None:
    tools = [
        _tool(
            "read_file",
            "Read a file from the workspace. " + "Long explanation. " * 30,
            {
                "path": {
                    "type": "string",
                    "description": "Path relative to the workspace. " + "More words. " * 20,
                    "examples": ["src/a.py"],
                },
                "max_bytes": {"type": "integer", "default": 4096, "minimum": 1},
            },
            required=["path"],
        )
    ]
    compact = compact_tool_definitions(tools)
    fn = compact[0]["function"]
    assert fn["name"] == "read_file"
    params = fn["parameters"]
    assert params["type"] == "object"
    assert set(params["properties"]) == {"path", "max_bytes"}
    assert params["required"] == ["path"]
    assert params["properties"]["path"]["type"] == "string"
    assert params["properties"]["max_bytes"]["type"] == "integer"
    assert params["properties"]["max_bytes"]["minimum"] == 1
    # Presentation is gone; the argument contract is not.
    assert "title" not in params
    assert "$schema" not in params
    assert "examples" not in params["properties"]["path"]
    assert "default" not in params["properties"]["max_bytes"]
    assert tool_definitions_chars(compact) < tool_definitions_chars(tools)


def test_compaction_preserves_nested_and_enum_schemas() -> None:
    tools = [
        _tool(
            "choose",
            "Choose one.",
            {
                "mode": {"type": "string", "enum": ["fast", "safe"]},
                "items": {
                    "type": "array",
                    "items": {"type": "object", "properties": {"id": {"type": "string"}}},
                },
            },
            required=["mode"],
        )
    ]
    params = compact_tool_definitions(tools)[0]["function"]["parameters"]
    assert params["properties"]["mode"]["enum"] == ["fast", "safe"]
    nested = params["properties"]["items"]["items"]
    assert nested["properties"]["id"]["type"] == "string"


def test_compaction_accepts_bare_definitions_and_the_wrapper() -> None:
    bare = [{"name": "bash", "description": "Run it", "parameters": {"type": "object"}}]
    wrapped = compact_tool_definitions(bare)
    assert wrapped[0]["type"] == "function"
    assert wrapped[0]["function"]["name"] == "bash"


def test_selection_prefers_the_tool_the_request_names_and_reports_the_rest() -> None:
    tools = [
        _tool("read_file", "Read a file", {"path": {"type": "string"}}),
        _tool("run_tests", "Run the pytest suite", {"target": {"type": "string"}}),
        _tool("send_email", "Send mail", {"to": {"type": "string"}}),
    ]
    chosen, pruned = select_tool_definitions(
        tools, query="run tests for the module", max_chars=150, min_keep=1
    )
    names = tool_names(chosen)
    assert "run_tests" in names
    assert "send_email" in pruned
    assert set(names) | set(pruned) == {"read_file", "run_tests", "send_email"}


def test_a_forced_tool_is_never_pruned() -> None:
    tools = [
        _tool("read_file", "Read a file", {"path": {"type": "string"}}),
        _tool("send_email", "Send mail", {"to": {"type": "string"}}),
    ]
    chosen, pruned = select_tool_definitions(
        tools, query="nothing relevant", max_chars=10, forced="send_email", min_keep=1
    )
    assert "send_email" in tool_names(chosen)
    assert "send_email" not in pruned


def test_tool_choice_none_removes_the_surface_and_a_name_narrows_it() -> None:
    tools = [
        _tool("read_file", "Read a file", {"path": {"type": "string"}}),
        _tool("send_email", "Send mail", {"to": {"type": "string"}}),
    ]
    assert tools_for_choice(tools, "none") == []
    narrowed = tools_for_choice(tools, {"type": "function", "function": {"name": "read_file"}})
    assert tool_names(narrowed) == ["read_file"]
    assert tool_names(tools_for_choice(tools, "auto")) == ["read_file", "send_email"]
    assert forced_tool_name({"type": "function", "function": {"name": "read_file"}}) == "read_file"


def test_the_size_currency_is_the_router_estimate() -> None:
    tools = [_tool("bash", "Run a command", {"command": {"type": "string"}})]
    assert tool_definitions_tokens(tools) == max(1, tool_definitions_chars(tools) // 4)


def test_compact_does_not_mutate_the_caller_schema() -> None:
    tools = [_tool("read_file", "Read a file", {"path": {"type": "string"}})]
    before = repr(tools)
    compact_tool_definitions(tools)
    assert repr(tools) == before
