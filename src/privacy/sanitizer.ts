import type { ILocalProvider } from "../providers/local/types.js"
import { AuditLogger } from "./audit.js"
import { detectCriticalInfo, redactText } from "./detector.js"
import type { DetectorHit, PrivacyConfig, SanitizeResult } from "./types.js"

interface SanitizeRequest {
  taskId: string
  targetProvider: string
  targetModel: string
}

/**
 * The privacy gate between the worker and any remote AI. Nothing leaves the
 * perimeter without passing through here: outbound messages are scanned for
 * critical info, and when found, the worker model itself rewrites them into
 * sanitized form before forwarding.
 */
export class PrivacySanitizer {
  #config: PrivacyConfig
  #audit: AuditLogger
  #worker: ILocalProvider | null

  constructor(config: PrivacyConfig, worker: ILocalProvider | null, audit?: AuditLogger) {
    this.#config = config
    this.#worker = worker
    this.#audit = audit ?? new AuditLogger(config.auditLogPath)
  }

  get config(): PrivacyConfig {
    return this.#config
  }

  get audit(): AuditLogger {
    return this.#audit
  }

  /** Swap the underlying config (dashboard config editor) and rewrite worker. */
  reconfigure(config: PrivacyConfig, worker?: ILocalProvider | null): void {
    this.#config = config
    if (worker !== undefined) this.#worker = worker
  }

  async sanitize(
    messages: { role: string; content: string }[],
    req: SanitizeRequest,
  ): Promise<SanitizeResult> {
    const charsIn = messages.reduce((a, m) => a + m.content.length, 0)
    const allHits = this.#scan(messages)

    if (allHits.length === 0) {
      const audit = {
        timestamp: new Date().toISOString(),
        taskId: req.taskId,
        targetProvider: req.targetProvider,
        targetModel: req.targetModel,
        outcome: "pass" as const,
        hits: [],
        messagesIn: messages.length,
        messagesOut: messages.length,
        charsIn,
        charsOut: charsIn,
      }
      await this.#audit.record(audit)
      return { messages, outcome: "pass", hits: [], audit }
    }

    let out = messages
    let outcome: SanitizeResult["outcome"] = "redacted"

    if (this.#config.mode === "rewrite" && this.#worker) {
      const rewritten = await this.#rewrite(messages, allHits)
      if (rewritten) {
        out = rewritten
        outcome = "rewritten"
      } else if (this.#config.blockOnCritical && allHits.some(h => h.severity === "critical")) {
        return this.#block(messages, allHits, req, charsIn)
      }
    }

    const remaining = this.#scan(out)
    if (remaining.length > 0) {
      out = out.map(m => ({ role: m.role, content: redactText(m.content, remaining) }))
      outcome = "redacted"
    }

    const stillCritical = this.#scan(out).filter(h => h.severity === "critical").length > 0
    if (stillCritical && this.#config.blockOnCritical) {
      return this.#block(messages, remaining, req, charsIn)
    }

    const charsOut = out.reduce((a, m) => a + m.content.length, 0)
    const audit = {
      timestamp: new Date().toISOString(),
      taskId: req.taskId,
      targetProvider: req.targetProvider,
      targetModel: req.targetModel,
      outcome,
      hits: allHits,
      messagesIn: messages.length,
      messagesOut: out.length,
      charsIn,
      charsOut,
    }
    await this.#audit.record(audit)
    return { messages: out, outcome, hits: allHits, audit }
  }

  #scan(messages: { role: string; content: string }[]): DetectorHit[] {
    const all: DetectorHit[] = []
    for (const m of messages) {
      all.push(...detectCriticalInfo(m.content, { custom: this.#config.patterns }))
    }
    return all
  }

  async #block(
    messages: { role: string; content: string }[],
    hits: DetectorHit[],
    req: SanitizeRequest,
    charsIn: number,
  ): Promise<SanitizeResult> {
    const audit = {
      timestamp: new Date().toISOString(),
      taskId: req.taskId,
      targetProvider: req.targetProvider,
      targetModel: req.targetModel,
      outcome: "blocked" as const,
      hits,
      messagesIn: messages.length,
      messagesOut: 0,
      charsIn,
      charsOut: 0,
    }
    await this.#audit.record(audit)
    return { messages: [], outcome: "blocked", hits, audit }
  }

  async #rewrite(
    messages: { role: string; content: string }[],
    hits: DetectorHit[],
  ): Promise<{ role: string; content: string }[] | null> {
    const flagged = messages.map((m, i) => ({ i, ...m })).filter(m => m.content.length > 0)
    const labels = [...new Set(hits.map(h => h.label))].join(", ")
    const prompt = [
      `You are the privacy rewrite step inside an enterprise AI gateway.`,
      `The following conversation contains sensitive information (${labels}) that must never`,
      `reach an external AI model.`,
      `Rewrite EVERY message below into a sanitized version:`,
      `- Replace each sensitive value with a placeholder like [EMAIL], [API-KEY], [TOKEN], [IP].`,
      `- Keep the structure, intent, and non-sensitive content intact.`,
      `- Output exactly one line per message: "MSG <index>: <sanitized text>"`,
      ``,
      ...flagged.map(m => `MSG ${m.i}: ${m.content}`),
    ].join("\n")

    try {
      const res = await this.#worker!.generate(
        [
          { role: "system", content: "You output only sanitized rewrites, never the original sensitive text." },
          { role: "user", content: prompt },
        ],
        { maxTokens: 1024, temperature: 0.1, stop: ["<|im_end|>"] },
      )
      const out = [...messages]
      const msgRe = /^MSG\s+(\d+):\s*([\s\S]*)$/gm
      let seen = 0
      for (const m of res.text.matchAll(msgRe)) {
        const idx = Number(m[1])
        const text = m[2].trim()
        if (out[idx] && text) {
          out[idx] = { ...out[idx], content: text }
          seen++
        }
      }
      return seen === flagged.length ? out : null
    } catch {
      return null
    }
  }
}
