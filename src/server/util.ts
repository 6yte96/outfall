import type { IncomingMessage, ServerResponse } from "node:http"
import type { AloneRouter, ChatResult } from "../core/router.js"

export const MAX_BODY_BYTES = 5_000_000

/**
 * Body text captured by the gateway's catch-all content-type parser (Fastify
 * drains the raw stream before handlers run). Undefined = stream untouched,
 * read it directly.
 */
export function rawBody(req: IncomingMessage): string | undefined {
  return (req as IncomingMessage & { __aloneBody?: string }).__aloneBody
}

export function cors(res: ServerResponse): void {
  res.setHeader("Access-Control-Allow-Origin", "*")
  res.setHeader("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
  res.setHeader(
    "Access-Control-Allow-Headers",
    "Content-Type, Authorization, x-api-key, anthropic-version, anthropic-dangerous-direct-browser-access",
  )
}

export function sendJson(res: ServerResponse, status: number, data: unknown): void {
  cors(res)
  res.writeHead(status, { "Content-Type": "application/json" })
  res.end(JSON.stringify(data))
}

export async function readJson(req: IncomingMessage, maxBytes = MAX_BODY_BYTES): Promise<unknown> {
  const cached = rawBody(req)
  if (cached !== undefined) {
    if (!cached.trim()) throw new Error("empty request body")
    if (cached.length > maxBytes) throw new Error(`request body exceeds ${maxBytes} bytes`)
    return JSON.parse(cached)
  }
  const chunks: Buffer[] = []
  let size = 0
  for await (const chunk of req) {
    const buf = Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk)
    size += buf.length
    if (size > maxBytes) throw new Error(`request body exceeds ${maxBytes} bytes`)
    chunks.push(buf)
  }
  const text = Buffer.concat(chunks).toString("utf-8")
  if (!text.trim()) throw new Error("empty request body")
  return JSON.parse(text)
}

export function startSse(res: ServerResponse): void {
  cors(res)
  res.writeHead(200, {
    "Content-Type": "text/event-stream",
    "Cache-Control": "no-cache, no-transform",
    Connection: "keep-alive",
    "X-Accel-Buffering": "no",
  })
  res.flushHeaders()
}

export function oaiError(
  status: number,
  message: string,
  type = "invalid_request_error",
  param: string | null = null,
  code: string | null = null,
): { error: { message: string; type: string; param: string | null; code: string | null } } {
  return { error: { message, type, param, code } }
}

export function anthropicError(
  status: number,
  message: string,
  type = "invalid_request_error",
): { type: "error"; error: { type: string; message: string } } {
  return { type: "error", error: { type, message } }
}

export function splitChunks(text: string, size = 2): string[] {
  return text.match(new RegExp(`.{1,${size}}`, "gs")) ?? [text]
}

export function num(v: unknown): number | undefined {
  return typeof v === "number" && Number.isFinite(v) ? v : undefined
}

/** Snapshot of total token counters, for per-request usage deltas. */
export function tokensBefore(router: AloneRouter): { in: number; out: number } {
  const t = router.costTracker.summary().total
  return { in: t.tokensIn, out: t.tokensOut }
}

export function tokensDelta(router: AloneRouter, before: { in: number; out: number }): {
  prompt_tokens: number
  completion_tokens: number
  total_tokens: number
} {
  const t = router.costTracker.summary().total
  const prompt = Math.max(0, t.tokensIn - before.in)
  const completion = Math.max(0, t.tokensOut - before.out)
  return { prompt_tokens: prompt, completion_tokens: completion, total_tokens: prompt + completion }
}

/** The model that actually produced the answer (worker or delegated remote). */
export function actualModel(result: ChatResult, router: AloneRouter): string {
  const last = result.events.filter(e => e.type === "delegation_sent").at(-1)
  const d = last?.data as { provider?: string; model?: string } | undefined
  if (d?.model) return d.model
  return router.local?.modelId ?? "router"
}

/** First routing failure, if any: error event or failed delegation. */
export function resultError(result: ChatResult): string | null {
  const err = result.events.find(e => e.type === "error")
  if (err) return String((err.data as { error?: unknown } | undefined)?.error ?? "routing failed")
  const dr = result.events.filter(e => e.type === "delegation_result").at(-1)
  const d = dr?.data as { success?: boolean; error?: string } | undefined
  if (d && d.success === false) return d.error ?? "upstream provider error"
  return null
}
