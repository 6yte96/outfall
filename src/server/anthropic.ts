import { randomUUID } from "node:crypto"
import type { IncomingMessage, ServerResponse } from "node:http"
import type { LlmGateway } from "./gateway.js"
import type { TargetHint } from "../core/router.js"
import { resolveModel, toTarget } from "./resolve.js"
import {
  readJson,
  sendJson,
  startSse,
  anthropicError,
  splitChunks,
  num,
  tokensBefore,
  tokensDelta,
  actualModel,
  resultError,
} from "./util.js"

/** POST /v1/messages — Anthropic-compatible messages endpoint. */
export async function handleAnthropicMessages(
  gw: LlmGateway,
  req: IncomingMessage,
  res: ServerResponse,
): Promise<void> {
  let body: Record<string, unknown>
  try {
    body = (await readJson(req)) as Record<string, unknown>
  } catch (err) {
    sendJson(res, 400, anthropicError(400, `Invalid request body: ${(err as Error).message}`))
    return
  }

  if (!Array.isArray(body.messages) || body.messages.length === 0) {
    sendJson(res, 400, anthropicError(400, "messages must be a non-empty array"))
    return
  }
  if (!gw.authorized(req)) {
    sendJson(res, 401, anthropicError(401, "Invalid API key provided", "authentication_error"))
    return
  }

  let messages: { role: string; content: string }[]
  try {
    messages = flattenAnthropicMessages(body.messages as { role?: unknown; content?: unknown }[], body.system)
  } catch (err) {
    sendJson(res, 400, anthropicError(400, (err as Error).message))
    return
  }
  if (messages.length === 0) {
    sendJson(res, 400, anthropicError(400, "no text content in messages"))
    return
  }

  const model = typeof body.model === "string" && body.model ? body.model : "router"
  const stream = body.stream === true
  const maxTokens = num(body.max_tokens) ?? 4096
  const temperature = num(body.temperature)
  const target: TargetHint = toTarget(resolveModel(model, gw.router))
  const id = `msg_${randomUUID()}`
  const before = tokensBefore(gw.router)

  if (!stream) {
    const result = await gw.router.chatMessages(messages, { target, temperature, maxTokens })
    const err = resultError(result)
    if (err) {
      sendJson(res, 500, anthropicError(500, err, "api_error"))
      return
    }
    const usage = tokensDelta(gw.router, before)
    sendJson(res, 200, {
      id,
      type: "message",
      role: "assistant",
      content: [{ type: "text", text: result.text }],
      model: actualModel(result, gw.router),
      stop_reason: "end_turn",
      stop_sequence: null,
      usage: { input_tokens: usage.prompt_tokens, output_tokens: usage.completion_tokens },
    })
    return
  }

  // Streaming: message_start → content_block_start → content_block_delta* →
  // content_block_stop → message_delta → message_stop.
  startSse(res)
  res.write(
    `event: message_start\ndata: ${JSON.stringify({
      type: "message_start",
      message: {
        id,
        type: "message",
        role: "assistant",
        content: [],
        model,
        stop_reason: null,
        stop_sequence: null,
        usage: { input_tokens: 0, output_tokens: 0 },
      },
    })}\n\n`,
  )
  res.write(
    `event: content_block_start\ndata: ${JSON.stringify({
      type: "content_block_start",
      index: 0,
      content_block: { type: "text", text: "" },
    })}\n\n`,
  )

  let emitted = ""
  const write = (text: string) => {
    if (!text) return
    emitted += text
    res.write(
      `event: content_block_delta\ndata: ${JSON.stringify({
        type: "content_block_delta",
        index: 0,
        delta: { type: "text_delta", text },
      })}\n\n`,
    )
  }

  try {
    const result = await gw.router.chatMessages(messages, { target, temperature, maxTokens, onToken: write })
    const rest = result.text.slice(emitted.length)
    for (const c of splitChunks(rest)) write(c)
    const err = resultError(result)
    const usage = tokensDelta(gw.router, before)
    res.write(`event: content_block_stop\ndata: ${JSON.stringify({ type: "content_block_stop", index: 0 })}\n\n`)
    if (err) {
      res.write(`event: error\ndata: ${JSON.stringify(anthropicError(500, err, "api_error"))}\n\n`)
    } else {
      res.write(
        `event: message_delta\ndata: ${JSON.stringify({
          type: "message_delta",
          delta: { stop_reason: "end_turn", stop_sequence: null },
          usage: { output_tokens: usage.completion_tokens },
        })}\n\n`,
      )
    }
    res.write(`event: message_stop\ndata: ${JSON.stringify({ type: "message_stop" })}\n\n`)
    res.end()
  } catch (err) {
    res.write(`event: error\ndata: ${JSON.stringify(anthropicError(500, `Server error: ${(err as Error).message}`, "api_error"))}\n\n`)
    res.end()
  }
}

function flattenAnthropicMessages(
  messages: { role?: unknown; content?: unknown }[],
  system: unknown,
): { role: string; content: string }[] {
  const out: { role: string; content: string }[] = []

  if (typeof system === "string" && system) {
    out.push({ role: "system", content: system })
  } else if (Array.isArray(system)) {
    const texts = (system as { type?: string; text?: unknown }[])
      .filter(b => b?.type === "text" && typeof b.text === "string")
      .map(b => b.text as string)
    if (texts.length) out.push({ role: "system", content: texts.join("\n") })
  }

  for (const m of messages) {
    const role = m?.role === "assistant" ? "assistant" : "user"
    const content = m?.content
    if (typeof content === "string") {
      out.push({ role, content })
      continue
    }
    if (Array.isArray(content)) {
      if ((content as { type?: string }[]).some(b => b?.type === "image")) {
        throw new Error("image content blocks are not supported")
      }
      const texts = (content as { type?: string; text?: unknown }[])
        .filter(b => b?.type === "text" && typeof b.text === "string")
        .map(b => b.text as string)
      if (texts.length) out.push({ role, content: texts.join("\n") })
    }
  }
  return out
}
