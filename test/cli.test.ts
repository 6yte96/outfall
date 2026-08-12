import { describe, it, expect } from "vitest"
import { writeFileSync, mkdtempSync, rmSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { AloneRouter } from "../src/core/router.js"
import { statusText } from "../src/cli/status.js"
import { validateIssues } from "../src/cli/validate.js"
import { readAuditLog } from "../src/server/api.js"
import { FakeLocal, FakeRemote, configPath } from "./helpers.js"

describe("cli statusText", () => {
  it("renders worker, remotes, tools and cost sections", async () => {
    const local = new FakeLocal(["ok"])
    const router = await AloneRouter.init(configPath(), { local, remotes: [new FakeRemote("deepseek")] })
    const text = statusText(router)
    expect(text).toContain("WORKER")
    expect(text).toContain("fake-1.5b")
    expect(text).toContain("deepseek")
    expect(text).toContain("COST")
    expect(text).toContain("VALIDATION")
    expect(text).toContain("ok")
  })

  it("reports when no worker is loaded", async () => {
    const router = await AloneRouter.init(configPath())
    const text = statusText(router)
    expect(text).toContain("no worker loaded")
  })
})

describe("cli validateIssues", () => {
  it("flags delegation targets pointing at unconfigured providers", async () => {
    const config = configPath()
    writeFileSync(config, JSON.stringify({
      delegation: {
        targets: [{ taskPattern: "refactor", provider: "ghost", model: "x" }],
        defaults: { maxCost: 0.1, maxIterations: 3, timeoutSec: 120 },
      },
    }))
    const router = await AloneRouter.init(config)
    const issues = validateIssues(router)
    expect(issues.some(i => i.includes('"ghost"'))).toBe(true)
  })

  it("flags invalid regexes in privacy patterns and task patterns", async () => {
    const config = configPath()
    writeFileSync(config, JSON.stringify({
      privacy: {
        enabled: true,
        mode: "rewrite",
        patterns: [{ label: "broken", regex: "([", severity: "critical" }],
      },
      delegation: {
        targets: [{ taskPattern: "((", provider: "deepseek", model: "m" }],
        defaults: { maxCost: 0.1, maxIterations: 3, timeoutSec: 120 },
      },
    }))
    const router = await AloneRouter.init(config)
    const issues = validateIssues(router)
    expect(issues.some(i => i.includes("privacy pattern \"broken\""))).toBe(true)
    expect(issues.some(i => i.includes("invalid taskPattern regex"))).toBe(true)
  })

  it("warns when the privacy gate is disabled", async () => {
    const config = configPath()
    writeFileSync(config, JSON.stringify({ privacy: { enabled: false, mode: "redact" } }))
    const router = await AloneRouter.init(config)
    const issues = validateIssues(router)
    expect(issues.some(i => i.includes("privacy gate disabled"))).toBe(true)
  })

  it("passes a healthy configuration", async () => {
    const config = configPath()
    writeFileSync(config, JSON.stringify({
      providers: [{ type: "openai-compat", name: "deepseek", apiKey: "k", models: ["deepseek-chat"], enabled: true }],
      delegation: {
        targets: [{ taskPattern: "refactor", provider: "deepseek", model: "deepseek-chat" }],
        defaults: { maxCost: 0.1, maxIterations: 3, timeoutSec: 120 },
      },
      tools: { enabled: true, allowList: ["file.read"], cwd: "/tmp" },
    }))
    const router = await AloneRouter.init(config)
    expect(validateIssues(router)).toEqual([])
  })
})

describe("cli readAuditLog", () => {
  it("reads, filters and tails JSONL audit entries", async () => {
    const dir = mkdtempSync(join(tmpdir(), "cli-audit-"))
    const path = join(dir, "audit.jsonl")
    const mk = (taskId: string, outcome: string, provider: string) =>
      `${JSON.stringify({
        timestamp: "2026-07-31T10:00:00.000Z",
        taskId,
        targetProvider: provider,
        targetModel: "m",
        outcome,
        hits: [{ severity: "high", label: "email", matches: ["a@b.c"] }],
        messagesIn: 1,
        messagesOut: 1,
        charsIn: 10,
        charsOut: 8,
      })}\n`
    writeFileSync(path, mk("t-1", "pass", "deepseek") + mk("t-2", "redacted", "claude") + mk("t-3", "blocked", "deepseek"))

    const all = await readAuditLog(path, 10)
    expect(all.map(e => e.taskId)).toEqual(["t-1", "t-2", "t-3"])

    const blocked = await readAuditLog(path, 10, "blocked")
    expect(blocked.map(e => e.taskId)).toEqual(["t-3"])

    const byProvider = await readAuditLog(path, 10, undefined, "claude")
    expect(byProvider.map(e => e.taskId)).toEqual(["t-2"])

    const tail = await readAuditLog(path, 2)
    expect(tail.map(e => e.taskId)).toEqual(["t-2", "t-3"])

    expect(await readAuditLog(undefined, 10)).toEqual([])
    rmSync(dir, { recursive: true, force: true })
  })
})
