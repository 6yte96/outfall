import type { PrivacyConfig, PrivacyPatternConfig } from "../shared/types.js"

export type { PrivacyConfig, PrivacyPatternConfig }

export type Severity = "critical" | "high" | "low"

export interface DetectorHit {
  severity: Severity
  label: string
  matches: string[]
}

export type SanitizeOutcome = "pass" | "rewritten" | "redacted" | "blocked"

export interface AuditEntry {
  timestamp: string
  taskId: string
  targetProvider: string
  targetModel: string
  outcome: SanitizeOutcome
  hits: DetectorHit[]
  messagesIn: number
  messagesOut: number
  charsIn: number
  charsOut: number
}

export interface SanitizeResult {
  messages: { role: string; content: string }[]
  outcome: SanitizeOutcome
  hits: DetectorHit[]
  audit: AuditEntry
}
