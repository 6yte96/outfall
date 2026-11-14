"""A GBNF grammar that makes a malformed tool call unexpressible.

Phase 2 (docs/history/ROADMAP.md §2) starts here rather than with the fine-tune,
because the measured failure is a *shape* failure and a grammar removes a shape
failure for free. Of eleven call rows in the baseline, six were a correct call
followed by a **fabricated tool result** — the parser refuses those, because a
call counts only when it is the whole reply (docs/WORKER-CONTRACT.md §5). No
amount of training data fixes that as cheaply as making it ungrammatical.

What the grammar constrains, and why each one maps to a measured rate:

* **The call is terminal.** `root` commits to either a call or prose on the
  first non-space character, and the call branch ends at `<|/tool_call|>`. A
  model cannot append a result, an explanation, or a second thought to a call
  it has just made. This is the six-of-eleven failure.
* **`name` is a literal alternation of the tools actually offered.** A call for
  a tool nobody offered becomes unreachable instead of merely being rejected
  later — that is `six_tool_call%`, the right tool out of six.
* **Argument *keys* come from that tool's own schema**, correlated with the
  name rather than pooled across tools. The worker used to guess key names when
  it did not know them; now an invented key cannot be emitted. That is the
  input half of `exact_call%`.
* **The constrained form is a bare JSON array — the one the dataset trains.**
  This is the shape `tools/rewrite_dataset/build.py` writes as the target for
  every `tool_call` row, and it is that shape for a reason the protocol module
  records: both runtimes *hide generated special tokens from returned text*, so
  a model emitting `<|tool_call|>` produces a reply with the tag stripped and
  the parser sees the bare array regardless. A grammar demanding the tagged
  form would therefore fight the weights and depend on whether special tokens
  survive detokenisation — two ways to be wrong at once. The grammar follows
  the dataset, so the constraint and the training agree.

What it deliberately does **not** constrain, by default: whether this turn
should be a call at all. The worker's prose turns are half the contract —
`no_tool_needed` and `tool_absent` are failures when they produce a call — so
prose stays reachable and the decision stays the model's. A grammar that forced
a call would buy `six_tool_call%` by destroying the other rates, which the
release bar exists to prevent.

Two caller decisions may narrow that, and only those: `tool_choice: "required"`
removes the prose branch, and `parallel_tool_calls: false` admits exactly one
call. Both are the request's own words, not the router guessing what the model
should do.

Two known constraints, stated rather than discovered later:

* prose cannot *start* with `<`, `[` or `{`. `[` and `{` are what make the call
  branch exclusive and therefore terminal; `<` is excluded as well so a tagged
  span cannot open a reply, which would otherwise let a model emit a tagged
  call plus a fabricated result and have the parser read the whole thing as
  prose — the failure this module exists to remove, coming back through a side
  door. All three are fine anywhere after the first character, and a reply may
  start with a backtick, so a fenced code block as an answer still works.
* required arguments are not enforced. Requiring them means enumerating key
  permutations, which is exponential in a schema's size; the parser and the
  harness both validate arguments anyway. Keys are constrained, presence is not.

Everything here is pure, and the rules are generated from the same
`bare_definitions` the prompt renderer uses, so the grammar and the bytes the
model sees cannot describe different tools.
"""

from __future__ import annotations

from typing import Any

from outfall.contracts.worker_protocol import bare_definitions

#: Characters prose may not begin with. `[` and `{` open the call form the
#: grammar constrains, so excluding them is what makes the call branch
#: exclusive and therefore terminal. `<` opens a tagged span, which the parser
#: also reads as a call — allowing prose to start with one would reopen the
#: call-plus-fabricated-result failure. A backtick is *not* here: a fenced
#: block is a legitimate way to begin an answer, and a fenced call with a tail
#: is read as text by the parser anyway.
CALL_OPENERS = "<[{"

#: The JSON value rules, verbatim. Standard GBNF, written out rather than
#: generated so the grammar text is stable and diffable.
_JSON_RULES = """
value   ::= object | array | string | number | "true" | "false" | "null"
object  ::= "{" ws ( string ws ":" ws value ( ws "," ws string ws ":" ws value )* ws )? "}"
array   ::= "[" ws ( value ( ws "," ws value )* ws )? "]"
string  ::= "\\"" char* "\\""
char    ::= [^"\\\\] | "\\\\" escape
escape  ::= ["\\\\/bfnrt] | "u" hex hex hex hex
hex     ::= [0-9a-fA-F]
number  ::= "-"? int frac? exp?
int     ::= "0" | [1-9] [0-9]*
frac    ::= "." [0-9]+
exp     ::= [eE] [-+]? [0-9]+
ws      ::= [ \\t\\n\\r]*
"""


def gbnf_literal(text: str) -> str:
    """A Python string as a GBNF double-quoted literal."""
    out = text.replace("\\", "\\\\").replace('"', '\\"')
    out = out.replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t")
    return f'"{out}"'


def _property_names(parameters: Any) -> list[str] | None:
    """Argument keys a tool's schema declares, in schema order.

    Three outcomes, and the difference matters:

    * a list of keys — constrain argument keys to exactly those;
    * an empty list — no arguments, so `{}` is the only valid value. Note that
      `bare_definitions` normalises a *missing* `parameters` to
      ``{"type": "object", "properties": {}}``, so this case also covers a tool
      that declared nothing. That is deliberate: the prompt the model reads is
      rendered from the same normalised definition, so it has already been told
      the tool takes no arguments, and the grammar agreeing with the prompt is
      exactly the property this module is for;
    * `None` — `properties` is present but not readable as an object. Leave
      arguments unconstrained rather than blocking a tool over a malformed
      schema we did not write.
    """
    if not isinstance(parameters, dict):
        return None
    props = parameters.get("properties")
    if not isinstance(props, dict):
        return None
    return [name for name in props if isinstance(name, str) and name]


def tool_call_grammar(
    tools: Any,
    *,
    require_call: bool = False,
    max_calls: int | None = None,
) -> str | None:
    """A GBNF grammar for one worker turn, or None if no tools were offered.

    None rather than a permissive grammar: with no tools there is no call to
    shape, and sending a grammar that only admits prose would be a constraint
    with no purpose and a new way to be wrong.

    ``require_call`` is the caller's ``tool_choice: "required"``: the prose
    branch is removed, so this turn cannot end without a call. ``max_calls`` is
    the caller's ``parallel_tool_calls: false``: the array admits exactly one
    call. Both are requests the harness made, not guesses about what the model
    should do; a caller that says neither keeps the original two branches.
    """
    definitions = bare_definitions(tools)
    if not definitions:
        return None

    call_rule = (
        'tool-call ::= "[" ws call ws "]" ws'
        if max_calls == 1
        else 'tool-call ::= "[" ws call ( ws "," ws call )* ws "]" ws'
    )
    root = "root ::= ws tool-call" if require_call else "root ::= ws ( tool-call | prose )"
    lines: list[str] = [
        "# Generated by outfall.contracts.tool_grammar — one worker turn.",
        "# A call is the whole reply: nothing can follow the closing bracket.",
        "",
        root,
        "",
        # A bare JSON array: the target `build.py` trains for every tool_call
        # row, and what the parser sees even when the model emits the tags.
        call_rule,
        "",
        "call ::= " + " | ".join(f"call-{i}" for i in range(len(definitions))),
        "",
    ]

    for i, definition in enumerate(definitions):
        name_literal = gbnf_literal(f'"{definition["name"]}"')
        lines.append(
            f"call-{i} ::= \"{{\" ws {gbnf_literal('"name"')} ws \":\" ws {name_literal} "
            f"ws \",\" ws {gbnf_literal('"arguments"')} ws \":\" ws args-{i} ws \"}}\""
        )

    lines.append("")
    for i, definition in enumerate(definitions):
        keys = _property_names(definition.get("parameters"))
        if keys is None:
            # Schema unreadable: any JSON object, rather than blocking the tool.
            lines.append(f"args-{i} ::= object")
            continue
        if not keys:
            # The schema says this tool takes no arguments, so `{}` is the only
            # valid value. Falling back to `object` here would let the model
            # invent arguments for a tool that has none.
            lines.append(f'args-{i} ::= "{{" ws "}}"')
            continue
        lines.append(f'args-{i} ::= "{{" ws ( kv-{i} ( ws "," ws kv-{i} )* ws )? "}}"')
        lines.append(f"kv-{i} ::= key-{i} ws \":\" ws value")
        lines.append(f"key-{i} ::= " + " | ".join(gbnf_literal(f'"{k}"') for k in keys))

    if require_call:
        lines += ["", _JSON_RULES.strip(), ""]
        return "\n".join(lines)

    # Prose: anything that does not open a call form. The first character is
    # what makes the branches exclusive; after that everything is allowed.
    lines += [
        "",
        "prose ::= prose-head prose-tail",
        f"prose-head ::= [^{CALL_OPENERS} \\t\\n\\r]",
        "prose-tail ::= [^\\x00]*",
        _JSON_RULES.strip(),
        "",
    ]
    return "\n".join(lines)


__all__ = ["CALL_OPENERS", "gbnf_literal", "tool_call_grammar"]
