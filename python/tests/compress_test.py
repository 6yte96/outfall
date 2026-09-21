"""Port of `test/compress.test.ts` — tool-output compressor invariants."""

from __future__ import annotations

from alone_router.tools.compress import CompressionOptions, compress_tool_output


def test_leaves_short_outputs_untouched() -> None:
    text = "package.json\nsrc/index.ts\ntest/main.test.ts"
    r = compress_tool_output(text, CompressionOptions(max_input_chars=4000))
    assert r.filter == "none"
    assert r.text == text
    assert r.saved_chars == 0


def test_compresses_git_diffs_and_keeps_hunks_and_plus_minus_lines() -> None:
    body = "\n".join(f"+added line number {i}" for i in range(600))
    text = (
        "diff --git a/src/a.ts b/src/a.ts\nindex 111..222 100644\n"
        f"--- a/src/a.ts\n+++ b/src/a.ts\n@@ -1,3 +1,5 @@\n context\n-removed\n+added\n{body}"
    )
    r = compress_tool_output(text, CompressionOptions(max_input_chars=10))
    assert r.filter == "git-diff"
    assert r.saved_chars > 0
    assert "diff --git a/src/a.ts" in r.text
    assert "-removed" in r.text
    assert "+added" in r.text
    assert "omitted (compressed)" in r.text


def test_crops_grep_results_and_truncates_long_result_lines() -> None:
    lines = "\n".join(f"src/index.ts:{i}:export const fn{i} = " + "x" * 500 for i in range(300))
    r = compress_tool_output(lines, CompressionOptions(max_input_chars=10))
    assert r.filter == "grep"
    assert r.saved_chars > 0
    assert "…" in r.text
    assert len(r.text) < len(lines)


def test_keeps_head_and_tail_of_find_listings() -> None:
    text = "\n".join(f"./node_modules/pkg{i}/index.js" for i in range(500))
    r = compress_tool_output(text, CompressionOptions(max_input_chars=10))
    assert r.filter == "listing"
    assert "./node_modules/pkg0/index.js" in r.text
    assert "./node_modules/pkg499/index.js" in r.text
    assert "omitted (compressed)" in r.text


def test_collapses_repeated_log_lines() -> None:
    lines = "\n".join("Dec 05 12:00:00 host worker[123]: retry in 5s" for _ in range(300))
    r = compress_tool_output(lines, CompressionOptions(max_input_chars=10))
    assert r.filter == "dedup"
    assert r.saved_chars > 0
    assert "[" in r.text


def test_never_grows_output_and_survives_garbage_input() -> None:
    text = "x\n" * 2000
    r = compress_tool_output(text, CompressionOptions(max_input_chars=100))
    assert len(r.text) <= len(text)
    assert r.saved_chars >= 0
    r2 = compress_tool_output("\u0000\u0001 garbage ", CompressionOptions(max_input_chars=1))
    assert r2.text == "\u0000\u0001 garbage "
