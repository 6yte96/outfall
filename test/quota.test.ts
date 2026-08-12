import { describe, it, expect, afterEach } from "vitest"
import { mkdtempSync, rmSync, writeFileSync, readFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { QuotaTracker } from "../src/core/quota.js"

const dirs: string[] = []
function storePath() {
  const dir = mkdtempSync(join(tmpdir(), "quota-"))
  dirs.push(dir)
  return join(dir, "quota.json")
}
afterEach(() => { for (const d of dirs.splice(0)) rmSync(d, { recursive: true, force: true }) })

describe("QuotaTracker windows", () => {
  it("resets daily windows at the configured local time", async () => {
    const path = storePath()
    const t = await QuotaTracker.load({
      storePath: path,
      quotas: { glm: { window: "daily", tokenLimit: 1000, resetTime: "00:00" } },
    })
    t.record("glm", 600)
    let s = t.state("glm")!
    expect(s.used).toBe(600)
    expect(s.remaining).toBe(400)
    expect(s.exhausted).toBe(false)
    expect(s.percentUsed).toBe(60)

    t.record("glm", 500)
    s = t.state("glm")!
    expect(s.exhausted).toBe(true)
    expect(s.remaining).toBe(0)
    expect(t.states()).toHaveLength(1)

    // Simulate the window rolling over by writing a stale start into the store.
    const stale = { providers: { glm: { startAt: Date.now() - 2 * 24 * 3600 * 1000, used: 9000 } } }
    writeFileSync(path, JSON.stringify(stale))
    const t2 = await QuotaTracker.load({ storePath: path, quotas: { glm: { window: "daily", tokenLimit: 1000, resetTime: "00:00" } } })
    expect(t2.state("glm")!.used).toBe(0)
    expect(t2.state("glm")!.exhausted).toBe(false)
    expect(t2.state("glm")!.resetsAt).toBeDefined()
  })

  it("groups 5h windows into fixed epochs", async () => {
    const t = await QuotaTracker.load({
      storePath: storePath(),
      quotas: { mm: { window: "5h", tokenLimit: 500 } },
    })
    t.record("mm", 500)
    expect(t.state("mm")!.exhausted).toBe(true)
    const epoch = Math.floor(Date.now() / (5 * 3600 * 1000)) * (5 * 3600 * 1000)
    expect(t.state("mm")!.resetsAt).toBe(new Date(epoch + 5 * 3600 * 1000).toISOString())
  })

  it("persists usage across instances", async () => {
    const path = storePath()
    const t = await QuotaTracker.load({ storePath: path, quotas: { op: { window: "5h", tokenLimit: 1000 } } })
    t.record("op", 300)
    await t.flush()

    const raw = JSON.parse(readFileSync(path, "utf-8"))
    expect(raw.providers.op.used).toBe(300)

    const t2 = await QuotaTracker.load({ storePath: path, quotas: { op: { window: "5h", tokenLimit: 1000 } } })
    expect(t2.state("op")!.used).toBe(300)
  })

  it("ignores providers without a configured quota and survives corrupt store", async () => {
    const path = storePath()
    writeFileSync(path, "not json{")
    const t = await QuotaTracker.load({ storePath: path, quotas: {} })
    t.record("ghost", 500)
    expect(t.state("ghost")).toBeNull()
    expect(t.states()).toHaveLength(0)
    expect(t.state("ghost")?.exhausted ?? false).toBe(false)
  })
})