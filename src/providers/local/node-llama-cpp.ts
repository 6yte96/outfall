import type { ILocalProvider, GenerateOptions, GenerateResult, ModelStats } from "./types.js"

interface LlamaModelHandle {
  dispose(): Promise<void> | void
  tokenize(text: string): number[]
  createContext(options: { contextSize: number }): Promise<LlamaContextHandle>
}

interface LlamaContextHandle {
  getSequence(): unknown
  dispose(): Promise<void> | void
}

interface LlamaSessionHandle {
  setChatHistory(history: unknown[]): void
  prompt(prompt: string, options: Record<string, unknown>): Promise<string>
  dispose(): void
}

interface LlamaCppModule {
  getLlama(options?: { gpu?: string | boolean; logger?: unknown }): Promise<{
    loadModel(options: { modelPath: string }): Promise<LlamaModelHandle>
  }>
  LlamaChatSession: new (options: {
    contextSequence: unknown
    systemPrompt?: string
  }) => LlamaSessionHandle
}

export class NodeLlamaCppProvider implements ILocalProvider {
  readonly type = "node-llama-cpp"
  modelId: string = ""
  #model: LlamaModelHandle | null = null
  #totalTokens: number = 0
  #totalLatency: number = 0
  #totalCalls: number = 0
  #error: string | null = null
  #contextMax: number = 8192

  async load(modelPath: string, options?: { nCtx?: number; nGpuLayers?: number }): Promise<void> {
    this.modelId = modelPath
    this.#contextMax = options?.nCtx ?? 8192

    try {
      const mod = await this.#import()
      const llama = await mod.getLlama({ gpu: "auto" })
      this.#model = await llama.loadModel({ modelPath })
      this.#error = null
    } catch (err) {
      this.#error = String(err)
      throw err
    }
  }

  async unload(): Promise<void> {
    if (this.#model) {
      await this.#model.dispose()
      this.#model = null
    }
  }

  async generate(
    messages: { role: string; content: string }[],
    options?: GenerateOptions,
  ): Promise<GenerateResult> {
    if (!this.#model) throw new Error("Model not loaded. Call load() first.")

    const mod = await this.#import()
    const systemMsg = messages.find(m => m.role === "system")?.content
    const nonSystemMsgs = messages.filter(m => m.role !== "system")
    const lastMsg = nonSystemMsgs[nonSystemMsgs.length - 1]?.content ?? ""

    const start = performance.now()
    const context = await this.#model.createContext({ contextSize: this.#contextMax })
    let response = ""

    try {
      const session = new mod.LlamaChatSession({
        contextSequence: context.getSequence(),
        systemPrompt: systemMsg,
      })

      if (nonSystemMsgs.length > 1) {
        const history = []
        for (let i = 0; i < nonSystemMsgs.length - 1; i++) {
          const m = nonSystemMsgs[i]
          if (m.role === "user") {
            history.push({ type: "user" as const, text: m.content })
          } else if (m.role === "assistant") {
            history.push({ type: "model" as const, response: [m.content] })
          } else if (m.role === "tool") {
            // Tool results read back as a user turn so the session history
            // stays a coherent user → assistant(tool call) → tool chain.
            history.push({ type: "user" as const, text: m.content })
          }
        }
        session.setChatHistory(history)
      }

      try {
        response = await session.prompt(lastMsg, {
          temperature: options?.temperature ?? 0.1,
          maxTokens: options?.maxTokens ?? 2048,
          signal: options?.signal,
          onTextChunk: (text: string) => {
            if (options?.signal?.aborted) throw new Error("Generation cancelled by user")
            options?.onToken?.(text)
          },
        })
      } finally {
        session.dispose()
      }
    } finally {
      try { await context.dispose() } catch {}
    }

    const latencyMs = performance.now() - start
    const tokensIn = this.#model.tokenize(lastMsg).length
    const tokensOut = this.#model.tokenize(response).length

    this.#totalTokens += tokensOut
    this.#totalLatency += latencyMs
    this.#totalCalls++

    return {
      text: response.trim(),
      tokensIn,
      tokensOut,
      latencyMs: Math.round(latencyMs),
      modelId: this.modelId,
    }
  }

  stats(): ModelStats {
    return {
      modelId: this.modelId,
      status: this.#model ? "ready" : this.#error ? "error" : "loading",
      memoryUsageMb: Math.round(process.memoryUsage().heapUsed / 1024 / 1024),
      contextUsed: 0,
      contextMax: this.#contextMax,
      totalTokensGenerated: this.#totalTokens,
      avgLatencyMs: this.#totalCalls > 0 ? Math.round(this.#totalLatency / this.#totalCalls) : 0,
      error: this.#error ?? undefined,
    }
  }

  async #import(): Promise<LlamaCppModule> {
    try {
      const mod = await import("node-llama-cpp")
      if (!mod || typeof mod.getLlama !== "function" || typeof mod.LlamaChatSession !== "function") {
        throw new Error("node-llama-cpp module shape mismatch")
      }
      return mod as unknown as LlamaCppModule
    } catch (err) {
      throw new Error(`node-llama-cpp is not installed. Install it with: bun add node-llama-cpp (${String(err)})`)
    }
  }
}
