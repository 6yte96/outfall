import type { ILocalProvider, GenerateOptions, GenerateResult, ModelStats } from "../src/providers/local/types.js"
import type { IRemoteProvider, ProviderCallResult, ProviderCallOptions } from "../src/providers/remote/types.js"

export class FakeLocal implements ILocalProvider {
  readonly type = "fake-local"
  modelId = "fake-1.5b"
  responses: string[] = []
  promptHistory: { role: string; content: string }[][] = []
  lastOptions: GenerateOptions | undefined

  constructor(responses: string[]) { this.responses = responses }

  async load(): Promise<void> {}
  async unload(): Promise<void> {}

  async generate(
    messages: { role: string; content: string }[],
    options?: GenerateOptions
  ): Promise<GenerateResult> {
    this.promptHistory.push(messages)
    this.lastOptions = options
    const text = this.responses.shift() ?? "Answer: fallback"
    for (const chunk of text.match(/.{1,3}/gs) ?? [text]) {
      options?.onToken?.(chunk)
    }
    return { text, tokensIn: 5, tokensOut: text.length, latencyMs: 10, modelId: this.modelId }
  }

  stats(): ModelStats {
    return {
      modelId: this.modelId,
      status: "ready",
      memoryUsageMb: 0,
      contextUsed: 0,
      contextMax: 8192,
      totalTokensGenerated: 0,
      avgLatencyMs: 10,
    }
  }
}

export class FakeRemote implements IRemoteProvider {
  readonly type = "openai-compat"
  readonly name: string
  result = "fake remote answer"
  calls: { model: string; messages: { role: string; content: string }[] }[] = []

  constructor(name: string) { this.name = name }

  async call(
    model: string,
    messages: { role: string; content: string }[],
    _options?: ProviderCallOptions
  ): Promise<ProviderCallResult> {
    this.calls.push({ model, messages })
    return {
      content: this.result,
      model,
      tokensIn: 50,
      tokensOut: 30,
      cost: 0.01,
      latencyMs: 500,
    }
  }
}

export function configPath(): string {
  return `/tmp/alone-router-test-${Date.now()}-${Math.random().toString(36).slice(2)}.json`
}
