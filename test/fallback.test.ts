import { describe, it, expect, afterEach } from "vitest"
import { writeFileSync, mkdtempSync, rmSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { RemoteProviderRegistry } from "../src/providers/registry.js"
import type { IRemoteProvider, ProviderCallResult } from "../src/providers/remote/types.js"
import { AloneRouter } from "../src/core/router.js"
import { FakeLocal, configPath } from "./helpers.js"

const dirs: string[] = []
afterEach(() => { for (const d of dirs.splice(0)) rmSync(d, { recursive: true, force: true }) })

class FlakyRemote implements IRemoteProvider {
  readonly type = "openai-compat"
  readonly name: string
  calls = 0
  constructor(name: string, readonly failFirst = 1) { this.name = name }
  async call(model: string): Promise<ProviderCallResult> {
    this.calls++
    if (this.calls <= this.failFirst) throw new Error("boom (rate limited)")
    return { content: `ok from ${this.name}`, model, tokensIn: 10, tokensOut: 5, cost: 0.001, latencyMs: 1 }
  }
}

describe("RemoteProviderRegistry multi-account", () => {
  it("exposes account labels and a call facade", () => {
    const reg = new RemoteProviderRegistry()
    reg.register({
      type: "openai-compat",
      name: "api",
      apiKey: "unused",
      models: ["m"],
      enabled: true,
      accounts: [
        { name: "acct-a", apiKey: "a" },
        { name: "acct-b", apiKey: "b" },
      ],
    })
    expect(reg.accounts("api")).toEqual(["api#1", "acct-a", "acct-b"])
    expect(reg.list()).toEqual(["api"])
    expect(reg.get("api")?.name).toBe("api")
    expect(reg.get("missing")).toBeUndefined()
  })
})

describe("delegation fallback chains", () => {
  it("fails over to the target's fallback when the primary errors", async () => {
    const primary = new FlakyRemote("primary", 1)
    const backup = new FlakyRemote("backup", 0)
    const router = await AloneRouter.init(configPath(), { remotes: [primary, backup] })
    router.config.delegation.targets = [{
      taskPattern: "complex",
      provider: "primary",
      model: "p",
      fallback: [{ provider: "backup", model: "b" }],
    }]

    const res = await router.chat("complex thing")
    expect(primary.calls).toBe(1)
    expect(backup.calls).toBe(1)
    expect(res.text).toContain("ok from backup")
    expect(res.events.some(e => e.type === "fallback")).toBe(true)
    await router.stop()
  })

  it("falls to the global fallback chain when the target errors too", async () => {
    const a = new FlakyRemote("tier-a", 1)
    const b = new FlakyRemote("tier-b", 1)
    const c = new FlakyRemote("tier-c", 0)
    const router = await AloneRouter.init(configPath(), { remotes: [a, b, c] })
    router.config.delegation.targets = [{
      taskPattern: "code review",
      provider: "tier-a",
      model: "a",
    }]
    router.config.delegation.fallback = [
      { provider: "tier-b", model: "b" },
      { provider: "tier-c", model: "c" },
    ]

    const res = await router.chat("please code review")
    expect(a.calls).toBe(1)
    expect(b.calls).toBe(1)
    expect(c.calls).toBe(1)
    expect(res.text).toContain("ok from tier-c")
    expect(res.events.filter(e => e.type === "fallback")).toHaveLength(2)
    await router.stop()
  })

  it("skips quota-exhausted providers before calling them", async () => {
    const remote = new FlakyRemote("quota-provider", 0)
    const router = await AloneRouter.init(configPath(), { remotes: [remote] })
    router.quota.setQuotas({ "quota-provider": { window: "daily", tokenLimit: 100 } })
    router.quota.record("quota-provider", 100)

    const res = await router.chat("will be skipped")
    expect(remote.calls).toBe(0)
    expect(res.events.some(e => e.type === "quota_skip")).toBe(true)
    expect(res.text).toContain("Delegation failed")
    await router.stop()
  })

  it("records remote usage against quotas on success", async () => {
    const remote = new FlakyRemote("metered", 0)
    const router = await AloneRouter.init(configPath(), { remotes: [remote] })
    router.quota.setQuotas({ metered: { window: "daily", tokenLimit: 1000 } })
    router.config.delegation.fallback = [{ provider: "metered", model: "m" }]

    await router.chat("billing check")
    expect(router.quota.state("metered")!.used).toBeGreaterThan(0)
    await router.stop()
  })
})

describe("tool output compression in the worker loop", () => {
  it("emits a compression event and shrinks oversized file reads", async () => {
    const dir = mkdtempSync(join(tmpdir(), "ar-compress-"))
    dirs.push(dir)
    const bigFile = join(dir, "listing.txt")
    writeFileSync(bigFile, Array.from({ length: 400 }, (_, i) => `./module-${i}/src/index.ts`).join("\n"))

    const router = await AloneRouter.init(configPath(), {
      local: new FakeLocal([
        `TOOL file.read {"path":"${bigFile}"}`,
        "Answer: done",
      ]),
    })
    router.config.tools = {
      enabled: true,
      allowList: ["file.read"],
      cwd: dir,
      compression: { enabled: true, maxInputChars: 50 },
    }
    await router.applyConfig({ tools: router.config.tools })

    const res = await router.chat("read the file")
    const comp = res.events.find(e => e.type === "compression") as { data: { filter: string; savedChars: number } } | undefined
    expect(comp).toBeDefined()
    expect(comp!.data.filter).toBe("listing")
    expect(comp!.data.savedChars).toBeGreaterThan(0)
    const stats = router.compressionStats()
    expect(stats.calls).toBe(1)
    expect(stats.savedChars).toBe(comp!.data.savedChars)
    await router.stop()
  })
})