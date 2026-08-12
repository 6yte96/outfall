import { describe, it, expect, afterEach } from "vitest"
import { mkdtempSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { main } from "../src/cli/usage.js"

const dirs: string[] = []
afterEach(() => { for (const d of dirs.splice(0)) rmSync(d, { recursive: true, force: true }) })

describe("usage command", () => {
  it("summarizes remote usage per provider with a trend", async () => {
    const dir = mkdtempSync(join(tmpdir(), "ar-usage-"))
    dirs.push(dir)
    const log = join(dir, "requests.jsonl")
    const lines = [
      { ts: "2026-08-01T10:00:00Z", kind: "remote", provider: "glm", model: "glm-4.7", tokensIn: 1000, tokensOut: 2000, cost: 0.002, latencyMs: 100, ok: true },
      { ts: "2026-08-01T11:00:00Z", kind: "remote", provider: "glm", model: "glm-4.7", tokensIn: 500, tokensOut: 500, cost: 0.001, latencyMs: 100, ok: true },
      { ts: "2026-08-01T12:00:00Z", kind: "remote", provider: "minimax", model: "m2", tokensIn: 100, tokensOut: 100, cost: 0, latencyMs: 50, ok: false },
      { ts: "2026-08-02T09:00:00Z", kind: "worker", model: "qwen", tokensIn: 200, tokensOut: 300, cost: 0, latencyMs: 10, ok: true },
    ].map(e => JSON.stringify(e)).join("\n") + "\n"
    writeFileSync(log, lines)

    const out = await capture(() => main(["--path", log]))
    expect(out).toContain("requests:    4")
    expect(out).toContain("glm: 2 calls")
    expect(out).toContain("minimax: 1 calls")
    expect(out).toContain("1 failed")
    expect(out).toContain("TREND")
    expect(out).toContain("2026-08-02")
  })

  it("handles a missing log gracefully", async () => {
    const out = await capture(() => main(["--path", "/nonexistent/requests.jsonl"]))
    expect(out).toContain("empty or missing")
    expect(out).toContain("no data")
  })
})

async function capture(fn: () => Promise<void>): Promise<string> {
  const orig = console.log
  let out = ""
  console.log = (s: unknown) => { out += String(s) + "\n" }
  try { await fn() } finally { console.log = orig }
  return out
}