import Fastify, { type FastifyInstance, type FastifyRequest, type FastifyReply } from "fastify"
import type { IncomingMessage, ServerResponse } from "node:http"
import type { AloneRouter } from "../core/router.js"
import { handleOpenAIChat } from "./openai.js"
import { handleAnthropicMessages } from "./anthropic.js"
import { sendJson, cors, oaiError } from "./util.js"
import { sanitizedConfig } from "./api.js"
import {
  handleApiStatus,
  handleApiConfig,
  handleApiAudit,
  handleApiEvents,
  handleDashboard,
  handleDashboardAsset,
} from "./api.js"

export interface GatewayOptions {
  port?: number
  host?: string
  /**
   * If set, every request must carry this key via `Authorization: Bearer <key>`
   * (OpenAI style) or `x-api-key: <key>` (Anthropic style).
   */
  authToken?: string
  /** Reject POST /api/config — dashboard becomes view-only. */
  readOnly?: boolean
}

export interface ModelEntry {
  id: string
  provider: string
  local: boolean
}

type RawHandler = (req: IncomingMessage, res: ServerResponse) => Promise<void> | void

/**
 * Dual-protocol LLM gateway. Exposes the AloneRouter as OpenAI-compatible
 * (`POST /v1/chat/completions`) and Anthropic-compatible (`POST /v1/messages`)
 * endpoints, plus the React control-plane dashboard and its `/api/*` backend.
 *
 * Built on Fastify for structured routing (schema hooks, plugins, typed
 * routes); the streaming handlers keep writing directly to the raw
 * `ServerResponse` via `reply.hijack()`, so the SSE logic is untouched.
 */
export class LlmGateway {
  readonly router: AloneRouter
  readonly authToken?: string
  readonly readOnly: boolean
  #opts: GatewayOptions
  #fastify: FastifyInstance | null = null

  constructor(router: AloneRouter, opts: GatewayOptions = {}) {
    this.router = router
    this.authToken = opts.authToken
    this.readOnly = opts.readOnly ?? false
    this.#opts = opts
  }

  get port(): number {
    const addr = this.#fastify?.server.address()
    return typeof addr === "object" && addr !== null ? addr.port : (this.#opts.port ?? 8787)
  }

  get url(): string {
    return `http://${this.#opts.host ?? "127.0.0.1"}:${this.port}`
  }

  async start(): Promise<number> {
    if (this.#fastify) return this.port
    const app = Fastify({ logger: false, forceCloseConnections: true })

    // The streaming handlers parse request bodies themselves (readJson, with
    // its own 5MB cap). Fastify drains the raw stream before a handler runs,
    // so capture the body text here and let readJson reuse it.
    app.removeContentTypeParser("application/json")
    app.removeContentTypeParser("text/plain")
    app.addContentTypeParser("*", { parseAs: "string" }, (req, body, done) => {
      ;(req.raw as IncomingMessage & { __aloneBody?: string }).__aloneBody = body as string
      done(null, body as string)
    })

    // SSE streams are long-lived: disable Node's per-request timeout so a
    // chat stream never dies after the default 5 minutes.
    const via = (h: RawHandler) => async (req: FastifyRequest, reply: FastifyReply) => {
      reply.hijack()
      try {
        await h(req.raw, reply.raw)
      } catch {
        if (!reply.raw.headersSent) sendJson(reply.raw, 500, oaiError(500, "Internal server error", "server_error"))
        else reply.raw.end()
      }
    }
    const tokenOf = (req: FastifyRequest): string | undefined =>
      new URL(req.url ?? "/", "http://localhost").searchParams.get("token") ?? undefined
    const api = (h: RawHandler) => async (req: FastifyRequest, reply: FastifyReply) => {
      if (!this.authorized(req.raw, tokenOf(req))) {
        sendJson(reply.raw, 401, oaiError(401, "Invalid API key provided", "authentication_error"))
        return
      }
      return via(h)(req, reply)
    }

    app.get("/health", via((_req, res) => {
      sendJson(res, 200, {
        ok: true,
        service: "alone-router",
        worker: this.router.local?.modelId ?? null,
        providers: this.router.remotes.list(),
      })
    }))
    app.get("/healthz", via((_req, res) => {
      sendJson(res, 200, { ok: true, service: "alone-router" })
    }))

    app.get("/v1/models", via((req, res) => this.#handleModels(req, res)))

    app.get("/dashboard", via((req, res) => handleDashboard(this, req, res)))
    app.get("/dashboard/*", via((req, res) => handleDashboardAsset(req, res)))

    app.get("/api/status", api((_req, res) => handleApiStatus(this, res)))
    app.get("/api/config", api((_req, res) => sendJson(res, 200, sanitizedConfig(this.router))))
    app.post("/api/config", api((req, res) => handleApiConfig(this, req, res)))
    app.get("/api/audit", api((req, res) => handleApiAudit(this, req, res)))
    app.get("/api/events", api((req, res) => handleApiEvents(this, req, res)))

    app.post("/v1/chat/completions", via((req, res) => handleOpenAIChat(this, req, res)))
    app.post("/v1/messages", via((req, res) => handleAnthropicMessages(this, req, res)))

    app.setNotFoundHandler(via((req, res) => {
      if (req.method === "OPTIONS") {
        cors(res)
        res.writeHead(204)
        res.end()
        return
      }
      sendJson(res, 404, oaiError(404, `No route: ${req.method} ${req.url}`, "not_found_error"))
    }))

    await app.listen({ port: this.#opts.port ?? 8787, host: this.#opts.host ?? "127.0.0.1" })
    app.server.requestTimeout = 0
    app.server.headersTimeout = 0
    this.#fastify = app
    return this.port
  }

  async close(): Promise<void> {
    const app = this.#fastify
    if (!app) return
    this.#fastify = null
    await app.close()
  }

  authorized(req: IncomingMessage, queryToken?: string): boolean {
    const token = this.#opts.authToken
    if (!token) return true
    if (queryToken && queryToken === token) return true
    const key = req.headers["x-api-key"]
    if (typeof key === "string" && key === token) return true
    const auth = req.headers["authorization"]
    if (typeof auth === "string") {
      const m = /^Bearer\s+(.+)$/i.exec(auth)
      if (m && m[1] === token) return true
    }
    return false
  }

  modelCatalog(): ModelEntry[] {
    const out: ModelEntry[] = [{ id: "router", provider: "router", local: false }]
    if (this.router.local?.modelId) out.push({ id: this.router.local.modelId, provider: "local", local: true })
    for (const p of this.router.config.providers) {
      if (!p.enabled) continue
      for (const mdl of p.models) out.push({ id: mdl, provider: p.name, local: false })
      if (p.defaultModel && !p.models.includes(p.defaultModel)) {
        out.push({ id: p.defaultModel, provider: p.name, local: false })
      }
    }
    return out
  }

  /** GET /v1/models — response shape is sniffed from the auth header. */
  #handleModels(req: IncomingMessage, res: ServerResponse): void {
    if (!this.authorized(req)) {
      sendJson(res, 401, oaiError(401, "Invalid API key provided", "authentication_error"))
      return
    }
    const anthropicStyle = typeof req.headers["x-api-key"] === "string"
    const entries = this.modelCatalog()
    if (anthropicStyle) {
      sendJson(res, 200, {
        data: entries.map(e => ({
          type: "model",
          id: e.id,
          display_name: `${e.provider} / ${e.id}`,
          created_at: "2024-01-01T00:00:00.000Z",
        })),
      })
    } else {
      sendJson(res, 200, {
        object: "list",
        data: entries.map(e => ({ id: e.id, object: "model", created: 0, owned_by: e.provider })),
      })
    }
  }
}
