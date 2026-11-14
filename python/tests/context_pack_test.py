"""The worker's working-context pack: bounded, explicit, and honest.

A small worker should know what it is doing, what already happened, and what
the caller's rules are — without being handed a transcript it cannot hold. The
tests pin the three properties that matter: the current state is present, the
live request is never truncated, and everything that was dropped or shortened
is counted rather than silently disappearing.
"""

from __future__ import annotations

from outfall.core.context_pack import build_worker_context


def _tool(name: str, description: str, key: str = "path") -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": {key: {"type": "string"}},
                "required": [key],
            },
        },
    }


def _system() -> str:
    return (
        "You are a coding harness. Always run the tests before claiming success. "
        "Working directory: /home/me/project\n\n" + "Project convention. " * 300
    )


def _long_turn() -> list[dict]:
    messages: list[dict] = [
        {"role": "system", "content": _system()},
        {"role": "user", "content": "Implement a greet() module."},
        {"role": "assistant", "content": "I will inspect the tree."},
        {"role": "user", "content": "also add a test"},
        {"role": "assistant", "content": "noted"},
        {"role": "user", "content": "now run the tests"},
    ]
    return messages


def test_the_worker_gets_the_current_state_and_the_caller_rules() -> None:
    plan = build_worker_context(
        _long_turn(),
        [_tool("run_tests", "Run the pytest suite")],
        base_prompt="You are the local worker inside Outfall.",
        context_max=4096,
        output_reserve=256,
    )
    system = plan.messages[0]["content"]
    assert plan.messages[0]["role"] == "system"
    assert "Goal: Implement a greet() module." in system
    assert "Current request: now run the tests" in system
    assert "Working directory: /home/me/project" in system
    assert "Caller instructions" in system
    assert "Always run the tests" in system
    assert plan.instructions_chars < plan.instructions_total_chars
    assert plan.fits
    assert plan.estimated_tokens <= plan.budget_tokens


def test_a_large_tool_result_is_head_tailed_not_silently_dropped() -> None:
    messages = _long_turn() + [
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "c1",
                    "type": "function",
                    "function": {"name": "run_tests", "arguments": '{"path":"tests"}'},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "c1", "content": "x" * 5000},
    ]
    plan = build_worker_context(
        messages,
        [_tool("run_tests", "Run the pytest suite")],
        base_prompt="You are the local worker inside Outfall.",
        context_max=1024,
        output_reserve=256,
    )
    result = next(m for m in plan.messages if m.get("role") == "tool")
    assert len(result["content"]) < 5000
    assert "Outfall compacted this tool result" in result["content"]
    assert plan.compacted_results >= 1
    assert plan.omitted_chars > 0
    assert plan.fits
    assert plan.estimated_tokens <= plan.budget_tokens


def test_old_turns_are_dropped_in_call_result_groups() -> None:
    messages = _long_turn()
    for index in range(12):
        messages.append({"role": "assistant", "content": f"old step {index} " + "z" * 180})
        messages.append({"role": "user", "content": f"old request {index}"})
    messages += [
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "c1",
                    "type": "function",
                    "function": {"name": "run_tests", "arguments": "{}"},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "c1", "content": "ok"},
        {"role": "user", "content": "one more thing: print the summary"},
    ]
    plan = build_worker_context(
        messages,
        [_tool("run_tests", "Run the pytest suite")],
        base_prompt="You are the local worker inside Outfall.",
        context_max=1024,
        output_reserve=256,
    )
    assert plan.fits
    assert plan.dropped_messages > 0
    assert any(
        m.get("role") == "user" and "Implement a greet() module." in str(m.get("content"))
        for m in plan.messages
    ), "the original goal stays"
    assert any(
        m.get("role") == "user" and "print the summary" in str(m.get("content"))
        for m in plan.messages
    ), "the live request stays"
    # The latest call/result is the live step, even though a user message
    # follows it; dropping it would leave the request with nothing to act on.
    assert any(m.get("role") == "tool" for m in plan.messages)
    # A kept tool result must still have its assistant call in front of it.
    for index, message in enumerate(plan.messages):
        if message.get("role") == "tool":
            previous = plan.messages[index - 1]
            assert previous.get("role") == "assistant"
            assert previous.get("tool_calls")


def test_progress_pairs_the_latest_call_with_its_own_result() -> None:
    """An older result must not be reported as the latest call's outcome."""
    messages = [
        {"role": "user", "content": "do both"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "a",
                    "type": "function",
                    "function": {"name": "read_file", "arguments": '{"path":"a.py"}'},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "a", "content": "old success"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "b",
                    "type": "function",
                    "function": {"name": "bash", "arguments": '{"command":"pytest"}'},
                }
            ],
        },
    ]
    plan = build_worker_context(
        messages,
        [_tool("read_file", "Read a file"), _tool("bash", "Run a command")],
        base_prompt="You are the local worker inside Outfall.",
        context_max=4096,
        output_reserve=256,
    )
    system = plan.messages[0]["content"]
    assert "bash" in system
    assert "no result yet" in system
    assert "old success" not in system.split("Progress:", 1)[1].split("\n", 1)[0]


def test_a_failed_last_call_gets_a_do_not_repeat_hint() -> None:
    messages = [
        {"role": "user", "content": "run the tests"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {
                    "id": "a",
                    "type": "function",
                    "function": {"name": "bash", "arguments": '{"command":"pytest"}'},
                }
            ],
        },
        {"role": "tool", "tool_call_id": "a", "content": "command not found: pytest"},
    ]
    plan = build_worker_context(
        messages,
        [_tool("bash", "Run a command")],
        base_prompt="You are the local worker inside Outfall.",
        context_max=4096,
        output_reserve=256,
    )
    system = plan.messages[0]["content"]
    assert "failed" in system
    assert "Do not repeat it unchanged" in system


def test_the_live_request_is_never_truncated() -> None:
    plan = build_worker_context(
        [{"role": "user", "content": "x" * 8000}],
        [_tool("run_tests", "Run the pytest suite")],
        base_prompt="You are the local worker inside Outfall.",
        context_max=1024,
        output_reserve=256,
    )
    assert not plan.fits
    assert plan.messages[-1]["content"] == "x" * 8000


def test_tool_choice_none_removes_the_surface_and_parallel_false_is_stated() -> None:
    plan = build_worker_context(
        [{"role": "user", "content": "just answer this"}],
        [_tool("run_tests", "Run the pytest suite")],
        base_prompt="You are the local worker inside Outfall.",
        context_max=4096,
        output_reserve=256,
        tool_choice="none",
        parallel_tool_calls=False,
    )
    assert plan.tools == []
    system = plan.messages[0]["content"]
    assert "forbids a tool call" in system
    assert "at most one tool call" in system


def test_a_required_or_named_tool_is_stated_and_named() -> None:
    tools = [_tool("run_tests", "Run the pytest suite"), _tool("read_file", "Read a file")]
    required = build_worker_context(
        [{"role": "user", "content": "do it"}],
        tools,
        base_prompt="You are the local worker inside Outfall.",
        context_max=4096,
        output_reserve=256,
        tool_choice={"type": "function", "function": {"name": "run_tests"}},
    )
    assert [t["function"]["name"] for t in required.tools] == ["run_tests"]
    assert "requires a call to `run_tests`" in required.messages[0]["content"]


def test_a_large_surface_is_narrowed_and_reported() -> None:
    tools = [
        _tool(f"tool_{index}", f"Does thing {index}", key=f"arg_{index}")
        for index in range(25)
    ]
    plan = build_worker_context(
        [{"role": "user", "content": "please run tool_7 right now"}],
        tools,
        base_prompt="You are the local worker inside Outfall.",
        context_max=1024,
        output_reserve=256,
    )
    assert plan.fits
    assert plan.pruned_tools
    assert "tool_7" in [t["function"]["name"] for t in plan.tools]
    summary = plan.summary()
    assert summary["tools"] == len(plan.tools)
    assert summary["prunedTools"] == plan.pruned_tools
    assert summary["fits"] is True


def test_an_extra_system_note_is_carried_for_the_worker_only() -> None:
    plan = build_worker_context(
        [{"role": "user", "content": "fix the failure"}],
        None,
        base_prompt="You are the local worker inside Outfall.",
        context_max=4096,
        output_reserve=256,
        extra_system="A teacher says: inspect the last error before retrying.",
    )
    assert "inspect the last error" in plan.messages[0]["content"]


def test_the_input_messages_are_not_mutated() -> None:
    messages = _long_turn()
    before = repr(messages)
    build_worker_context(
        messages,
        [_tool("run_tests", "Run the pytest suite")],
        base_prompt="You are the local worker inside Outfall.",
        context_max=1024,
        output_reserve=256,
    )
    assert repr(messages) == before
