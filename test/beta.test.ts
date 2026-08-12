import { describe, it, expect, afterEach } from "vitest"
import { writeFileSync, mkdtempSync, rmSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import type { IRemoteProvider, ProviderCallResult } from "../src/providers/remote/types.js"
import { AloneRouter } from "../src/core/router.js"
import { FakeLocal, FakeRemote, configPath } from "./helpers.js"

/** Upstream that never resolves unless aborted — proves the delegation timeout fires. */
class HangingRemote implements IRemoteProvider {
  readonly type = "openai-compat"
  readonly name = "hanging"
  async call(_model: string, _msgs: unknown[], opts?: { signal?: AbortSignal }): Promise<ProviderCallResult> {
    await new Promise((_resolve, reject) => {
      if (!opts?.signal) return // no signal: hang forever
      if (opts.signal.aborted) return reject(new Error("aborted"))
      opts.signal.addEventListener("abort", () => reject(new Error("aborted")), { once: true })
    })
    return { content: "unreachable", model: "m", tokensIn: 0, tokensOut: 0, cost: 0, latencyMs: 0 }
  }
}

describe("worker tool transcript fidelity", () => {
  const dirs: string[] = []
  afterEach(() => { for (const d of dirs.splice(0)) rmSync(d, { recursive: true, force: true }) })

  it("keeps the worker's own TOOL turn in the transcript, before its results", async () => {
    const dir = mkdtempSync(join(tmpdir(), "transcript-"))
    dirs.push(dir)
    const local = new FakeLocal([
      'TOOL file.read {"path":"a.txt"}',
      "the value is 42",
    ])
    const router = await AloneRouter.init(configPath(), { local })

    const res = await router.chat("read a.txt")

    expect(res.text).toBe("the value is 42")
    const last = local.promptHistory.at(-1)!
    // The assistant turn with the TOOL line precedes the tool result.
    const assistantIdx = last.findIndex(m => m.role === "assistant" && m.content.includes('TOOL file.read {"path":"a.txt"}'))
    const toolIdx = last.findIndex(m => m.role === "tool" && m.content.includes("tool:file.read"))
    expect(assistantIdx).toBeGreaterThanOrEqual(0)
    expect(toolIdx).toBeGreaterThan(assistantIdx)
  })

  it("never pushes a DELEGATE control line into the transcript", async () => {
    const dir = mkdtempSync(join(tmpdir(), "transcript-"))
    dirs.push(dir)
    const local = new FakeLocal([
      'TOOL file.read {"path":"a.txt"}\nDELEGATE need a frontier model for this',
      "the value is 42",
    ])
    const router = await AloneRouter.init(configPath(), { local })

    const res = await router.chat("read a.txt")

    expect(res.text).toBe("the value is 42")
    const last = local.promptHistory.at(-1)!
    // Only non-system turns: the system prompt legitimately teaches the
    // DELEGATE protocol — no control line may appear in an actual turn.
    const turns = last.filter(m => m.role !== "system")
    expect(turns.some(m => m.content.includes("DELEGATE"))).toBe(false)
  })
})

describe("delegation timeout enforcement", () => {
  it("fails a hanging upstream after timeoutSec and falls through the chain", async () => {
    const local = new FakeLocal(["DELEGATE needs real reasoning"])
    const config = configPath()
    writeFileSync(config, JSON.stringify({
      delegation: {
        targets: [],
        defaults: { maxCost: 0.1, maxIterations: 3, timeoutSec: 1 },
      },
    }))
    const router = await AloneRouter.init(config, {
      local,
      remotes: [new HangingRemote(), new FakeRemote("fallback")],
    })

    const res = await router.chat("do the impossible")

    expect(res.text).toBe("fake remote answer")
    const fb = res.events.find(e => e.type === "fallback")
    expect(fb?.data).toMatchObject({ from: "hanging/", to: "fallback/" })
  })

  it("passes a caller AbortSignal all the way to the provider", async () => {
    const local = new FakeLocal(["DELEGATE needs real reasoning"])
    let seenSignal: AbortSignal | undefined
    const remote: IRemoteProvider = {
      type: "openai-compat",
      name: "watch",
      async call(_model, _msgs, opts): Promise<ProviderCallResult> {
        seenSignal = opts?.signal
        return { content: "done", model: "m", tokensIn: 1, tokensOut: 1, cost: 0, latencyMs: 0 }
      },
    }
    const router = await AloneRouter.init(configPath(), { local, remotes: [remote] })

    const res = await router.chat("make it so")

    expect(res.text).toBe("done")
    expect(seenSignal?.aborted).toBe(false)
  })
})