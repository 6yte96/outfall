export interface ContextItem {
  type: "file" | "snippet" | "result" | "error"
  path?: string
  content: string
  metadata?: Record<string, unknown>
}

export interface TaskConstraints {
  maxIterations: number
  maxCost: number
  timeoutSec: number
  maxOutputTokens: number
}

export interface Delegation {
  taskId: string
  task: string
  context: ContextItem[]
  allowedTools: string[]
  constraints: TaskConstraints
  responseFormat: {
    requiredSections: string[]
    includeCodeBlocks: boolean
    includeExplanation: boolean
  }
}

export interface Artifact {
  path: string
  action: "created" | "modified" | "deleted"
  diff?: string
}

export interface DelegationResult {
  taskId: string
  success: boolean
  summary: string
  details: string
  artifacts: Artifact[]
  cost: number
  tokensIn: number
  tokensOut: number
  error?: string
  /** Round-trip latency of the upstream call, in ms. */
  latencyMs?: number
}

export interface ProviderAccount {
  /** Human-readable label for logs/status. Defaults to provider name + index. */
  name?: string
  apiKey: string
}

export interface ProviderQuota {
  /** "5h" — rolling window; "daily" — resets each day; "monthly" — resets on the 1st. */
  window: "5h" | "daily" | "monthly"
  /** Combined input+output token budget per window. */
  tokenLimit: number
  /** Local 24h clock (HH:MM) when "daily" windows reset. Defaults to midnight. */
  resetTime?: string
}

export interface ProviderConfig {
  type: "anthropic" | "openai-compat"
  name: string
  apiKey: string
  baseUrl?: string
  models: string[]
  defaultModel?: string
  pricing?: {
    inputPerMtok: number
    outputPerMtok: number
  }
  /** Extra accounts: calls round-robin across apiKey + accounts, failing over on errors. */
  accounts?: ProviderAccount[]
  quota?: ProviderQuota
  enabled: boolean
}

export interface DelegationTarget {
  taskPattern?: string
  provider: string
  model: string
  maxCost?: number
  maxIterations?: number
  /** Ordered failover chain used when this target errors or its quota is exhausted. */
  fallback?: { provider: string; model: string }[]
}

export interface DelegationConfig {
  targets: DelegationTarget[]
  /** Last-resort failover chain, tried after every target's own chain. */
  fallback?: { provider: string; model: string }[]
  defaults: {
    maxCost: number
    maxIterations: number
    timeoutSec: number
  }
}

export interface RouterConfig {
  local: LocalModelConfig
  providers: ProviderConfig[]
  delegation: DelegationConfig
}

export interface LocalModelConfig {
  provider: "node-llama-cpp" | "ollama" | "openai"
  modelPath: string
  nCtx: number
  nGpuLayers: number
  baseUrl?: string
  /** Required when provider is "openai". */
  apiKey?: string
}

export interface PrivacyPatternConfig {
  label: string
  regex: string
  severity: "critical" | "high" | "low"
}

export interface PrivacyConfig {
  enabled: boolean
  /** "rewrite" — the worker model rewrites outbound content before it leaves. */
  mode: "rewrite" | "redact"
  patterns?: PrivacyPatternConfig[]
  /** Hard-block the outbound call if a critical hit remains after sanitizing. */
  blockOnCritical?: boolean
  auditLogPath?: string
}

export interface ToolsConfig {
  enabled: boolean
  allowList: string[]
  cwd: string
  shell?: {
    allowCommands: string[]
    allowAll?: boolean
  }
  web?: {
    searchBaseUrl?: string
    allowedHosts?: string[]
  }
  maxOutputChars?: number
  /** Lossless compression of tool outputs before they re-enter the worker context. */
  compression?: {
    enabled: boolean
    /** Outputs longer than this get compressed. Default 4000. */
    maxInputChars?: number
  }
}

export type StyleMode = "none" | "caveman" | "terse"

export interface ResponseStyleConfig {
  /** Directive injected into the worker system prompt. */
  worker?: StyleMode
  /** Directive injected into the remote delegation prompt. */
  remote?: StyleMode
}

export interface RequestLogConfig {
  /** JSONL path for request records. Defaults to ~/.alone-router/requests.jsonl. */
  path?: string
  enabled: boolean
}

export interface RouterConfig {
  local: LocalModelConfig
  providers: ProviderConfig[]
  delegation: DelegationConfig
  privacy?: PrivacyConfig
  tools?: ToolsConfig
  /** True keeps the old behavior: delegation sends the raw conversation with no privacy gate. */
  legacyDelegation?: boolean
  /** Output-token style directives (caveman / terse). */
  style?: ResponseStyleConfig
  /** Request-level usage logging for analytics. */
  requestLog?: RequestLogConfig
}

export type EventType =
  | "delegation_sent"
  | "delegation_result"
  | "text"
  | "error"
  | "cost_update"
  | "tool_call"
  | "tool_result"
  | "privacy_sanitized"
  | "compression"
  | "fallback"
  | "quota_skip"

export interface RouterEvent {
  type: EventType
  timestamp: string
  data: unknown
}
