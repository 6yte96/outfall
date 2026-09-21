"""Port of `test/tools.test.ts` — TOOL protocol + StandardToolRegistry behaviour."""

from __future__ import annotations

import os

import httpx
import respx

from alone_router.tools.protocol import extract_tool_calls, format_tool_result, strip_tool_tokens
from alone_router.tools.registry import StandardToolRegistry, ToolRegistryOptions
from alone_router.tools.shell import ShellConfig
from alone_router.tools.web import WebOptions


def make_ctx(tmp_path, allow_list=None):
    allow_list = allow_list or [
        "file.read",
        "file.write",
        "file.list",
        "file.delete",
        "search.grep",
        "search.glob",
        "shell.env",
        "git.status",
        "web.fetch",
    ]
    reg = StandardToolRegistry(ToolRegistryOptions(cwd=str(tmp_path), allow_list=allow_list))
    return reg


def test_extracts_tool_calls_with_json_args() -> None:
    text = 'Let me check.\nTOOL file.read {"path":"a.txt"}\nTOOL search.grep {"pattern":"foo"}\nThen I will answer.'
    calls = extract_tool_calls(text)
    assert [c.name for c in calls] == ["file.read", "search.grep"]
    assert calls[0].args == {"path": "a.txt"}
    assert calls[1].args == {"pattern": "foo"}


def test_parses_arg_less_tool_calls() -> None:
    calls = extract_tool_calls("TOOL git.status")
    assert calls == [("git.status", {})] or (calls[0].name == "git.status" and calls[0].args == {})


def test_parses_argless_tool_call_plain() -> None:
    calls = extract_tool_calls("TOOL git.status")
    assert calls[0].name == "git.status"
    assert calls[0].args == {}


def test_skips_malformed_json_args() -> None:
    assert extract_tool_calls("TOOL file.read {not json}") == []


def test_strips_tool_lines() -> None:
    assert strip_tool_tokens('thinking\nTOOL file.read {"path":"x"}\nanswer') == "thinking\nanswer"


def test_formats_tool_result() -> None:
    assert format_tool_result("file.read", "hello") == "tool:file.read\nhello"


def test_only_exposes_allow_listed_tools(tmp_path) -> None:
    reg = make_ctx(tmp_path)
    assert sorted(reg.list()) == [
        "file.delete",
        "file.list",
        "file.read",
        "file.write",
        "git.status",
        "search.glob",
        "search.grep",
        "shell.env",
        "web.fetch",
    ]


async def test_rejects_unknown_tools(tmp_path) -> None:
    reg = make_ctx(tmp_path)
    res = await reg.execute("shell.run", {"command": "ls"})
    assert res.ok is False
    assert "Unknown tool" in res.output


async def test_reads_and_writes_files_inside_workspace(tmp_path) -> None:
    reg = make_ctx(tmp_path)
    write = await reg.execute("file.write", {"path": "sub/note.txt", "content": "hello world"})
    assert write.ok is True
    read = await reg.execute("file.read", {"path": "sub/note.txt"})
    assert read.ok is True
    assert read.output == "hello world"
    listing = await reg.execute("file.list", {"path": "sub"})
    assert "note.txt" in listing.output


async def test_greps_and_globs_workspace(tmp_path) -> None:
    (tmp_path / "a.ts").write_text("const secret = 1\n")
    (tmp_path / "b.md").write_text("nothing interesting here\n")
    reg = make_ctx(tmp_path)
    grep = await reg.execute("search.grep", {"pattern": "secret", "path": str(tmp_path)})
    assert grep.ok is True
    assert "a.ts" in grep.output
    assert "b.md" not in grep.output
    glob = await reg.execute("search.glob", {"pattern": "*.ts"})
    assert "a.ts" in glob.output


async def test_truncates_oversized_output(tmp_path) -> None:
    (tmp_path / "big.txt").write_text("x" * 20_000)
    reg = make_ctx(tmp_path)
    res = await reg.execute("file.read", {"path": "big.txt"})
    assert len(res.output) < 9000
    assert "truncated" in res.output


async def test_shell_env_never_leaks_secret_variable_names(tmp_path) -> None:
    os.environ["PRIVACY_TEST_TOKEN_XYZ"] = "1"
    reg = make_ctx(tmp_path)
    res = await reg.execute("shell.env", {})
    assert res.ok is True
    assert "PRIVACY_TEST_TOKEN_XYZ" not in res.output


async def test_shell_run_allow_list(tmp_path) -> None:
    reg = StandardToolRegistry(
        ToolRegistryOptions(cwd=str(tmp_path), allow_list=["shell.run"], shell=ShellConfig(allow_commands=["ls"]))
    )
    denied = await reg.execute("shell.run", {"command": "rm"})
    assert denied.ok is False
    assert "not in the allow-list" in denied.output
    allowed = await reg.execute("shell.run", {"command": "ls", "args": ["-1"]})
    assert allowed.ok is True


async def test_web_fetch_rejects_non_http(tmp_path) -> None:
    reg = make_ctx(tmp_path)
    res = await reg.execute("web.fetch", {"url": "file:///etc/passwd"})
    assert res.ok is False
    assert "only http(s)" in res.output


async def test_web_fetch_rejects_host_outside_allow_list(tmp_path) -> None:
    reg = StandardToolRegistry(
        ToolRegistryOptions(
            cwd=str(tmp_path),
            allow_list=["web.fetch"],
            web=WebOptions(allowed_hosts=["example.com"]),
        )
    )
    res = await reg.execute("web.fetch", {"url": "https://evil.example.org/x"})
    assert res.ok is False
    assert "host not allowed" in res.output


async def test_web_fetch_allows_listed_host(tmp_path) -> None:
    reg = StandardToolRegistry(
        ToolRegistryOptions(
            cwd=str(tmp_path),
            allow_list=["web.fetch"],
            web=WebOptions(allowed_hosts=["example.com"]),
        )
    )
    with respx.mock:
        respx.get("https://example.com/x").mock(return_value=httpx.Response(200, text="page body"))
        res = await reg.execute("web.fetch", {"url": "https://example.com/x"})
    assert res.ok is True
    assert res.output == "page body"


async def test_file_tools_cannot_escape_workspace(tmp_path) -> None:
    reg = make_ctx(tmp_path)
    outside = tmp_path.parent / "secret.txt"
    outside.write_text("nope")
    escaped = await reg.execute("file.read", {"path": str(outside)})
    assert escaped.ok is False
    assert "escapes workspace" in escaped.output
    tilde = await reg.execute("file.read", {"path": "~/.ssh/id_rsa"})
    assert tilde.ok is False
    rel = await reg.execute("file.read", {"path": "../secret.txt"})
    assert rel.ok is False


async def test_approval_required_tools_denied_when_auto_approve_false(tmp_path) -> None:
    reg = StandardToolRegistry(
        ToolRegistryOptions(
            cwd=str(tmp_path),
            allow_list=["file.write", "file.delete", "shell.run"],
            auto_approve=False,
            shell=ShellConfig(allow_commands=["ls"]),
        )
    )
    write = await reg.execute("file.write", {"path": "x.txt", "content": "hi"})
    assert write.ok is False
    assert "approval" in write.output
    delete = await reg.execute("file.delete", {"path": "x.txt"})
    assert delete.ok is False
    run = await reg.execute("shell.run", {"command": "ls"})
    assert run.ok is False


async def test_shell_run_rejects_metacharacters_even_with_allow_all(tmp_path) -> None:
    reg = StandardToolRegistry(
        ToolRegistryOptions(
            cwd=str(tmp_path),
            allow_list=["shell.run"],
            shell=ShellConfig(allow_commands=[], allow_all=True),
        )
    )
    res = await reg.execute("shell.run", {"command": "ls; rm -rf /"})
    assert res.ok is False
    assert "metacharacters" in res.output or "not allowed" in res.output


async def test_web_fetch_blocks_loopback_and_redirects(tmp_path) -> None:
    reg = StandardToolRegistry(ToolRegistryOptions(cwd=str(tmp_path), allow_list=["web.fetch"]))
    loopback = await reg.execute("web.fetch", {"url": "http://127.0.0.1/"})
    assert loopback.ok is False
    assert "host not allowed" in loopback.output
    meta = await reg.execute("web.fetch", {"url": "http://169.254.169.254/latest/meta-data"})
    assert meta.ok is False

    allowed = StandardToolRegistry(
        ToolRegistryOptions(
            cwd=str(tmp_path),
            allow_list=["web.fetch"],
            web=WebOptions(allowed_hosts=["example.com"]),
        )
    )
    with respx.mock:
        respx.get("https://example.com/open").mock(
            return_value=httpx.Response(302, headers={"location": "http://127.0.0.1/secret"})
        )
        bounced = await allowed.execute("web.fetch", {"url": "https://example.com/open"})
    assert bounced.ok is False
    assert "host not allowed" in bounced.output


def test_glob_to_regexp_matches(tmp_path) -> None:
    from alone_router.tools.search import glob_to_regexp

    assert glob_to_regexp("*.ts").search("a.ts")
    assert not glob_to_regexp("*.ts").search("nested/a.ts")
    assert glob_to_regexp("**/a.ts").search("nested/x/a.ts")
