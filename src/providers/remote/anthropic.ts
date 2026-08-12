import Anthropic from "@anthropic-ai/sdk"
import type { IRemoteProvider, ProviderCallResult, ProviderCallOptions } from "./types.js"

interface AnthropicConfig {
  name: string
  apiKey: string
  models: string[]
  defaultModel?: string
  pricing?: { inputPerMtok: number; outputPerMtok: number }
}

interface AnthropicStreamEvent {
  type: string
  message?: { usage?: { input_tokens?: number; output_tokens?: number } }
  delta?: { type?: string; text?: string }
  usage?: { input_tokens?: number; output_tokens?: number }
}

export class AnthropicProvider implements IRemoteProvider {
  readonly type = "anthropic"
  readonly name: string
  #config: AnthropicConfig
  #client: Anthropic

  constructor(config: AnthropicConfig) {
    this.name = config.name
    this.#config = config
    this.#client = new Anthropic({ apiKey: config.apiKey })
  }

  async call(
    model: string,
    messages: { role: string; content: string }[],
    options?: ProviderCallOptions
  ): Promise<ProviderCallResult> {
    const start = performance.now()
    const systemMsgs = messages.filter(m => m.role === "system")
    const chatMsgs = messages.filter(m => m.role !== "system")
    const base = {
      model,
      max_tokens: options?.maxTokens ?? 4096,
      system: systemMsgs.map(m => m.content).join("\n"),
      messages: chatMsgs.map(m => ({ role: m.role as "user" | "assistant", content: m.content })),
    }

    let content = ""
    let tokensIn = 0
    let tokensOut = 0

    if (options?.stream) {
      const stream = await this.#client.messages.create({
        ...base,
        stream: true as const,
      }, { signal: options?.signal })
      for await (const raw of stream) {
        const ev = raw as unknown as AnthropicStreamEvent
        if (ev.type === "message_start") {
          tokensIn = ev.message?.usage?.input_tokens ?? 0
        } else if (ev.type === "content_block_delta") {
          if (ev.delta?.type === "text_delta" && ev.delta.text) {
            content += ev.delta.text
            options.onToken?.(ev.delta.text)
          }
        } else if (ev.type === "message_delta") {
          tokensOut = ev.usage?.output_tokens ?? 0
        }
      }
    } else {
      const res = await this.#client.messages.create(base, { signal: options?.signal })
      content = Array.isArray(res.content) ? res.content.map(c => c.type === "text" ? c.text : "").join("") : ""
      tokensIn = res.usage?.input_tokens ?? 0
      tokensOut = res.usage?.output_tokens ?? 0
    }

    const durationMs = performance.now() - start
    return {
      content,
      model,
      tokensIn,
      tokensOut,
      cost: this.#estimateCost(tokensIn, tokensOut),
      latencyMs: Math.round(durationMs),
    }
  }

  #estimateCost(tokensIn: number, tokensOut: number): number {
    const p = this.#config.pricing
    if (!p) return 0
    return (tokensIn / 1_000_000) * p.inputPerMtok
         + (tokensOut / 1_000_000) * p.outputPerMtok
  }
}
