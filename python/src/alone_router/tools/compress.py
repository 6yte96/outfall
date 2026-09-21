"""Port of `src/tools/compress.ts` — tool-output compressor.

Big tool outputs — git diffs, file listings, grep results, logs — dominate the
worker's context window long before an LLM ever sees them. These filters shrink
that text with minimal information loss, before it re-enters the worker context.

Safe by design: detection is a cheap peek, every filter is capped, and if
compression would grow the text the original is kept. Errors never escape — a
failure falls back to the original text.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

CompressionFilter = Literal["git-diff", "listing", "grep", "dedup", "smart-truncate", "none"]

DEFAULT_MAX = 4000


def _marker(n: int) -> str:
    return f"\n... {n} lines omitted (compressed)\n"


@dataclass
class CompressionOptions:
    max_input_chars: int = DEFAULT_MAX


@dataclass
class CompressionResult:
    text: str
    filter: CompressionFilter
    saved_chars: int


_GIT_DIFF_HEAD = r"(^diff --git \S)"
_GIT_DIFF_MID = r"(^@@$|^index |^--- a\/|^\+\+\+ b\/)"
GREP_HEAD = r"^[^:\s]+:\d{1,6}:.+"
MONTHS = r"(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec|\d{4}-\d{2}-\d{2})"


def _split_lines(t: str) -> list[str]:
    return t.split("\n")


def _join_lines(ls: list[str]) -> str:
    return "\n".join(ls)


def head_tail(ls: list[str], head: int, tail: int) -> list[str]:
    if len(ls) <= head + tail:
        return ls
    return [
        *ls[:head],
        _marker(len(ls) - head - tail).strip(),
        *ls[-tail:],
    ]


def detect(text: str) -> CompressionFilter:
    head = text[:1024]
    if re.search(_GIT_DIFF_HEAD, head, re.MULTILINE) and re.search(_GIT_DIFF_MID, head, re.MULTILINE):
        return "git-diff"
    if re.search(GREP_HEAD, head, re.MULTILINE) and "\n" in head:
        return "grep"
    lines = [ln for ln in _split_lines(head) if len(ln) > 0]
    if len(lines) >= 4:
        single_token = sum(1 for ln in lines if not re.search(r"\s", ln))
        if single_token >= len(lines) // 2:
            return "listing"
        journalish = sum(1 for ln in lines if re.match(MONTHS, ln))
        if journalish >= len(lines) // 3:
            return "dedup"
        dupes = sum(1 for i in range(1, len(lines)) if lines[i] == lines[i - 1])
        if dupes >= len(lines) // 3:
            return "dedup"
    return "listing"


def filter_git_diff(text: str, max_lines: int) -> list[str]:
    out: list[str] = []
    streak = 0
    for line in _split_lines(text):
        if (
            re.search(r"^diff --git |^index |^new file |^deleted file |^rename |^--- |^\+\+\+ ", line)
            or re.search(r"^@@ ", line)
            or re.match(r"^[+-]", line)
        ):
            streak = 0
            out.append(line)
        elif re.match(r"^ ", line):
            streak += 1
            if streak <= 3:
                out.append(line)
        else:
            out.append(line)
    if len(out) > max_lines:
        head_n = int(max_lines * 0.7)
        tail_n = max_lines - head_n
        return head_tail(out, head_n, tail_n)
    return out


def filter_listing(text: str, max_lines: int) -> list[str]:
    return head_tail(_split_lines(text), max_lines, max_lines)


def filter_grep(text: str, max_lines: int) -> list[str]:
    out: list[str] = []
    lines = _split_lines(text)
    for line in lines:
        m = re.match(r"^([^:]+:\d{1,6}:)(.*)$", line)
        if m and len(m.group(2)) > 260:
            out.append(f"{m.group(1)}{m.group(2)[:260]}…")
        else:
            out.append(line)
        if len(out) >= max_lines:
            out.append(_marker(len(lines) - max_lines).strip())
            break
    return out


def filter_dedup(text: str, max_lines: int) -> list[str]:
    out: list[str] = []
    lines = _split_lines(text)
    run = 0
    prev: str | None = None

    def flush() -> None:
        nonlocal run, prev
        if prev is None:
            return
        out.append(f"[{run}x] {prev}" if run > 1 else prev)
        run = 0
        prev = None

    for line in lines:
        if line == prev:
            run += 1
        else:
            flush()
            prev = line
            run = 1
        if len(out) >= max_lines:
            flush()
            out.append(f"... {len(lines)} total lines collapsed (compressed)")
            return out
    flush()
    return out


def smart_truncate(text: str, budget: int) -> str:
    if len(text) <= budget:
        return text
    head_n = int(budget * 0.6)
    tail_n = budget - head_n
    return f"{text[:head_n]}\n... {len(text) - head_n - tail_n} chars omitted (compressed) ...\n{text[-tail_n:]}"


def compress_tool_output(text: str, options: CompressionOptions | None = None) -> CompressionResult:
    opts = options or CompressionOptions()
    threshold = opts.max_input_chars
    if len(text) <= threshold:
        return CompressionResult(text=text, filter="none", saved_chars=0)
    try:
        filter_name = detect(text)
        if filter_name == "git-diff":
            out = _join_lines(filter_git_diff(text, 400))
        elif filter_name == "grep":
            out = _join_lines(filter_grep(text, 200))
        elif filter_name == "listing":
            out = _join_lines(filter_listing(text, 60))
        elif filter_name == "dedup":
            out = _join_lines(filter_dedup(text, 200))
        else:
            out = smart_truncate(text, threshold)
        saved = len(text) - len(out)
        if saved <= 0 or out.strip() == "":
            return CompressionResult(text=text, filter="none", saved_chars=0)
        return CompressionResult(text=out, filter=filter_name, saved_chars=saved)
    except Exception:
        return CompressionResult(text=text, filter="none", saved_chars=0)


__all__ = [
    "CompressionFilter",
    "CompressionOptions",
    "CompressionResult",
    "compress_tool_output",
]
