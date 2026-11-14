"""Phase 2 — the GBNF grammar, checked against the parser that has to agree with it.

Two things are tested here, and the first makes the second meaningful:

1. **the recognizer** (`tests/gbnf.py`) — test infrastructure, so a wrong one
   would hand out false confidence rather than failing;
2. **the grammar** — that it admits exactly the replies `parse_worker_reply`
   reads as calls, and that each measured failure mode is *unreachable* rather
   than merely rejected afterwards.

What is still unproven, and `docs/history/ROADMAP.md` §2 says so: llama.cpp enforces
this grammar, and llama.cpp is not in this suite. These tests establish that the
grammar and the parser agree; they do not establish that llama.cpp reads the
grammar the same way this recognizer does. That needs a run on real hardware.
"""

from __future__ import annotations

import json

import pytest

from outfall.contracts.tool_grammar import CALL_OPENERS, gbnf_literal, tool_call_grammar
from outfall.contracts.worker_protocol import parse_worker_reply

from .gbnf import GrammarError, parse_grammar

SIX_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "bash",
            "description": "Run a shell command",
            "parameters": {
                "type": "object",
                "properties": {"command": {"type": "string"}, "timeout": {"type": "number"}},
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read",
            "description": "Read a file",
            "parameters": {"type": "object", "properties": {"file_path": {"type": "string"}}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write",
            "parameters": {
                "type": "object",
                "properties": {"file_path": {"type": "string"}, "content": {"type": "string"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "edit",
            "parameters": {
                "type": "object",
                "properties": {"file_path": {"type": "string"}, "old": {"type": "string"}, "new": {"type": "string"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "glob",
            "parameters": {"type": "object", "properties": {"pattern": {"type": "string"}}},
        },
    },
    {
        "type": "function",
        "function": {"name": "now", "parameters": {"type": "object", "properties": {}}},
    },
]


@pytest.fixture(scope="module")
def grammar():
    text = tool_call_grammar(SIX_TOOLS)
    assert text is not None
    return parse_grammar(text)


def _call(name: str, arguments: dict) -> str:
    """The shape `tools/rewrite_dataset/build.py` trains as a tool_call target.

    A bare JSON array, not a tagged span: both runtimes hide generated special
    tokens from returned text, so the parser sees this either way, and the
    grammar follows the dataset rather than fighting it.
    """
    return '[{"name": "' + name + '", "arguments": ' + json.dumps(arguments) + "}]"


# ---------------------------------------------------------------------------
# the recognizer itself
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("rules", "text", "expected"),
    [
        ('root ::= "ab"', "ab", True),
        ('root ::= "ab"', "abc", False),
        ('root ::= "a" | "b"', "b", True),
        ('root ::= "a" "b"', "ab", True),
        ("root ::= [a-c]", "b", True),
        ("root ::= [a-c]", "d", False),
        ('root ::= [^"\\\\]', "x", True),
        ('root ::= [^"\\\\]', '"', False),
        ('root ::= [^"\\\\]', "\\", False),
        ("root ::= [-+]", "-", True),
        ("root ::= [-+]", "+", True),
        ('root ::= "a"*', "", True),
        ('root ::= "a"*', "aaa", True),
        ('root ::= "a"+', "", False),
        ('root ::= "a"+', "aa", True),
        ('root ::= "a"?', "", True),
        ('root ::= "a"?', "a", True),
        ('root ::= ( "a" | "b" ) "c"', "bc", True),
        ('root ::= "x" # a comment\n', "x", True),
        ("root ::= [^\\x00]*", "anything at all", True),
        ("root ::= [ \\t\\n\\r]*", " \t\n", True),
    ],
)
def test_the_recognizer_handles_the_subset_the_generator_emits(rules: str, text: str, expected: bool) -> None:
    assert parse_grammar(rules).accepts(text) is expected


def test_a_multi_rule_grammar_splits_on_the_next_definition() -> None:
    """A sequence must stop at `name ::=`, not swallow the next rule."""
    g = parse_grammar('root ::= greeting "!"\ngreeting ::= "hi"\n')
    assert g.accepts("hi!") is True
    assert g.accepts("hi") is False


def test_an_undefined_rule_reference_is_an_error_not_a_silent_reject() -> None:
    g = parse_grammar("root ::= missing")
    with pytest.raises(GrammarError, match="never defined"):
        g.accepts("x")


def test_malformed_grammar_text_is_rejected() -> None:
    with pytest.raises(GrammarError):
        parse_grammar("root := oops")
    with pytest.raises(GrammarError):
        parse_grammar('root ::= "unterminated')
    with pytest.raises(GrammarError):
        parse_grammar("root ::= [unterminated")
    with pytest.raises(GrammarError):
        parse_grammar("   ")


# ---------------------------------------------------------------------------
# the grammar is well-formed and self-contained
# ---------------------------------------------------------------------------


def test_no_tools_means_no_grammar() -> None:
    """A constraint with nothing to constrain is a new way to be wrong."""
    assert tool_call_grammar([]) is None
    assert tool_call_grammar(None) is None
    assert tool_call_grammar("not a list") is None


def test_required_tool_choice_removes_the_prose_branch() -> None:
    """`tool_choice: required` is the caller's decision, not a grammar guess."""
    g = parse_grammar(tool_call_grammar(SIX_TOOLS, require_call=True) or "")
    assert g.accepts(_call("bash", {"command": "ls"})) is True
    assert g.accepts("Paris.") is False


def test_parallel_tool_calls_false_admits_exactly_one_call() -> None:
    two = '[{"name": "bash", "arguments": {"command": "ls"}}, {"name": "now", "arguments": {}}]'
    one = _call("bash", {"command": "ls"})
    allowed = parse_grammar(tool_call_grammar(SIX_TOOLS) or "")
    single = parse_grammar(tool_call_grammar(SIX_TOOLS, max_calls=1) or "")
    assert allowed.accepts(two) is True
    assert single.accepts(one) is True
    assert single.accepts(two) is False


def test_required_and_single_can_be_combined() -> None:
    g = parse_grammar(tool_call_grammar(SIX_TOOLS, require_call=True, max_calls=1) or "")
    one = _call("bash", {"command": "ls"})
    two = '[{"name": "bash", "arguments": {"command": "ls"}}, {"name": "now", "arguments": {}}]'
    assert g.accepts(one) is True
    assert g.accepts(two) is False
    assert g.accepts("Paris.") is False


def test_the_grammar_parses_and_every_reference_resolves(grammar) -> None:
    # Exercising the root over a call and over prose touches every rule that
    # matters; an unresolved reference raises rather than quietly failing.
    assert grammar.accepts(_call("bash", {"command": "ls"})) is True
    assert grammar.accepts("Paris.") is True


def test_a_literal_with_quotes_and_backslashes_is_escaped() -> None:
    assert gbnf_literal('say "hi"') == '"say \\"hi\\""'
    assert gbnf_literal("back\\slash") == '"back\\\\slash"'
    assert gbnf_literal("line\nbreak") == '"line\\nbreak"'


# ---------------------------------------------------------------------------
# the measured failures become unreachable
# ---------------------------------------------------------------------------


def test_a_call_cannot_be_followed_by_a_fabricated_result(grammar) -> None:
    """The six-of-eleven failure in the baseline.

    The parser refuses a call that is not the whole reply, so the model's
    correct call scored as prose. Under the grammar the trailing text cannot be
    emitted at all.
    """
    call = _call("bash", {"command": "ls"})
    assert grammar.accepts(call) is True

    tails = [
        "\nResult: a.txt b.txt",
        "\n\nThe files are a.txt and b.txt.",
        " done",
        '[{"name": "bash", "arguments": {"command": "pwd"}}]',
    ]
    for tail in tails:
        polluted = call + tail
        assert grammar.accepts(polluted) is False, tail
        # And this is exactly what the parser was rejecting before.
        assert parse_worker_reply(polluted, SIX_TOOLS).kind == "text"


def test_a_call_for_a_tool_nobody_offered_is_unreachable(grammar) -> None:
    assert grammar.accepts(_call("rm", {"path": "/"})) is False
    assert parse_worker_reply(_call("rm", {"path": "/"}), SIX_TOOLS).kind == "text"


def test_an_invented_argument_key_is_unreachable(grammar) -> None:
    """The worker used to guess key names it did not know.

    The parser accepts these — `arguments` is passed through as text and the
    harness validates it — so this is a failure the grammar removes and the
    parser cannot.
    """
    bad = _call("bash", {"cmd": "ls"})
    assert grammar.accepts(bad) is False
    assert parse_worker_reply(bad, SIX_TOOLS).kind == "tool_calls"


def test_keys_are_correlated_with_the_tool_not_pooled_across_them(grammar) -> None:
    """`read`'s key on a `bash` call must not be reachable.

    A grammar that alternated over every key of every tool would admit this,
    and it is the most likely way for a six-tool turn to go wrong.
    """
    assert grammar.accepts(_call("read", {"file_path": "a.txt"})) is True
    assert grammar.accepts(_call("bash", {"file_path": "a.txt"})) is False
    assert grammar.accepts(_call("read", {"command": "ls"})) is False


def test_an_argument_free_tool_takes_exactly_no_arguments(grammar) -> None:
    assert grammar.accepts(_call("now", {})) is True
    assert grammar.accepts(_call("now", {"when": "today"})) is False


def test_the_grammar_constrains_the_shape_the_dataset_trains(grammar) -> None:
    """The constraint and the training data must describe the same move.

    `build.py` writes a bare JSON array as every `tool_call` target, because
    both runtimes strip generated special tokens from returned text — so the
    parser sees the bare array whether or not the model emitted the tags. A
    grammar demanding the tagged form would fight the weights.
    """
    payload = '[{"name": "bash", "arguments": {"command": "ls"}}]'
    assert grammar.accepts(payload) is True
    assert parse_worker_reply(payload, SIX_TOOLS).kind == "tool_calls"


def test_a_tagged_span_cannot_open_a_reply(grammar) -> None:
    """Otherwise the removed failure returns through a side door.

    If prose could start with `<`, a model could emit a tagged call *and* a
    fabricated result; the parser reads that whole thing as prose, which is
    exactly the scoring loss this module removes.
    """
    tagged = '<|tool_call|>[{"name": "bash", "arguments": {"command": "ls"}}]<|/tool_call|>'
    assert grammar.accepts(tagged) is False
    assert grammar.accepts(tagged + "\nResult: ok") is False
    # The parser still accepts a lone tagged span, for a host that does return
    # the tokens — the grammar is a narrowing, not a redefinition.
    assert parse_worker_reply(tagged, SIX_TOOLS).kind == "tool_calls"


def test_a_reply_may_begin_with_a_code_fence(grammar) -> None:
    """A backtick is deliberately not a call opener.

    Answering with a fenced block is ordinary, and a fenced call followed by
    text is read as prose by the parser anyway, so excluding backticks would
    cost a real prose shape to close nothing.
    """
    assert grammar.accepts("```python\nprint(1)\n```") is True
    assert parse_worker_reply("```python\nprint(1)\n```", SIX_TOOLS).kind == "text"


# ---------------------------------------------------------------------------
# the prose half of the contract still works
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "reply",
    [
        "Paris",
        "Paris is the capital of France.",
        "  Paris",
        "\nParis",
        "\n\n  The answer is 96.",
        "DELEGATE rewrite the auth module to use the new session store",
        "I cannot do that without the file path.",
        "The config lives at ~/.outfall/config.json — set `local.nCtx` there.",
        'Use {"a": 1} as the payload.',
        "Here is a snippet:\n```python\nprint(1)\n```",
        "12 * 8 = 96",
    ],
)
def test_prose_turns_remain_expressible(grammar, reply: str) -> None:
    """`no_tool_needed` and `tool_absent` are failures when they produce a call.

    A grammar that forced a call would buy `six_tool_call%` by destroying the
    other rates, which is exactly what the release bar forbids.
    """
    assert grammar.accepts(reply) is True
    assert parse_worker_reply(reply, SIX_TOOLS).kind == "text"


@pytest.mark.parametrize("opener", list(CALL_OPENERS))
def test_prose_may_not_begin_with_a_call_opener(grammar, opener: str) -> None:
    """A stated constraint, not an accident.

    Each of these opens a call form the parser recognises, so allowing prose to
    start with one would make the call branch non-exclusive and the call
    non-terminal. Prose can still contain them anywhere after the first
    character — `test_prose_turns_remain_expressible` covers that.
    """
    assert grammar.accepts(f"{opener}some prose") is False
    assert grammar.accepts(f"a {opener} in the middle is fine") is True


def test_whitespace_before_a_reply_is_allowed_on_both_branches(grammar) -> None:
    """Phi's template generates after `<|assistant|>`, often starting with a space.

    Excluding leading whitespace from prose would have forced every turn that
    began with one into a tool call.
    """
    assert grammar.accepts("  " + _call("bash", {"command": "ls"})) is True
    assert grammar.accepts("  Paris") is True
    assert grammar.accepts("\n\t Paris") is True


# ---------------------------------------------------------------------------
# call shapes the parser accepts must stay reachable
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "call",
    [
        '[{"name": "bash", "arguments": {"command": "ls -la"}}]',
        '[{"name":"bash","arguments":{"command":"ls"}}]',
        '[ { "name" : "bash" , "arguments" : { "command" : "ls" } } ]',
        '[{"name": "bash", "arguments": {"command": "ls", "timeout": 30}}]',
        '[{"name": "bash", "arguments": {}}]',
        '[{"name": "read", "arguments": {"file_path": "a.txt"}}]\n',
    ],
)
def test_a_valid_call_is_both_grammatical_and_parsed_as_a_call(grammar, call: str) -> None:
    """The agreement that matters: the grammar must not block a real call.

    A grammar that admitted fewer calls than the parser would cost
    `six_tool_call%` rather than buying it, and the symptom would look exactly
    like a model that stopped calling tools.
    """
    assert grammar.accepts(call) is True, call
    assert parse_worker_reply(call, SIX_TOOLS).kind == "tool_calls", call


def test_two_calls_in_one_reply_stay_reachable(grammar) -> None:
    """The parser accepts a multi-entry array, so the grammar must too."""
    both = (
        '[{"name": "read", "arguments": {"file_path": "a.txt"}}, '
        '{"name": "read", "arguments": {"file_path": "b.txt"}}]'
    )
    assert grammar.accepts(both) is True
    reply = parse_worker_reply(both, SIX_TOOLS)
    assert reply.kind == "tool_calls"
    assert len(reply.tool_calls) == 2


def test_argument_values_may_be_any_json(grammar) -> None:
    """Keys are constrained; values are the caller's business."""
    for value in ["a string", 42, -1.5, True, None, [1, 2], {"nested": "object"}]:
        call = _call("bash", {"command": value})
        assert grammar.accepts(call) is True, value
        assert parse_worker_reply(call, SIX_TOOLS).kind == "tool_calls", value


def test_a_quoted_or_escaped_argument_value_is_grammatical(grammar) -> None:
    call = _call("bash", {"command": 'echo "hi" && ls \\ x'})
    assert grammar.accepts(call) is True
    assert parse_worker_reply(call, SIX_TOOLS).kind == "tool_calls"


def test_a_tool_name_with_awkward_characters_is_handled() -> None:
    """Rule names are indexed, so a tool name is never a GBNF identifier."""
    tools = [{"name": "my-tool.v2", "parameters": {"type": "object", "properties": {"x": {"type": "string"}}}}]
    text = tool_call_grammar(tools)
    assert text is not None
    g = parse_grammar(text)
    call = _call("my-tool.v2", {"x": "1"})
    assert g.accepts(call) is True
    assert parse_worker_reply(call, tools).kind == "tool_calls"
