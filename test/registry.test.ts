import { describe, it, expect } from "vitest"
import { RemoteProviderRegistry } from "../src/providers/registry.js"
import type { IRemoteProvider, ProviderCallResult, ProviderCallOptions } from "../src/providers/remote/types.js"

class FakeProvider implements IRemoteProvider {
  readonly type = "openai-compat"
  readonly name: string
  calls: { model: string; messages: { role: string; content: string }[] }[] = []

  constructor(name: string) { this.name = name }

  async call(
    model: string,
    messages: { role: string; content: string }[],
    _options?: ProviderCallOptions
  ): Promise<ProviderCallResult> {
    this.calls.push({ model, messages })
    return {
      content: "fake result",
      model,
      tokensIn: 10,
      tokensOut: 5,
      cost: 0.001,
      latencyMs: 100,
    }
  }
}

describe("RemoteProviderRegistry", () => {
  it("registers and lists providers", () => {
    const reg = new RemoteProviderRegistry()
    reg.register({ type: "openai-compat", name: "openai", apiKey: "k", models: [], enabled: true })
    reg.register({ type: "anthropic", name: "claude", apiKey: "k", models: [], enabled: true })
    expect(reg.list().sort()).toEqual(["claude", "openai"])
  })

  it("replaces a provider with the same name", () => {
    const reg = new RemoteProviderRegistry()
    reg.register({ type: "openai-compat", name: "p", apiKey: "k1", models: [], enabled: true })
    reg.register({ type: "anthropic", name: "p", apiKey: "k2", models: [], enabled: true })
    expect(reg.get("p")?.type).toBe("anthropic")
    expect(reg.list()).toEqual(["p"])
  })

  it("removes providers", () => {
    const reg = new RemoteProviderRegistry()
    reg.register({ type: "openai-compat", name: "p", apiKey: "k", models: [], enabled: true })
    reg.remove("p")
    expect(reg.list()).toEqual([])
  })

  it("throws on unknown provider type", () => {
    const reg = new RemoteProviderRegistry()
    expect(() => reg.register({
      type: "foo" as never,
      name: "x",
      apiKey: "k",
      models: [],
      enabled: true,
    })).toThrow(/Unknown remote provider type/)
  })

  it("throws on calling an unregistered provider", async () => {
    const reg = new RemoteProviderRegistry()
    await expect(reg.call("nope", "m", [])).rejects.toThrow(/not found/)
  })

  it("dispatches calls to the right provider", async () => {
    const reg = new RemoteProviderRegistry()
    const fake = new FakeProvider("fake")
    reg.register(fake)
    const result = await reg.call("fake", "gpt-4o", [{ role: "user", content: "hi" }], { maxTokens: 100 })
    expect(result.content).toBe("fake result")
    expect(result.tokensIn).toBe(10)
    expect(fake.calls).toHaveLength(1)
    expect(fake.calls[0].model).toBe("gpt-4o")
  })

  it("accepts injected provider instances and replaces by name", async () => {
    const reg = new RemoteProviderRegistry()
    const fake = new FakeProvider("fake")
    reg.register(fake)
    reg.register({ type: "anthropic", name: "fake", apiKey: "k", models: [], enabled: true })
    expect(reg.get("fake")?.type).toBe("anthropic")
  })
})
