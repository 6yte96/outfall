import type { IRemoteProvider } from "../remote/types.js"
import type { GenerateOptions, GenerateResult, ILocalProvider, LoadOptions, ModelStats } from "./types.js"

/**
 * Runs the "local" worker through any remote OpenAI-compatible endpoint.
 * The worker model stays a small model — the privacy layer guards everything
 * that reaches frontier providers, and nothing else does.
 */
export class RemoteWorkerProvider implements ILocalProvider {
  readonly type = "openai"
  readonly modelId: string
  #remote: IRemoteProvider
  #loaded = false
  #totalTokens = 0
  #totalLatency = 0
  #totalCalls = 0

  constructor(remote: IRemoteProvider, modelId: string) {
    this.#remote = remote
    this.modelId = modelId
  }

  async load(): Promise<void> {
    this.#loaded = true
  }

  async unload(): Promise<void> {
    this.#loaded = false
  }

  async generate(messages: { role: string; content: string }[], options?: GenerateOptions): Promise<GenerateResult> {
    if (!this.#loaded) throw new Error("Model not loaded")
    const res = await this.#remote.call(this.modelId, messages, {
      maxTokens: options?.maxTokens,
      temperature: options?.temperature,
      stream: !!options?.onToken,
      onToken: options?.onToken,
    })
    this.#totalTokens += res.tokensOut
    this.#totalLatency += res.latencyMs
    this.#totalCalls++
    return {
      text: res.content,
      tokensIn: res.tokensIn,
      tokensOut: res.tokensOut,
      latencyMs: res.latencyMs,
      modelId: this.modelId,
    }
  }

  stats(): ModelStats {
    return {
      modelId: this.modelId,
      status: this.#loaded ? "ready" : "loading",
      memoryUsageMb: 0,
      contextUsed: 0,
      contextMax: 8192,
      totalTokensGenerated: this.#totalTokens,
      avgLatencyMs: this.#totalCalls > 0 ? Math.round(this.#totalLatency / this.#totalCalls) : 0,
    }
  }
}
