import OpenAI from "openai"
import type { IRemoteProvider, ProviderCallResult, ProviderCallOptions } from "./types.js"

interface OpenAICompatConfig {
  name: string
  apiKey: string
  baseUrl?: string
  models: string[]
  defaultModel?: string
  pricing?: { inputPerMtok: number; outputPerMtok: number }
}

export class OpenAICompatProvider implements IRemoteProvider {
  readonly type = "openai-compat"
  readonly name: string
  #config: OpenAICompatConfig
  #client: OpenAI

  constructor(config: OpenAICompatConfig) {
    this.name = config.name
    this.#config = config
    this.#client = new OpenAI({
      apiKey: config.apiKey,
      baseURL: config.baseUrl,
    })
  }

  async call(
    model: string,
    messages: { role: string; content: string }[],
    options?: ProviderCallOptions
  ): Promise<ProviderCallResult> {
    const start = performance.now()
    const base = {
      model,
      messages: messages as OpenAI.Chat.ChatCompletionMessageParam[],
      max_tokens: options?.maxTokens ?? 4096,
      temperature: options?.temperature ?? 0.1,
    }

    let content = ""
    let tokensIn = 0
    let tokensOut = 0
    let actualModel = model

    if (options?.stream) {
      const stream = await this.#client.chat.completions.create({
        ...base,
        stream: true as const,
        stream_options: { include_usage: true },
      }, { signal: options?.signal })
      for await (const chunk of stream) {
        actualModel = chunk.model ?? actualModel
        if (chunk.usage) {
          tokensIn = chunk.usage.prompt_tokens ?? tokensIn
          tokensOut = chunk.usage.completion_tokens ?? tokensOut
        }
        const delta = chunk.choices?.[0]?.delta?.content
        if (delta) {
          content += delta
          options.onToken?.(delta)
        }
      }
    } else {
      const res = await this.#client.chat.completions.create(base, { signal: options?.signal })
      actualModel = res.model ?? model
      content = res.choices?.[0]?.message?.content ?? ""
      tokensIn = res.usage?.prompt_tokens ?? 0
      tokensOut = res.usage?.completion_tokens ?? 0
    }

    const durationMs = performance.now() - start
    return {
      content,
      model: actualModel,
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
