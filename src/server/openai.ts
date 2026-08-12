import { randomUUID } from "node:crypto"
import type { IncomingMessage, ServerResponse } from "node:http"
import type { LlmGateway } from "./gateway.js"
import type { TargetHint } from "../core/router.js"
import { resolveModel, toTarget } from "./resolve.js"
import {
  readJson,
  sendJson,
  startSse,
  oaiError,
  splitChunks,
  num,
  tokensBefore,
  tokensDelta,
  actualModel,
  resultError,
} from "./util.js"

/** POST /v1/chat/completions — OpenAI-compatible chat endpoint. */
export async function handleOpenAIChat(
  gw: LlmGateway,
  req: IncomingMessage,
  res: ServerResponse,
): Promise<void> {
  let body: Record<string, unknown>
  try {
    body = (await readJson(req)) as Record<string, unknown>
  } catch (err) {
    sendJson(res, 400, oaiError(400, `Invalid request body: ${(err as Error).message}`))
    return
  }

  if (!Array.isArray(body.messages) || body.messages.length === 0) {
    sendJson(res, 400, oaiError(400, "messages must be a non-empty array"))
    return
  }
  if (!gw.authorized(req)) {
    sendJson(res, 401, oaiError(401, "Invalid API key provided", "authentication_error"))
    return
  }

  let messages: { role: string; content: string }[]
  try {
    messages = flattenOpenAIMessages(body.messages as { role?: unknown; content?: unknown }[])
  } catch (err) {
    sendJson(res, 400, oaiError(400, (err as Error).message))
    return
  }
  if (messages.length === 0) {
    sendJson(res, 400, oaiError(400, "no text content in messages"))
    return
  }

  const model = typeof body.model === "string" && body.model ? body.model : "router"
  const stream = body.stream === true
  const maxTokens = num(body.max_tokens)
  const temperature = num(body.temperature)
  const target: TargetHint = toTarget(resolveModel(model, gw.router))
  const id = `chatcmpl-${randomUUID()}`
  const created = Math.floor(Date.now() / 1000)
  const before = tokensBefore(gw.router)

  if (!stream) {
    const result = await gw.router.chatMessages(messages, { target, temperature, maxTokens })
    const err = resultError(result)
    if (err) {
      sendJson(res, 500, oaiError(500, err, "server_error"))
      return
    }
    sendJson(res, 200, {
      id,
      object: "chat.completion",
      created,
      model: actualModel(result, gw.router),
      choices: [{ index: 0, message: { role: "assistant", content: result.text }, finish_reason: "stop" }],
      usage: tokensDelta(gw.router, before),
    })
    return
  }

  // Streaming (SSE). The worker phase never leaks control tokens: the router
  // replays a confirmed direct answer through onToken; a delegated response
  // streams live from the remote provider.
  startSse(res)
  let emitted = ""
  let first = true
  const write = (text: string) => {
    if (!text) return
    emitted += text
    const delta = first ? { role: "assistant", content: text } : { content: text }
    first = false
    res.write(
      `data: ${JSON.stringify({
        id,
        object: "chat.completion.chunk",
        created,
        model,
        choices: [{ index: 0, delta, finish_reason: null }],
      })}\n\n`,
    )
  }

  try {
    const result = await gw.router.chatMessages(messages, { target, temperature, maxTokens, onToken: write })
    const rest = result.text.slice(emitted.length)
    for (const c of splitChunks(rest)) write(c)
    const err = resultError(result)
    if (err) {
      res.write(`data: ${JSON.stringify(oaiError(500, err, "server_error"))}\n\n`)
    } else {
      res.write(
        `data: ${JSON.stringify({
          id,
          object: "chat.completion.chunk",
          created,
          model,
          choices: [{ index: 0, delta: {}, finish_reason: "stop" }],
        })}\n\n`,
      )
    }
    res.write("data: [DONE]\n\n")
    res.end()
  } catch (err) {
    res.write(`data: ${JSON.stringify(oaiError(500, `Server error: ${(err as Error).message}`, "server_error"))}\n\n`)
    res.write("data: [DONE]\n\n")
    res.end()
  }
}

function flattenOpenAIMessages(messages: { role?: unknown; content?: unknown }[]): { role: string; content: string }[] {
  const out: { role: string; content: string }[] = []
  for (const m of messages) {
    const role = typeof m?.role === "string" ? m.role : "user"
    const content = m?.content
    if (typeof content === "string") {
      out.push({ role, content })
    } else if (Array.isArray(content)) {
      const texts = (content as { type?: string; text?: unknown }[])
        .filter(p => p?.type === "text" && typeof p.text === "string")
        .map(p => p.text as string)
      if (texts.length) out.push({ role, content: texts.join("\n") })
    }
  }
  return out
}
