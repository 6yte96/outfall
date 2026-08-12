import { describe, it, expect } from "vitest"
import { writeFileSync, mkdtempSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { AloneRouter } from "../src/core/router.js"
import { FakeLocal, FakeRemote, configPath } from "./helpers.js"

function withTools(tools: Record<string, unknown>, dir: string): string {
  const config = configPath()
  writeFileSync(config, JSON.stringify({
    tools: { enabled: true, allowList: ["file.read", "file.write", "file.list", "search.grep"], cwd: dir, ...tools },
  }))
  return config
}

describe("AloneRouter tool loop", () => {
  it("executes tool calls and feeds results back to the worker", async () => {
    const dir = mkdtempSync(join(tmpdir(), "router-tools-"))
    const local = new FakeLocal([
      'TOOL file.write {"path":"greeting.txt","content":"hello from the worker"}',
      "done",
    ])
    const router = await AloneRouter.init(withTools({}, dir), { local })

    const res = await router.chat("write a greeting file")

    expect(res.text).toBe("done")
    const toolCalls = res.events.filter(e => e.type === "tool_call")
    expect(toolCalls).toHaveLength(1)
    expect(toolCalls[0].data).toMatchObject({ name: "file.write" })
    const toolResults = res.events.filter(e => e.type === "tool_result")
    expect(toolResults[0].data).toMatchObject({ name: "file.write", ok: true })
    expect(local.promptHistory.at(-1)?.some(m => m.role === "tool" && m.content.includes("tool:file.write"))).toBe(true)
    expect(require("node:fs").readFileSync(join(dir, "greeting.txt"), "utf-8")).toBe("hello from the worker")
  })

  it("lets the worker chain multiple tool calls across iterations", async () => {
    const dir = mkdtempSync(join(tmpdir(), "router-tools-"))
    const local = new FakeLocal([
      'TOOL file.write {"path":"a.txt","content":"42"}',
      'TOOL file.read {"path":"a.txt"}',
      "the value is 42",
    ])
    const router = await AloneRouter.init(withTools({}, dir), { local })

    const res = await router.chat("store 42 and read it back")

    expect(res.text).toBe("the value is 42")
    expect(res.events.filter(e => e.type === "tool_call")).toHaveLength(2)
    expect(res.costTracker.summary().worker.calls).toBe(3)
  })

  it("returns an error when the worker requests tools but the tool engine is disabled", async () => {
    const local = new FakeLocal(["TOOL shell.run {\"command\":\"ls\"}"])
    const config = configPath()
    writeFileSync(config, JSON.stringify({ tools: { enabled: false, allowList: [], cwd: "/tmp" } }))
    const router = await AloneRouter.init(config, { local })

    const res = await router.chat("list my directory")

    expect(res.text).toMatch(/no tools are enabled/)
    expect(res.events.some(e => e.type === "error")).toBe(true)
  })

  it("feeds unknown-tool results back to the worker so it can adapt", async () => {
    const dir = mkdtempSync(join(tmpdir(), "router-tools-"))
    const local = new FakeLocal([
      'TOOL shell.run {"command":"ls"}',
      "shell isn't available, but that's fine",
    ])
    const router = await AloneRouter.init(withTools({}, dir), { local })

    const res = await router.chat("list my directory")

    expect(res.text).toBe("shell isn't available, but that's fine")
    const last = local.promptHistory.at(-1)
    expect(last?.some(m => m.role === "tool" && m.content.includes("Unknown tool: shell.run"))).toBe(true)
  })

  it("still answers directly when no tools are requested", async () => {
    const dir = mkdtempSync(join(tmpdir(), "router-tools-"))
    const local = new FakeLocal(["plain answer"])
    const router = await AloneRouter.init(withTools({}, dir), { local })

    const res = await router.chat("hi")

    expect(res.text).toBe("plain answer")
    expect(res.events.filter(e => e.type === "tool_call")).toHaveLength(0)
  })
})

describe("AloneRouter privacy gate", () => {
  it("sanitizes outbound delegation content before it reaches the remote", async () => {
    const local = new FakeLocal(["DELEGATE research needed"])
    const remote = new FakeRemote("claude")
    const router = await AloneRouter.init(configPath(), { local, remotes: [remote] })

    const res = await router.chat("analyze this contract: contact alice@corp.com")

    expect(res.text).toBe("fake remote answer")
    const sanitized = res.events.find(e => e.type === "privacy_sanitized")
    expect(sanitized).toBeDefined()
    expect(sanitized?.data).toMatchObject({ outcome: "redacted" })
    const sent = remote.calls[0].messages.map(m => m.content).join("\n")
    expect(sent).not.toContain("alice@corp.com")
    expect(sent).toContain("[REDACTED:email]")
  })

  it("blocks the outbound call when critical info cannot be sanitized", async () => {
    const local = new FakeLocal(["DELEGATE check my key"])
    const remote = new FakeRemote("claude")
    const router = await AloneRouter.init(configPath(), { local, remotes: [remote] })

    const res = await router.chat("is my aws key AKIAIOSFODNN7EXAMPLE valid?")

    expect(res.text).toMatch(/blocked/)
    expect(remote.calls).toHaveLength(0)
    expect(res.events.some(e => e.type === "error" && e.data.error.match(/blocked/))).toBe(true)
  })

  it("skips the privacy gate in legacy mode", async () => {
    const local = new FakeLocal(["DELEGATE research needed"])
    const remote = new FakeRemote("claude")
    const config = configPath()
    writeFileSync(config, JSON.stringify({ legacyDelegation: true }))
    const router = await AloneRouter.init(config, { local, remotes: [remote] })

    const res = await router.chat("analyze this: contact alice@corp.com")

    expect(res.text).toBe("fake remote answer")
    expect(res.events.some(e => e.type === "privacy_sanitized")).toBe(false)
    const sent = remote.calls[0].messages.map(m => m.content).join("\n")
    expect(sent).toContain("alice@corp.com")
  })
})
