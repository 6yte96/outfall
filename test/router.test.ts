import { describe, it, expect } from "vitest"
import { AloneRouter } from "../src/core/router.js"
import { FakeLocal, FakeRemote, configPath } from "./helpers.js"

describe("AloneRouter", () => {
  it("errors when nothing is configured", async () => {
    const router = await AloneRouter.init(configPath())
    const res = await router.chat("hello")
    expect(res.text).toMatch(/No local model loaded and no remote providers configured/)
    expect(res.events.some(e => e.type === "error")).toBe(true)
  })

  it("answers directly when the worker handles a simple request", async () => {
    const local = new FakeLocal(["The capital of France is Paris."])
    const router = await AloneRouter.init(configPath(), { local })
    const res = await router.chat("what is the capital of france?")

    expect(res.text).toBe("The capital of France is Paris.")
    expect(res.events.filter(e => e.type === "delegation_sent")).toHaveLength(0)
    expect(res.costTracker.summary().worker.calls).toBe(1)
  })

  it("delegates when the worker emits DELEGATE", async () => {
    const local = new FakeLocal(["DELEGATE design a microservice architecture"])
    const remote = new FakeRemote("claude")
    const router = await AloneRouter.init(configPath(), { local, remotes: [remote] })

    const res = await router.chat("design a microservice architecture for my app")

    expect(res.text).toBe("fake remote answer")
    expect(remote.calls).toHaveLength(1)
    const sent = res.events.find(e => e.type === "delegation_sent")
    expect(sent?.data).toMatchObject({ reason: "design a microservice architecture" })
    expect(res.costTracker.summary().worker.calls).toBe(1)
    expect(res.costTracker.summary().remote.calls).toBe(1)
    expect(res.costTracker.summary().total.cost).toBe(0.01)
  })

  it("delegates when the worker responds with instructions instead of acting", async () => {
    const local = new FakeLocal(["Here's how you can run it yourself: step 1: install npm"])
    const remote = new FakeRemote("openai")
    const router = await AloneRouter.init(configPath(), { local, remotes: [remote] })

    const res = await router.chat("set up a web server")

    expect(res.text).toBe("fake remote answer")
    expect(remote.calls).toHaveLength(1)
  })

  it("delegates directly when no local worker is configured", async () => {
    const remote = new FakeRemote("claude")
    const router = await AloneRouter.init(configPath(), { remotes: [remote] })

    const res = await router.chat("explain quantum computing simply")

    expect(res.text).toBe("fake remote answer")
    expect(remote.calls).toHaveLength(1)
    const sent = res.events.find(e => e.type === "delegation_sent")
    expect(sent?.data).toMatchObject({ provider: "claude" })
    expect(res.costTracker.summary().worker.calls).toBe(0)
  })

  it("matches delegation targets by task pattern", async () => {
    const local = new FakeLocal(["DELEGATE refactor needed"])
    const remote = new FakeRemote("claude")
    const config = configPath()
    const { writeFileSync } = await import("node:fs")
    writeFileSync(config, JSON.stringify({
      delegation: {
        targets: [{ taskPattern: "refactor", provider: "claude", model: "claude-sonnet" }],
        defaults: { maxCost: 0.1, maxIterations: 3, timeoutSec: 120 },
      },
    }))

    const router = await AloneRouter.init(config, { local, remotes: [remote] })
    const res = await router.chat("please refactor my code")

    expect(res.text).toBe("fake remote answer")
    const sent = res.events.filter(e => e.type === "delegation_sent").at(-1)
    expect(sent?.data).toMatchObject({ provider: "claude" })
  })

  it("delegates after the worker exhausts iterations without a usable answer", async () => {
    const local = new FakeLocal(["", "", ""])
    const remote = new FakeRemote("claude")
    const config = configPath()
    const { writeFileSync } = await import("node:fs")
    writeFileSync(config, JSON.stringify({
      delegation: { defaults: { maxCost: 0.1, maxIterations: 2, timeoutSec: 120 } },
    }))

    const router = await AloneRouter.init(config, { local, remotes: [remote] })
    const res = await router.chat("do something")

    expect(res.text).toBe("fake remote answer")
    const sent = res.events.find(e => e.type === "delegation_sent")
    expect(sent?.data).toMatchObject({ reason: expect.stringMatching(/no usable response/i) })
  })

  it("reports an error when delegated but no remote is configured", async () => {
    const local = new FakeLocal(["DELEGATE complex task"])
    const router = await AloneRouter.init(configPath(), { local })

    const res = await router.chat("complex task")

    expect(res.text).toMatch(/no remote provider is configured/)
    expect(res.events.some(e => e.type === "error")).toBe(true)
  })

  it("forwards streaming tokens from the worker", async () => {
    const local = new FakeLocal(["hello world"])
    const router = await AloneRouter.init(configPath(), { local })
    const chunks: string[] = []
    await router.chat("hi", { onToken: c => chunks.push(c) })
    expect(chunks.join("")).toBe("hello world")
  })

  it("aborts on signal", async () => {
    const local = new FakeLocal(["DELEGATE something"])
    const remote = new FakeRemote("claude")
    const router = await AloneRouter.init(configPath(), { local, remotes: [remote] })
    const controller = new AbortController()
    controller.abort()
    const res = await router.chat("hi", { signal: controller.signal })
    expect(res.text).toMatch(/cancelled/)
  })

  it("stops and unloads the local worker", async () => {
    const local = new FakeLocal(["ok"])
    const router = await AloneRouter.init(configPath(), { local })
    await router.stop()
    expect(router.local).toBeNull()
    expect(router.ready()).toBe(false)
  })
})
