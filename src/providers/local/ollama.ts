import type { ILocalProvider, GenerateOptions, GenerateResult, ModelStats } from "./types.js"

interface OllamaGenerateResponse {
  model: string
  response: string
  done: boolean
  context: number[]
  total_duration: number
  prompt_eval_count: number
  eval_count: number
}

export class OllamaProvider implements ILocalProvider {
  readonly type = "ollama"
  modelId: string = ""
  #baseUrl: string = "http://localhost:11434"
  #loaded: boolean = false
  #totalTokens: number = 0
  #totalLatency: number = 0
  #totalCalls: number = 0
  #error: string | null = null
  #contextMax: number = 8192

  async load(modelPath: string, options?: { nCtx?: number; baseUrl?: string }): Promise<void> {
    this.modelId = modelPath
    this.#baseUrl = options?.baseUrl ?? "http://localhost:11434"
    this.#contextMax = options?.nCtx ?? 8192

    const res = await fetch(`${this.#baseUrl}/api/tags`)
    if (!res.ok) throw new Error(`Ollama not reachable at ${this.#baseUrl}`)

    const models = await res.json() as { models: { name: string }[] }
    const found = models.models?.some(m => m.name.startsWith(modelPath))
    if (!found) {
      console.warn(`Model "${modelPath}" not found in Ollama. Pull it: ollama pull ${modelPath}`)
    }

    this.#loaded = true
  }

  async unload(): Promise<void> {
    this.#loaded = false
  }

  async generate(
    messages: { role: string; content: string }[],
    options?: GenerateOptions
  ): Promise<GenerateResult> {
    if (!this.#loaded) throw new Error("Model not loaded")

    const prompt = messages.map(m => {
      switch (m.role) {
        case "system": return `system: ${m.content}`
        case "user": return `user: ${m.content}`
        case "assistant": return `assistant: ${m.content}`
        case "tool": return `tool: ${m.content}`
        default: return m.content
      }
    }).join("\n")

    const start = performance.now()

    const res = await fetch(`${this.#baseUrl}/api/generate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        model: this.modelId,
        prompt,
        options: {
          num_predict: options?.maxTokens ?? 2048,
          temperature: options?.temperature ?? 0.1,
          top_p: options?.topP ?? 0.9,
          stop: options?.stop,
        },
        stream: false,
      }),
      signal: options?.signal,
    })

    if (!res.ok) {
      const text = await res.text()
      throw new Error(`Ollama error (${res.status}): ${text}`)
    }

    const data = await res.json() as OllamaGenerateResponse
    if (!data || typeof data.response !== "string") {
      throw new Error(`Ollama returned unexpected response: ${JSON.stringify(data).slice(0, 200)}`)
    }
    const latencyMs = performance.now() - start
    const tokensIn = data.prompt_eval_count ?? 0
    const tokensOut = data.eval_count ?? 0

    this.#totalTokens += tokensOut
    this.#totalLatency += latencyMs
    this.#totalCalls++

    return {
      text: data.response.trim(),
      tokensIn,
      tokensOut,
      latencyMs: Math.round(latencyMs),
      modelId: this.modelId,
    }
  }

  stats(): ModelStats {
    return {
      modelId: this.modelId,
      status: this.#loaded ? "ready" : this.#error ? "error" : "loading",
      memoryUsageMb: 0,
      contextUsed: 0,
      contextMax: this.#contextMax,
      totalTokensGenerated: this.#totalTokens,
      avgLatencyMs: this.#totalCalls > 0 ? Math.round(this.#totalLatency / this.#totalCalls) : 0,
      error: this.#error ?? undefined,
    }
  }
}
