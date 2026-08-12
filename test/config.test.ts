import { describe, it, expect, afterEach } from "vitest"
import { mkdtempSync, rmSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { ConfigManager } from "../src/core/config.js"

describe("ConfigManager", () => {
  let dir: string
  afterEach(() => { if (dir) rmSync(dir, { recursive: true, force: true }) })

  it("loads defaults when no config exists", async () => {
    const cfg = await ConfigManager.load(join(tmpdir(), `nonexistent-${Date.now()}.json`))
    expect(cfg.local.provider).toBe("ollama")
    expect(cfg.local.modelPath).toBe("qwen2.5:3b")
    expect(cfg.providers).toEqual([])
    expect(cfg.delegation.defaults.maxIterations).toBe(3)
    expect(cfg.hasRemoteProviders).toBe(false)
  })

  it("loads and merges a partial config file", async () => {
    dir = mkdtempSync(join(tmpdir(), "alone-router-"))
    const path = join(dir, "config.json")
    const { writeFileSync } = await import("node:fs")
    writeFileSync(path, JSON.stringify({
      local: { modelPath: "llama3.2:1b" },
      delegation: { defaults: { maxCost: 0.5 } },
    }))

    const cfg = await ConfigManager.load(path)
    expect(cfg.local.modelPath).toBe("llama3.2:1b")
    expect(cfg.local.provider).toBe("ollama")
    expect(cfg.delegation.defaults.maxCost).toBe(0.5)
    expect(cfg.delegation.defaults.maxIterations).toBe(3)
  })

  it("adds and removes providers", async () => {
    const cfg = await ConfigManager.load(join(tmpdir(), `nonexistent-${Date.now()}.json`))
    cfg.addProvider({ type: "openai-compat", name: "openai", apiKey: "sk-test", models: ["gpt-4o"], enabled: true })
    expect(cfg.hasRemoteProviders).toBe(true)
    cfg.addProvider({ type: "anthropic", name: "openai", apiKey: "x", models: [], enabled: true })
    expect(cfg.providers.length).toBe(1)
    expect(cfg.providers[0].type).toBe("anthropic")
    cfg.removeProvider("openai")
    expect(cfg.providers).toEqual([])
  })

  it("saves and reloads a full config", async () => {
    dir = mkdtempSync(join(tmpdir(), "alone-router-"))
    const path = join(dir, "config.json")
    const cfg = await ConfigManager.load(path)
    cfg.addProvider({ type: "anthropic", name: "claude", apiKey: "sk-ant", models: ["claude-sonnet"], enabled: true })
    cfg.addDelegationTarget({ taskPattern: "refactor", provider: "claude", model: "claude-sonnet" })
    await cfg.save()

    const reloaded = await ConfigManager.load(path)
    expect(reloaded.providers.length).toBe(1)
    expect(reloaded.providers[0].name).toBe("claude")
    expect(reloaded.delegation.targets[0].taskPattern).toBe("refactor")
    expect(reloaded.hasRemoteProviders).toBe(true)
  })
})
