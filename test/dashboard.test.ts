import { describe, it, expect } from "vitest"
import { writeFileSync } from "node:fs"
import { LlmGateway } from "../src/server/gateway.js"
import { AloneRouter } from "../src/core/router.js"
import { FakeLocal, FakeRemote, configPath } from "./helpers.js"

function configWith(options: Record<string, unknown>): string {
  const p = configPath()
  writeFileSync(p, JSON.stringify(options))
  return p
}

async function start(opts: { config?: string; local?: FakeLocal; remotes?: FakeRemote[]; authToken?: string }) {
  const router = await AloneRouter.init(opts.config ?? configPath(), {
    local: opts.local,
    remotes: opts.remotes ?? [],
  })
  const gw = new LlmGateway(router, { port: 0, authToken: opts.authToken })
  await gw.start()
  return { gw, router, base: `http://127.0.0.1:${gw.port}` }
}

describe("dashboard API", () => {
  it("serves the dashboard page", async () => {
    const { gw, base } = await start({ local: new FakeLocal(["x"]) })
    try {
      const res = await fetch(`${base}/dashboard`)
      expect(res.status).toBe(200)
      expect(res.headers.get("content-type")).toContain("text/html")
      const html = await res.text()
      expect(html).toContain("alone-router")
      expect(html).toContain("root")
    } finally { await gw.close() }
  })

  it("reports status: worker, remotes, tools, cost", async () => {
    const { gw, base } = await start({
      local: new FakeLocal(["x"]),
      remotes: [new FakeRemote("deepseek")],
    })
    try {
      const res = await fetch(`${base}/api/status`)
      expect(res.status).toBe(200)
      const data = await res.json()
      expect(data.worker.modelId).toBe("fake-1.5b")
      expect(data.providers).toHaveLength(1)
      expect(data.cost).toBeDefined()
      expect(data.privacy.enabled).toBe(true)
    } finally { await gw.close() }
  })

  it("serves config with secrets redacted", async () => {
    const { gw, base } = await start({
      config: configWith({
        providers: [{
          type: "openai-compat", name: "deepseek", apiKey: "sk-super-secret",
          models: ["deepseek-chat"], defaultModel: "deepseek-chat", enabled: true,
        }],
      }),
    })
    try {
      const res = await fetch(`${base}/api/config`)
      const data = await res.json()
      expect(JSON.stringify(data)).not.toContain("sk-super-secret")
      expect(data.providers[0].name).toBe("deepseek")
    } finally { await gw.close() }
  })

  it("applies config patches and rebuilds the tool registry", async () => {
    const { gw, router, base } = await start({
      local: new FakeLocal(["x"]),
      config: configWith({ tools: { enabled: true, allowList: [], cwd: "/tmp" } }),
    })
    try {
      expect(router.tools?.list()).toHaveLength(0)
      const res = await fetch(`${base}/api/config`, {
        method: "POST",
        headers: { "content-type": "application/json", "x-confirm-danger": "true" },
        body: JSON.stringify({ tools: { allowList: ["file.read", "file.write"] } }),
      })
      expect(res.status).toBe(200)
      expect(router.tools?.list().sort()).toEqual(["file.read", "file.write"])
    } finally { await gw.close() }
  })

  it("rejects invalid config patches", async () => {
    const { gw, base } = await start({ local: new FakeLocal(["x"]) })
    try {
      const res = await fetch(`${base}/api/config`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ privacy: { mode: "sideways" } }),
      })
      expect(res.status).toBe(400)
      const badRegex = await fetch(`${base}/api/config`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ privacy: { patterns: [{ label: "x", regex: "([", severity: "high" }] } }),
      })
      expect(badRegex.status).toBe(400)
    } finally { await gw.close() }
  })

  it("blocks widening changes until danger is confirmed", async () => {
    const { gw, router, base } = await start({ local: new FakeLocal(["x"]) })
    try {
      const widening = await fetch(`${base}/api/config`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ privacy: { enabled: false } }),
      })
      expect(widening.status).toBe(409)
      const data = await widening.json()
      expect(data.error.type).toBe("danger_zone_required")
      expect(data.error.dangerous_changes.some((c: string) => c.includes("privacy gate"))).toBe(true)
      expect(router.config.privacy.enabled).toBe(true)

      const toolAdd = await fetch(`${base}/api/config`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ tools: { allowList: ["shell.run"] } }),
      })
      expect(toolAdd.status).toBe(409)
      expect(router.tools?.has("shell.run")).toBe(false)

      const confirmed = await fetch(`${base}/api/config`, {
        method: "POST",
        headers: { "content-type": "application/json", "x-confirm-danger": "true" },
        body: JSON.stringify({ tools: { allowList: ["shell.run"] } }),
      })
      expect(confirmed.status).toBe(200)
      expect(router.tools?.has("shell.run")).toBe(true)
    } finally { await gw.close() }
  })

  it("passes harmless changes without confirmation", async () => {
    const { gw, router, base } = await start({
      local: new FakeLocal(["x"]),
      config: configWith({ tools: { enabled: true, allowList: ["file.read"], cwd: "/tmp" } }),
    })
    try {
      const res = await fetch(`${base}/api/config`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ privacy: { patterns: [{ label: "codename", regex: "blackrock", severity: "critical" }] } }),
      })
      expect(res.status).toBe(200)
      expect(router.config.privacy.patterns?.[0].label).toBe("codename")
    } finally { await gw.close() }
  })

  it("rejects config writes in read-only mode", async () => {
    const router = await AloneRouter.init(configPath(), { local: new FakeLocal(["x"]) })
    const gw = new LlmGateway(router, { port: 0, readOnly: true })
    await gw.start()
    try {
      const base = `http://127.0.0.1:${gw.port}`
      const res = await fetch(`${base}/api/config`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ privacy: { mode: "redact" } }),
      })
      expect(res.status).toBe(403)
      const status = await (await fetch(`${base}/api/status`)).json()
      expect(status.readOnly).toBe(true)
    } finally { await gw.close() }
  })

  it("adds and removes providers at runtime from the API", async () => {
    const { gw, router, base } = await start({ local: new FakeLocal(["x"]) })
    try {
      expect(router.remotes.list()).toEqual([])
      const add = await fetch(`${base}/api/config`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          providers: [{
            type: "openai-compat", name: "deepseek", apiKey: "sk-new-key",
            models: ["deepseek-chat"], defaultModel: "deepseek-chat", enabled: true,
            pricing: { inputPerMtok: 0.27, outputPerMtok: 1.1 },
            quota: { window: "daily", tokenLimit: 100000, resetTime: "00:00" },
            accounts: [{ name: "fallback", apiKey: "sk-alt" }],
          }],
        }),
      })
      expect(add.status).toBe(200)
      expect(router.remotes.list()).toEqual(["deepseek"])
      expect(router.config.providers[0].apiKey).toBe("sk-new-key")
      expect(router.config.providers[0].quota?.tokenLimit).toBe(100000)

      const body = await add.json() as { providers: { name: string; apiKeySet: boolean }[] }
      expect(body.providers[0].apiKeySet).toBe(true)
      expect(JSON.stringify(body)).not.toContain("sk-new-key")

      const remove = await fetch(`${base}/api/config`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ providers: [] }),
      })
      expect(remove.status).toBe(200)
      expect(router.remotes.list()).toEqual([])
    } finally { await gw.close() }
  })

  it("keeps an existing provider key when the patch omits it", async () => {
    const router = await AloneRouter.init(configWith({
      providers: [{
        type: "openai-compat", name: "deepseek", apiKey: "sk-keep-me",
        models: ["deepseek-chat"], enabled: true,
      }],
    }), { local: new FakeLocal(["x"]) })
    const gw = new LlmGateway(router, { port: 0 })
    await gw.start()
    try {
      const base = `http://127.0.0.1:${gw.port}`
      const res = await fetch(`${base}/api/config`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          providers: [{ type: "openai-compat", name: "deepseek", models: ["deepseek-chat"], enabled: true }],
        }),
      })
      expect(res.status).toBe(200)
      expect(router.config.providers[0].apiKey).toBe("sk-keep-me")

      const cleared = await fetch(`${base}/api/config`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          providers: [{ type: "openai-compat", name: "deepseek", apiKey: null, models: ["deepseek-chat"], enabled: true }],
        }),
      })
      expect(cleared.status).toBe(200)
      expect(router.config.providers[0].apiKey).toBe("")
    } finally { await gw.close() }
  })

  it("validates provider and local patches", async () => {
    const { gw, base } = await start({ local: new FakeLocal(["x"]) })
    try {
      const badType = await fetch(`${base}/api/config`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ providers: [{ type: "groq", name: "g", models: ["m"], enabled: true }] }),
      })
      expect(badType.status).toBe(400)

      const badLocal = await fetch(`${base}/api/config`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ local: { provider: "ollama", modelPath: "" } }),
      })
      expect(badLocal.status).toBe(400)

      const okLocal = await fetch(`${base}/api/config`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ local: { provider: "ollama", modelPath: "qwen2.5:3b", nCtx: 4096 } }),
      })
      expect(okLocal.status).toBe(200)
    } finally { await gw.close() }
  })

  it("sanitizes local and provider secrets but keeps structure", async () => {
    const { gw, base } = await start({
      local: new FakeLocal(["x"]),
      config: configWith({
        local: { provider: "ollama", modelPath: "qwen2.5:3b", nCtx: 8192, nGpuLayers: -1, apiKey: "sk-local-secret" },
        providers: [{
          type: "openai-compat", name: "deepseek", apiKey: "sk-super-secret",
          models: ["deepseek-chat"], enabled: true,
          accounts: [{ name: "alt", apiKey: "sk-alt-secret" }],
          quota: { window: "5h", tokenLimit: 1000 },
        }],
      }),
    })
    try {
      const res = await fetch(`${base}/api/config`)
      const data = await res.json() as {
        local: { apiKeySet: boolean }
        providers: { name: string; apiKeySet: boolean; quota: { tokenLimit: number }; accounts: { apiKeySet: boolean }[] }[]
      }
      const raw = JSON.stringify(data)
      expect(raw).not.toContain("sk-super-secret")
      expect(raw).not.toContain("sk-alt-secret")
      expect(raw).not.toContain("sk-local-secret")
      expect(data.local.apiKeySet).toBe(true)
      expect(data.providers[0].apiKeySet).toBe(true)
      expect(data.providers[0].quota.tokenLimit).toBe(1000)
      expect(data.providers[0].accounts[0].apiKeySet).toBe(true)
    } finally { await gw.close() }
  })

  it("reads the privacy audit log", async () => {
    const auditPath = `/tmp/alone-router-dash-audit-${Date.now()}.jsonl`
    const { gw, base } = await start({
      local: new FakeLocal(["DELEGATE something"]),
      remotes: [new FakeRemote("deepseek")],
      config: configWith({ privacy: { enabled: true, mode: "redact", auditLogPath: auditPath } }),
    })
    try {
      const chat = await fetch(`${base}/v1/chat/completions`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ model: "router", messages: [{ role: "user", content: "email me at alice@corp.com" }] }),
      })
      expect(chat.status).toBe(200)
      const res = await fetch(`${base}/api/audit?limit=10`)
      const data = await res.json()
      expect(data.entries.length).toBeGreaterThan(0)
      expect(data.entries[0].outcome).toBe("redacted")
    } finally { await gw.close() }
  })

  it("streams live events over SSE", async () => {
    const { gw, base } = await start({ local: new FakeLocal(["hello sse"]) })
    try {
      const res = await fetch(`${base}/api/events`)
      expect(res.status).toBe(200)
      expect(res.headers.get("content-type")).toContain("text/event-stream")
      const reader = res.body!.getReader()
      const decoder = new TextDecoder()

      const chat = await fetch(`${base}/v1/chat/completions`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ model: "router", messages: [{ role: "user", content: "hi" }] }),
      })
      expect(chat.status).toBe(200)

      let gotEvent = false
      let gotSnapshot = false
      let buf = ""
      for (let i = 0; i < 60; i++) {
        const { value, done } = await reader.read()
        if (done) break
        buf += decoder.decode(value, { stream: true })
        if (buf.includes('"kind":"snapshot"')) gotSnapshot = true
        if (buf.includes('"kind":"event"')) { gotEvent = true; break }
      }
      reader.cancel()
      expect(gotSnapshot).toBe(true)
      expect(gotEvent).toBe(true)
    } finally { await gw.close() }
  })

  it("enforces auth on dashboard endpoints", async () => {
    const { gw, base } = await start({ local: new FakeLocal(["x"]), authToken: "secret" })
    try {
      const noAuth = await fetch(`${base}/dashboard`)
      expect(noAuth.status).toBe(401)
      const withAuth = await fetch(`${base}/dashboard?token=secret`)
      expect(withAuth.status).toBe(200)
      const apiNoAuth = await fetch(`${base}/api/status`)
      expect(apiNoAuth.status).toBe(401)
    } finally { await gw.close() }
  })
})
