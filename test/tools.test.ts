import { describe, it, expect } from "vitest"
import { mkdtempSync, writeFileSync, mkdirSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { extractToolCalls, stripToolTokens, formatToolResult } from "../src/tools/protocol.js"
import { StandardToolRegistry } from "../src/tools/registry.js"

function makeCtx() {
  const dir = mkdtempSync(join(tmpdir(), "tools-test-"))
  return { dir, reg: new StandardToolRegistry({ cwd: dir, allowList: ["file.read", "file.write", "file.list", "file.delete", "search.grep", "search.glob", "shell.env", "git.status", "web.fetch"] }) }
}

describe("TOOL protocol parsing", () => {
  it("extracts tool calls with JSON args", () => {
    const calls = extractToolCalls(
      "Let me check.\nTOOL file.read {\"path\":\"a.txt\"}\nTOOL search.grep {\"pattern\":\"foo\"}\nThen I will answer.",
    )
    expect(calls).toEqual([
      { name: "file.read", args: { path: "a.txt" } },
      { name: "search.grep", args: { pattern: "foo" } },
    ])
  })

  it("parses arg-less tool calls", () => {
    expect(extractToolCalls("TOOL git.status")).toEqual([{ name: "git.status", args: {} }])
  })

  it("skips malformed JSON args", () => {
    expect(extractToolCalls("TOOL file.read {not json}")).toEqual([])
  })

  it("strips tool lines from text", () => {
    expect(stripToolTokens("thinking\nTOOL file.read {\"path\":\"x\"}\nanswer")).toBe("thinking\nanswer")
  })

  it("formats tool results for the worker", () => {
    expect(formatToolResult("file.read", "hello")).toBe("tool:file.read\nhello")
  })
})

describe("StandardToolRegistry", () => {
  it("only exposes allow-listed tools", () => {
    const { reg } = makeCtx()
    expect(reg.list().sort()).toEqual(["file.delete", "file.list", "file.read", "file.write", "git.status", "search.glob", "search.grep", "shell.env", "web.fetch"])
  })

  it("rejects unknown tools", async () => {
    const { reg } = makeCtx()
    const res = await reg.execute("shell.run", { command: "ls" })
    expect(res.ok).toBe(false)
    expect(res.output).toMatch(/Unknown tool/)
  })

  it("reads and writes files inside the workspace", async () => {
    const { dir, reg } = makeCtx()
    const write = await reg.execute("file.write", { path: "sub/note.txt", content: "hello world" })
    expect(write.ok).toBe(true)
    const read = await reg.execute("file.read", { path: "sub/note.txt" })
    expect(read.ok).toBe(true)
    expect(read.output).toBe("hello world")
    const list = await reg.execute("file.list", { path: "sub" })
    expect(list.output).toContain("note.txt")
  })

  it("greps and globs the workspace", async () => {
    const { dir, reg } = makeCtx()
    writeFileSync(join(dir, "a.ts"), "const secret = 1\n")
    writeFileSync(join(dir, "b.md"), "nothing interesting here\n")
    const grep = await reg.execute("search.grep", { pattern: "secret", path: dir })
    expect(grep.ok).toBe(true)
    expect(grep.output).toContain("a.ts")
    expect(grep.output).not.toContain("b.md")
    const glob = await reg.execute("search.glob", { pattern: "*.ts" })
    expect(glob.output).toContain("a.ts")
  })

  it("truncates oversized output", async () => {
    const { dir, reg } = makeCtx()
    writeFileSync(join(dir, "big.txt"), "x".repeat(20_000))
    const res = await reg.execute("file.read", { path: "big.txt" })
    expect(res.output.length).toBeLessThan(9000)
    expect(res.output).toMatch(/truncated/)
  })

  it("shell.env never leaks secret variable names", async () => {
    const { reg } = makeCtx()
    process.env.PRIVACY_TEST_TOKEN_XYZ = "1"
    const res = await reg.execute("shell.env", {})
    expect(res.ok).toBe(true)
    expect(res.output).not.toContain("PRIVACY_TEST_TOKEN_XYZ")
  })
})

describe("shell.run allow-list", () => {
  it("denies commands outside the allow-list", async () => {
    const dir = mkdtempSync(join(tmpdir(), "tools-test-shell-"))
    const reg = new StandardToolRegistry({
      cwd: dir,
      allowList: ["shell.run"],
      shell: { allowCommands: ["ls"], allowAll: false },
    })
    const denied = await reg.execute("shell.run", { command: "rm" })
    expect(denied.ok).toBe(false)
    expect(denied.output).toMatch(/not in the allow-list/)
    const allowed = await reg.execute("shell.run", { command: "ls", args: ["-1"] })
    expect(allowed.ok).toBe(true)
  })
})

describe("web.fetch", () => {
  it("rejects non-http protocols", async () => {
    const { reg } = makeCtx()
    const res = await reg.execute("web.fetch", { url: "file:///etc/passwd" })
    expect(res.ok).toBe(false)
    expect(res.output).toMatch(/only http\(s\)/)
  })

  it("rejects hosts outside the allow-list", async () => {
    const dir = mkdtempSync(join(tmpdir(), "tools-test-web-"))
    const reg = new StandardToolRegistry({
      cwd: dir,
      allowList: ["web.fetch"],
      web: { allowedHosts: ["example.com"] },
    })
    const res = await reg.execute("web.fetch", { url: "https://evil.example.org/x" })
    expect(res.ok).toBe(false)
    expect(res.output).toMatch(/host not allowed/)
  })
})
