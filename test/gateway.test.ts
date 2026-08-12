import { describe, it, expect } from "vitest"
import { LlmGateway } from "../src/server/gateway.js"
import { AloneRouter } from "../src/core/router.js"
import { FakeLocal, FakeRemote, configPath } from "./helpers.js"

async function start(opts: { local?: FakeLocal; remotes?: FakeRemote[]; authToken?: string }) {
  const router = await AloneRouter.init(configPath(), { local: opts.local, remotes: opts.remotes ?? [] })
  const gw = new LlmGateway(router, { port: 0, authToken: opts.authToken })
  await gw.start()
  return { gw, router, base: `http://127.0.0.1:${gw.port}` }
}

async function post(base: string, path: string, body: unknown, headers: Record<string, string> = {}) {
  return fetch(`${base}${path}`, {
    method: "POST",
    headers: { "content-type": "application/json", ...headers },
    body: JSON.stringify(body),
  })
}

describe("LlmGateway (OpenAI-compatible)", () => {
  it("answers chat completions with the worker", async () => {
    const { gw, base } = await start({ local: new FakeLocal(["The capital of France is Paris."]) })
    try {
      const res = await post(base, "/v1/chat/completions", {
        model: "router",
        messages: [{ role: "user", content: "capital of france?" }],
      })
      expect(res.status).toBe(200)
      const data = await res.json()
      expect(data.object).toBe("chat.completion")
      expect(data.choices[0].message.content).toBe("The capital of France is Paris.")
      expect(data.choices[0].finish_reason).toBe("stop")
      expect(data.model).toBe("fake-1.5b")
      expect(data.usage.total_tokens).toBeGreaterThan(0)
    } finally { await gw.close() }
  })

  it("delegates to the remote through the OpenAI endpoint", async () => {
    const remote = new FakeRemote("deepseek")
    const { gw, base } = await start({ local: new FakeLocal(["DELEGATE build me a platform"]), remotes: [remote] })
    try {
      const res = await post(base, "/v1/chat/completions", {
        model: "router",
        messages: [{ role: "user", content: "build me a platform" }],
      })
      expect(res.status).toBe(200)
      const data = await res.json()
      expect(data.choices[0].message.content).toBe("fake remote answer")
      expect(remote.calls).toHaveLength(1)
    } finally { await gw.close() }
  })

  it("streams chat completions as SSE", async () => {
    const { gw, base } = await start({ local: new FakeLocal(["Hello world, this is a test."]) })
    try {
      const res = await post(base, "/v1/chat/completions", {
        model: "router",
        stream: true,
        messages: [{ role: "user", content: "hi" }],
      })
      expect(res.status).toBe(200)
      expect(res.headers.get("content-type")).toContain("text/event-stream")
      const text = await res.text()
      expect(text).toContain("data: [DONE]")

      const chunks = [...text.matchAll(/^data: (\{.*\})$/gm)].map(m => JSON.parse(m[1]) as {
        choices?: { delta?: { role?: string; content?: string }; finish_reason?: string | null }[]
      })
      expect(chunks[0].choices?.[0]?.delta?.role).toBe("assistant")
      const content = chunks
        .filter(c => c.choices?.[0]?.delta?.content)
        .map(c => c.choices![0].delta!.content!)
        .join("")
      expect(content).toBe("Hello world, this is a test.")
      expect(chunks.at(-1)?.choices?.[0]?.finish_reason).toBe("stop")
    } finally { await gw.close() }
  })

  it("honors explicit local model requests (worker-only, no delegation)", async () => {
    const remote = new FakeRemote("deepseek")
    const { gw, base } = await start({ local: new FakeLocal(["DELEGATE nope"]), remotes: [remote] })
    try {
      const res = await post(base, "/v1/chat/completions", {
        model: "fake-1.5b",
        messages: [{ role: "user", content: "hard thing" }],
      })
      expect(res.status).toBe(500)
      const data = await res.json()
      expect(data.error.message).toMatch(/could not answer directly/i)
      expect(remote.calls).toHaveLength(0)
    } finally { await gw.close() }
  })

  it("rejects malformed bodies", async () => {
    const { gw, base } = await start({ local: new FakeLocal(["x"]) })
    try {
      const res = await post(base, "/v1/chat/completions", { messages: "nope" })
      expect(res.status).toBe(400)
    } finally { await gw.close() }
  })
})

describe("LlmGateway (Anthropic-compatible)", () => {
  it("answers /v1/messages in Anthropic shape", async () => {
    const { gw, base } = await start({ local: new FakeLocal(["The answer is 42."]) })
    try {
      const res = await post(base, "/v1/messages", {
        model: "router",
        max_tokens: 256,
        messages: [{ role: "user", content: "what is 6*7?" }],
      }, { "x-api-key": "test", "anthropic-version": "2023-06-01" })
      expect(res.status).toBe(200)
      const data = await res.json()
      expect(data.type).toBe("message")
      expect(data.role).toBe("assistant")
      expect(data.content[0].type).toBe("text")
      expect(data.content[0].text).toBe("The answer is 42.")
      expect(data.stop_reason).toBe("end_turn")
      expect(typeof data.usage.input_tokens).toBe("number")
    } finally { await gw.close() }
  })

  it("streams /v1/messages with Anthropic events", async () => {
    const remote = new FakeRemote("deepseek")
    const { gw, base } = await start({ local: new FakeLocal(["DELEGATE complex"]), remotes: [remote] })
    try {
      const res = await post(base, "/v1/messages", {
        model: "router",
        max_tokens: 256,
        stream: true,
        messages: [{ role: "user", content: "complex thing" }],
      }, { "x-api-key": "test", "anthropic-version": "2023-06-01" })
      const text = await res.text()
      expect(text).toContain("event: message_start")
      expect(text).toContain("event: content_block_start")
      expect(text).toContain("event: content_block_delta")
      expect(text).toContain('"type":"text_delta"')
      expect(text).toContain("event: message_delta")
      expect(text).toContain("event: message_stop")
    } finally { await gw.close() }
  })
})

describe("LlmGateway (shared)", () => {
  it("lists models in both shapes", async () => {
    const { gw, base } = await start({ local: new FakeLocal(["x"]) })
    try {
      const res = await fetch(`${base}/v1/models`)
      expect(res.status).toBe(200)
      const data = await res.json()
      expect(data.object).toBe("list")
      const ids = data.data.map((m: { id: string }) => m.id)
      expect(ids).toContain("router")
      expect(ids).toContain("fake-1.5b")

      const res2 = await fetch(`${base}/v1/models`, { headers: { "x-api-key": "test" } })
      const data2 = await res2.json()
      expect(Array.isArray(data2.data)).toBe(true)
      expect(data2.data[0].type).toBe("model")
    } finally { await gw.close() }
  })

  it("reports health", async () => {
    const { gw, base } = await start({ local: new FakeLocal(["x"]) })
    try {
      const res = await fetch(`${base}/health`)
      expect(res.status).toBe(200)
      const data = await res.json()
      expect(data.ok).toBe(true)
    } finally { await gw.close() }
  })

  it("returns 404 for unknown routes", async () => {
    const { gw, base } = await start({ local: new FakeLocal(["x"]) })
    try {
      const res = await fetch(`${base}/v1/not-a-thing`)
      expect(res.status).toBe(404)
    } finally { await gw.close() }
  })

  it("requires the configured api key", async () => {
    const { gw, base } = await start({ local: new FakeLocal(["ok"]), authToken: "secret" })
    try {
      const body = JSON.stringify({ model: "router", messages: [{ role: "user", content: "hi" }] })
      const unauthorized = await post(base, "/v1/chat/completions", { model: "router", messages: [{ role: "user", content: "hi" }] })
      expect(unauthorized.status).toBe(401)

      const bearer = await fetch(`${base}/v1/chat/completions`, {
        method: "POST",
        headers: { "content-type": "application/json", authorization: "Bearer secret" },
        body,
      })
      expect(bearer.status).toBe(200)

      const apiKey = await fetch(`${base}/v1/chat/completions`, {
        method: "POST",
        headers: { "content-type": "application/json", "x-api-key": "secret" },
        body,
      })
      expect(apiKey.status).toBe(200)
    } finally { await gw.close() }
  })
})
