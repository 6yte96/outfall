export interface ProviderCallOptions {
  maxTokens?: number
  temperature?: number
  /** When true, stream text deltas via onToken as they arrive. */
  stream?: boolean
  /** Receives each text delta during a streaming call. */
  onToken?: (chunk: string) => void
  /** Abort the upstream call (client disconnect, delegation timeout). */
  signal?: AbortSignal
}

export interface ProviderCallResult {
  content: string
  model: string
  tokensIn: number
  tokensOut: number
  cost: number
  latencyMs: number
}

export interface IRemoteProvider {
  readonly type: "anthropic" | "openai-compat"
  readonly name: string

  call(
    model: string,
    messages: { role: string; content: string }[],
    options?: ProviderCallOptions
  ): Promise<ProviderCallResult>
}
