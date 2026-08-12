export interface GenerateOptions {
  maxTokens?: number
  temperature?: number
  topP?: number
  stop?: string[]
  signal?: AbortSignal
  /** Called with each text chunk as it is generated (streaming). */
  onToken?: (chunk: string) => void
}

export interface GenerateResult {
  text: string
  tokensIn: number
  tokensOut: number
  latencyMs: number
  modelId: string
}

export interface ModelStats {
  modelId: string
  status: "ready" | "loading" | "error"
  memoryUsageMb: number
  contextUsed: number
  contextMax: number
  totalTokensGenerated: number
  avgLatencyMs: number
  error?: string
}

export interface LoadOptions {
  nCtx?: number
  nGpuLayers?: number
  baseUrl?: string
  [key: string]: unknown
}

export interface ILocalProvider {
  readonly type: string
  readonly modelId: string

  load(modelPath: string, options?: LoadOptions): Promise<void>
  unload(): Promise<void>

  generate(
    messages: { role: string; content: string }[],
    options?: GenerateOptions
  ): Promise<GenerateResult>

  stats(): ModelStats
}
