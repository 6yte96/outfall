"""A tiny GBNF recognizer — test support, not product code.

`contracts/tool_grammar.py` emits a grammar that llama.cpp will enforce, and
there is no llama.cpp in this suite (and none that runs on an AVX-only dev box
at all). Without something that can *read* the grammar, every claim about it
would be a claim about its text: "the tool name appears as a literal" is not
the same as "a call for another tool is unreachable".

So this recognizes the subset `tool_grammar` generates — literals, rule
references, character classes, groups, alternation, and `* + ?` — and the tests
use it to check the grammar against `parse_worker_reply` over a corpus. That
makes the two agree *by test* rather than by inspection.

It is not a llama.cpp implementation and does not try to be. The remaining risk
is that llama.cpp's GBNF differs from this reading somewhere, which only a run
on real hardware can settle; `docs/history/ROADMAP.md` §2 says so rather than implying
the grammar is proven end to end.

`_ends` returns the *set* of positions a rule can reach rather than the first
one, so acceptance never depends on backtracking order — the bug class that
makes hand-rolled matchers quietly wrong.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# A `type` alias is evaluated lazily, which this needs: the shape is recursive
# (a sequence holds expressions) and a plain union would have to resolve itself.
type Expr = (
    tuple[str, str]
    | tuple[str, bool, tuple[tuple[int, int], ...]]
    | tuple[str, tuple[Expr, ...]]
    | tuple[str, Expr]
)

_CLASS_ESCAPES = {"n": "\n", "r": "\r", "t": "\t", "\\": "\\", "]": "]", "-": "-", "^": "^"}
_LITERAL_ESCAPES = {"n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\"}


class GrammarError(Exception):
    """The grammar text could not be read — a malformed grammar is a failure."""


@dataclass
class Grammar:
    rules: dict[str, Expr] = field(default_factory=dict)

    # -- matching -------------------------------------------------------
    def accepts(self, text: str, *, root: str = "root") -> bool:
        """True when `root` can derive exactly `text`."""
        if root not in self.rules:
            raise GrammarError(f"no rule {root!r}")
        memo: dict[tuple[int, int], frozenset[int]] = {}
        return len(text) in self._ends(self.rules[root], 0, text, memo, set())

    def _ends(
        self,
        expr: Expr,
        pos: int,
        text: str,
        memo: dict[tuple[int, int], frozenset[int]],
        active: set[tuple[int, int]],
    ) -> frozenset[int]:
        kind = expr[0]

        if kind == "lit":
            literal = expr[1]
            assert isinstance(literal, str)
            return frozenset({pos + len(literal)}) if text.startswith(literal, pos) else frozenset()

        if kind == "class":
            negated = expr[1]
            ranges = expr[2]
            assert isinstance(negated, bool)
            assert isinstance(ranges, tuple)
            if pos >= len(text):
                return frozenset()
            code = ord(text[pos])
            inside = any(lo <= code <= hi for lo, hi in ranges)
            return frozenset({pos + 1}) if inside != negated else frozenset()

        if kind == "ref":
            name = expr[1]
            assert isinstance(name, str)
            if name not in self.rules:
                raise GrammarError(f"rule {name!r} is referenced but never defined")
            key = (id(self.rules[name]), pos)
            if key in memo:
                return memo[key]
            if key in active:
                # Left recursion: the grammars this reads have none, and
                # pretending otherwise would hang instead of failing.
                raise GrammarError(f"left recursion through {name!r}")
            active.add(key)
            try:
                result = self._ends(self.rules[name], pos, text, memo, active)
            finally:
                active.discard(key)
            memo[key] = result
            return result

        if kind == "seq":
            items = expr[1]
            assert isinstance(items, tuple)
            frontier = {pos}
            for item in items:
                nxt: set[int] = set()
                for p in frontier:
                    nxt |= self._ends(item, p, text, memo, active)
                if not nxt:
                    return frozenset()
                frontier = nxt
            return frozenset(frontier)

        if kind == "alt":
            branches = expr[1]
            assert isinstance(branches, tuple)
            out: set[int] = set()
            for branch in branches:
                out |= self._ends(branch, pos, text, memo, active)
            return frozenset(out)

        if kind in ("star", "plus", "opt"):
            inner = expr[1]
            assert not isinstance(inner, (str, bool))
            once = self._ends(inner, pos, text, memo, active)
            if kind == "opt":
                return frozenset({pos}) | once
            seen = {pos} if kind == "star" else set()
            frontier = set(once)
            seen |= frontier
            while frontier:
                nxt: set[int] = set()
                for p in frontier:
                    for q in self._ends(inner, p, text, memo, active):
                        if q not in seen and q > p:  # q > p guards an empty match
                            nxt.add(q)
                seen |= nxt
                frontier = nxt
            return frozenset(seen)

        raise GrammarError(f"unsupported expression {expr!r}")


# ---------------------------------------------------------------------------
# parsing the grammar text
# ---------------------------------------------------------------------------


class _Reader:
    def __init__(self, text: str) -> None:
        self.text = text
        self.i = 0

    def skip_space(self, *, newlines: bool = False) -> None:
        while self.i < len(self.text):
            ch = self.text[self.i]
            if ch in " \t" or (newlines and ch in "\r\n"):
                self.i += 1
            elif ch == "#":
                while self.i < len(self.text) and self.text[self.i] not in "\r\n":
                    self.i += 1
            else:
                return

    def eof(self) -> bool:
        return self.i >= len(self.text)

    def peek(self) -> str:
        return self.text[self.i] if self.i < len(self.text) else ""

    def at(self, chars: str) -> bool:
        """True when the next character is one of `chars`.

        Not `peek() in chars`: at EOF `peek()` is `""`, and `"" in "*+?"` is
        True in Python, so every grammar ending in an atom tried to read a
        postfix operator that was not there.
        """
        ch = self.peek()
        return bool(ch) and ch in chars


def parse_grammar(text: str) -> Grammar:
    """Read GBNF rule definitions into a `Grammar`."""
    grammar = Grammar()
    reader = _Reader(text)
    while True:
        reader.skip_space(newlines=True)
        if reader.eof():
            break
        name = _parse_name(reader)
        reader.skip_space()
        if not reader.text.startswith("::=", reader.i):
            raise GrammarError(f"expected '::=' after rule {name!r} at offset {reader.i}")
        reader.i += 3
        grammar.rules[name] = _parse_alt(reader)
    if not grammar.rules:
        raise GrammarError("the grammar defines no rules")
    return grammar


def _parse_name(reader: _Reader) -> str:
    start = reader.i
    while reader.i < len(reader.text) and (reader.text[reader.i].isalnum() or reader.text[reader.i] in "-_"):
        reader.i += 1
    if reader.i == start:
        raise GrammarError(f"expected a rule name at offset {start}: {reader.text[start : start + 20]!r}")
    return reader.text[start:reader.i]


def _at_rule_boundary(reader: _Reader) -> bool:
    """True when what follows is `name ::=`, i.e. the next rule, not more of this one."""
    save = reader.i
    try:
        reader.skip_space(newlines=True)
        if reader.eof():
            return True
        try:
            _parse_name(reader)
        except GrammarError:
            return False
        reader.skip_space()
        return reader.text.startswith("::=", reader.i)
    finally:
        reader.i = save


def _parse_alt(reader: _Reader) -> Expr:
    branches = [_parse_seq(reader)]
    while True:
        save = reader.i
        reader.skip_space(newlines=True)
        if reader.peek() == "|":
            reader.i += 1
            branches.append(_parse_seq(reader))
            continue
        reader.i = save
        break
    return ("alt", tuple(branches)) if len(branches) > 1 else branches[0]


def _parse_seq(reader: _Reader) -> Expr:
    items: list[Expr] = []
    while True:
        reader.skip_space(newlines=True)
        if reader.eof() or reader.at(")|"):
            break
        if _at_rule_boundary(reader):
            break
        items.append(_parse_postfix(reader))
    if not items:
        raise GrammarError(f"empty sequence at offset {reader.i}")
    return ("seq", tuple(items)) if len(items) > 1 else items[0]


def _parse_postfix(reader: _Reader) -> Expr:
    atom = _parse_atom(reader)
    while reader.at("*+?"):
        op = {"*": "star", "+": "plus", "?": "opt"}[reader.peek()]
        reader.i += 1
        atom = (op, atom)
    return atom


def _parse_atom(reader: _Reader) -> Expr:
    ch = reader.peek()
    if ch == "(":
        reader.i += 1
        inner = _parse_alt(reader)
        reader.skip_space(newlines=True)
        if reader.peek() != ")":
            raise GrammarError(f"unclosed group at offset {reader.i}")
        reader.i += 1
        return inner
    if ch == '"':
        return ("lit", _parse_literal(reader))
    if ch == "[":
        return _parse_class(reader)
    return ("ref", _parse_name(reader))


def _parse_literal(reader: _Reader) -> str:
    reader.i += 1  # opening quote
    out: list[str] = []
    while True:
        if reader.eof():
            raise GrammarError("unterminated literal")
        ch = reader.text[reader.i]
        if ch == '"':
            reader.i += 1
            return "".join(out)
        if ch == "\\":
            reader.i += 1
            esc = reader.text[reader.i]
            if esc == "x":
                out.append(chr(int(reader.text[reader.i + 1 : reader.i + 3], 16)))
                reader.i += 3
                continue
            if esc not in _LITERAL_ESCAPES:
                raise GrammarError(f"unknown escape \\{esc} in a literal")
            out.append(_LITERAL_ESCAPES[esc])
            reader.i += 1
            continue
        out.append(ch)
        reader.i += 1


def _class_char(reader: _Reader) -> int:
    ch = reader.text[reader.i]
    if ch == "\\":
        reader.i += 1
        esc = reader.text[reader.i]
        if esc == "x":
            value = int(reader.text[reader.i + 1 : reader.i + 3], 16)
            reader.i += 3
            return value
        if esc == "u":
            value = int(reader.text[reader.i + 1 : reader.i + 5], 16)
            reader.i += 5
            return value
        if esc not in _CLASS_ESCAPES:
            raise GrammarError(f"unknown escape \\{esc} in a character class")
        reader.i += 1
        return ord(_CLASS_ESCAPES[esc])
    reader.i += 1
    return ord(ch)


def _parse_class(reader: _Reader) -> Expr:
    reader.i += 1  # '['
    negated = False
    if reader.peek() == "^":
        negated = True
        reader.i += 1
    ranges: list[tuple[int, int]] = []
    first = True
    while True:
        if reader.eof():
            raise GrammarError("unterminated character class")
        if reader.peek() == "]" and not first:
            reader.i += 1
            break
        first = False
        lo = _class_char(reader)
        # `-` is a range only between two characters; `[-+]` and `[a-]` are literal.
        if reader.peek() == "-" and reader.i + 1 < len(reader.text) and reader.text[reader.i + 1] != "]":
            reader.i += 1
            hi = _class_char(reader)
            ranges.append((lo, hi))
        else:
            ranges.append((lo, lo))
    if not ranges:
        raise GrammarError("empty character class")
    return ("class", negated, tuple(ranges))


__all__ = ["Grammar", "GrammarError", "parse_grammar"]
