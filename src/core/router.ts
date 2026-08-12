import { randomUUID } from "node:crypto"
import type { ILocalProvider } from "../providers/local/types.js"
import { RemoteProviderRegistry } from "../providers/registry.js"
import type { IRemoteProvider } from "../providers/remote/types.js"
import { PrivacySanitizer } from "../privacy/sanitizer.js"
import type { Delegation, DelegationResult, DelegationTarget, LocalModelConfig, RouterConfig, RouterEvent, StyleMode } from "../shared/types.js"
import { createEvent } from "../shared/protocol.js"
import { extractToolCalls, stripToolTokens, formatToolResult } from "../tools/protocol.js"
import { compressToolOutput } from "../tools/compress.js"
import { StandardToolRegistry } from "../tools/registry.js"
import { ConfigManager } from "./config.js"
import { CostTracker } from "./cost-tracker.js"
import { QuotaTracker } from "./quota.js"
import { RequestLog } from "./request-log.js"
import { hasDelegateSignal, extractDelegateReason, shouldDelegate, stripControlTokens } from "./decision.js"

const chunkText = (text: string, size = 2): string[] =>
  text.match(new RegExp(`.{1,${size}}`, "gs")) ?? [text]

export interface ChatOptions {
  onEvent?: (event: RouterEvent) => void
  /** Called with each generated text chunk as it streams in. */
  onToken?: (chunk: string) => void
  signal?: AbortSignal
}

export interface ChatResult {
  text: string
  events: RouterEvent[]
  costTracker: CostTracker
}

export interface ChatMessage {
  role: string
  content: string
}

export type TargetHint =
  | { mode: "auto" }
  | { mode: "worker-only" }
  | { mode: "remote"; provider: string; model: string }

export interface ChatMessagesOptions {
  onEvent?: (event: RouterEvent) => void
  onToken?: (chunk: string) => void
  signal?: AbortSignal
  /** Where to route: config-based ("auto"), worker-only, or an explicit remote target. */
  target?: TargetHint
  temperature?: number
  maxTokens?: number
}

export interface RouterDeps {
  local?: ILocalProvider
  remotes?: IRemoteProvider[]
  quota?: QuotaTracker
  requestLog?: RequestLog
}

export interface CompressionStats {
  calls: number
  savedChars: number
}

interface WorkerState {
  messages: { role: string; content: string }[]
  iteration: number
}

interface ChainEntry {
  provider: string
  model: string
  maxCost?: number
  maxIterations?: number
}

export class AloneRouter {
  readonly config: ConfigManager
  readonly costTracker: CostTracker
  readonly remotes: RemoteProviderRegistry
  readonly quota: QuotaTracker
  readonly requestLog: RequestLog
  local: ILocalProvider | null = null
  tools: StandardToolRegistry | null = null
  sanitizer: PrivacySanitizer | null = null
  #globalListeners = new Set<(ev: RouterEvent) => void>()
  #compressionCalls = 0
  #compressionSavedChars = 0

  /** Subscribe to every event from all chat calls (dashboard/SSE feed). */
  onEvent(listener: (ev: RouterEvent) => void): () => void {
    this.#globalListeners.add(listener)
    return () => this.#globalListeners.delete(listener)
  }

  private constructor(config: ConfigManager, deps?: RouterDeps) {
    this.config = config
    this.costTracker = new CostTracker()
    this.remotes = new RemoteProviderRegistry()
    this.quota = deps?.quota ?? new QuotaTracker({
      storePath: `${config.sourcePath}.quota.json`,
      quotas: {},
    })
    this.quota.setQuotas(quotaMap(config.providers))
    this.requestLog = deps?.requestLog ?? new RequestLog(
      config.requestLog?.enabled ? (config.requestLog.path ?? `${config.sourcePath}.requests.jsonl`) : null,
    )

    if (deps?.local) this.local = deps.local
    for (const p of deps?.remotes ?? []) {
      this.remotes.register(p)
    }
    this.#rebuildTools()
    this.#rebuildPrivacy()
  }

  static async init(customConfigPath?: string, deps?: RouterDeps): Promise<AloneRouter> {
    const config = await ConfigManager.load(customConfigPath)
    if (!deps?.quota) {
      deps = { ...deps }
      deps.quota = await QuotaTracker.load({
        storePath: `${config.sourcePath}.quota.json`,
        quotas: quotaMap(config.providers),
      })
    }
    const router = new AloneRouter(config, deps)

    if (!deps?.local) {
      router.local = await AloneRouter.#buildLocal(config.local)
    }

    if (!deps?.remotes?.length) {
      for (const p of config.providers) {
        if (p.enabled) router.remotes.register(p)
      }
    }

    if (router.local) {
      const stats = router.local.stats()
      console.error(`[alone-router] worker: ${stats.modelId} (${stats.status})`)
    }
    if (router.sanitizer && router.local) router.sanitizer.reconfigure(router.config.privacy, router.local)
    if (router.remotes.list().length) {
      console.error(`[alone-router] remotes: ${router.remotes.list().join(", ")}`)
    }
    if (router.tools?.list().length) {
      console.error(`[alone-router] tools: ${router.tools.list().join(", ")}`)
    }

    return router
  }

  ready(): boolean {
    return this.local !== null || this.remotes.list().length > 0
  }

  /** Apply a partial config patch at runtime (dashboard config editor). */
  async applyConfig(patch: Partial<RouterConfig>): Promise<void> {
    this.config.update(patch)
    if (patch.tools !== undefined) this.#rebuildTools()
    if (patch.privacy !== undefined) this.#rebuildPrivacy()
    if (patch.providers !== undefined) this.#rebuildRemotes()
    if (patch.local !== undefined) await this.#reloadLocal()
  }

  #rebuildTools(): void {
    const t = this.config.tools
    if (!t.enabled) {
      this.tools = null
      return
    }
    this.tools = new StandardToolRegistry({
      cwd: t.cwd,
      allowList: t.allowList,
      maxOutputChars: t.maxOutputChars,
      shell: t.shell,
      web: t.web,
      log: (msg) => console.error(`[alone-router] tool: ${msg}`),
    })
  }

  #rebuildPrivacy(): void {
    const p = this.config.privacy
    if (!p.enabled) {
      this.sanitizer = null
      return
    }
    if (this.sanitizer) this.sanitizer.reconfigure(p)
    else this.sanitizer = new PrivacySanitizer(p, this.local)
  }

  /** Re-register remote provider pools + quotas from the current config. */
  #rebuildRemotes(): void {
    for (const name of this.remotes.list()) this.remotes.remove(name)
    for (const p of this.config.providers) {
      if (p.enabled) this.remotes.register(p)
    }
    this.quota.setQuotas(quotaMap(this.config.providers))
  }

  /** Load the local worker described by `ls`; null + console error on failure. */
  static async #buildLocal(ls: LocalModelConfig): Promise<ILocalProvider | null> {
    try {
      if (ls.provider === "node-llama-cpp") {
        const { NodeLlamaCppProvider } = await import("../providers/local/node-llama-cpp.js")
        const provider = new NodeLlamaCppProvider()
        await provider.load(ls.modelPath, { nCtx: ls.nCtx, nGpuLayers: ls.nGpuLayers })
        return provider
      }
      if (ls.provider === "openai") {
        const { OpenAICompatProvider } = await import("../providers/remote/openai-compat.js")
        const { RemoteWorkerProvider } = await import("../providers/local/remote-worker.js")
        const remote = new OpenAICompatProvider({
          name: "worker",
          apiKey: ls.apiKey ?? "unused",
          baseUrl: ls.baseUrl,
          models: [ls.modelPath],
        })
        const provider = new RemoteWorkerProvider(remote, ls.modelPath)
        await provider.load()
        return provider
      }
      const { OllamaProvider } = await import("../providers/local/ollama.js")
      const provider = new OllamaProvider()
      await provider.load(ls.modelPath, { nCtx: ls.nCtx, baseUrl: ls.baseUrl })
      return provider
    } catch (err) {
      console.error(
        `[alone-router] local model not loaded (${ls.provider} / ${ls.modelPath}): ${(err as Error).message} — ` +
          `set it up at /dashboard → CONFIG → LOCAL WORKER (or leave empty to run remote-only)`,
      )
      return null
    }
  }

  /**
   * Swap the local worker to the current config. A failed load leaves
   * `local = null` (status shows no worker) — config is still applied, since
   * the runner may simply be unreachable right now.
   */
  async #reloadLocal(): Promise<void> {
    if (this.local) await this.local.unload().catch(() => {})
    this.local = await AloneRouter.#buildLocal(this.config.local)
    if (this.sanitizer) this.sanitizer.reconfigure(this.config.privacy, this.local)
  }

  async chat(message: string, opts?: ChatOptions): Promise<ChatResult> {
    const emit = opts?.onEvent ?? (() => {})
    const events: RouterEvent[] = []
    const track = (ev: RouterEvent) => {
      events.push(ev)
      emit(ev)
      for (const l of this.#globalListeners) l(ev)
    }

    track(createEvent("text", { text: `You: ${message}` }))

    if (!this.local && this.remotes.list().length === 0) {
      const err = "No local model loaded and no remote providers configured."
      track(createEvent("error", { error: err }))
      return { text: err, events, costTracker: this.costTracker }
    }

    const state: WorkerState = {
      messages: [
        { role: "system", content: this.#workerPrompt() },
        { role: "user", content: message },
      ],
      iteration: 0,
    }

    if (this.local) {
      const result = await this.#runWorker(state, track, events, opts?.onToken, opts?.signal)
      if (result) return result
    }

    if (this.remotes.list().length === 0) {
      const msg = "Task was delegated but no remote provider is configured."
      track(createEvent("error", { error: msg }))
      return { text: msg, events, costTracker: this.costTracker }
    }

    return this.#delegate(message, state, track, events)
  }

  /**
   * Full-conversation entry point for gateway use: accepts arbitrary message
   * history and an explicit routing target. The worker still gets first crack.
   */
  async chatMessages(messages: ChatMessage[], opts: ChatMessagesOptions = {}): Promise<ChatResult> {
    const emit = opts?.onEvent ?? (() => {})
    const events: RouterEvent[] = []
    const track = (ev: RouterEvent) => {
      events.push(ev)
      emit(ev)
      for (const l of this.#globalListeners) l(ev)
    }

    if (!this.local && this.remotes.list().length === 0) {
      const err = "No local model loaded and no remote providers configured."
      track(createEvent("error", { error: err }))
      return { text: err, events, costTracker: this.costTracker }
    }

    const clientSystems = messages.filter(m => m.role === "system").map(m => m.content)
    const rest = messages.filter(m => m.role !== "system")
    const state: WorkerState = {
      messages: [
        {
          role: "system",
          content: clientSystems.length
            ? `${this.#workerPrompt()}\n\nClient instructions:\n${clientSystems.join("\n\n")}`
            : this.#workerPrompt(),
        },
        ...rest,
      ],
      iteration: 0,
    }
    const task = [...rest].reverse().find(m => m.role === "user")?.content ?? ""

    if (this.local) {
      const result = await this.#runWorker(state, track, events, opts?.onToken, opts?.signal)
      if (result) return result
    }

    if (opts.target?.mode === "worker-only") {
      const msg = "Worker could not answer directly."
      track(createEvent("error", { error: msg }))
      return { text: msg, events, costTracker: this.costTracker }
    }

    if (this.remotes.list().length === 0) {
      const msg = "Task was delegated but no remote provider is configured."
      track(createEvent("error", { error: msg }))
      return { text: msg, events, costTracker: this.costTracker }
    }

    return this.#delegate(task, state, track, events, opts?.target, opts?.onToken, opts?.temperature, opts?.maxTokens, opts?.signal)
  }

  async #runWorker(
    state: WorkerState,
    track: (ev: RouterEvent) => void,
    events: RouterEvent[],
    onToken?: (chunk: string) => void,
    signal?: AbortSignal,
  ): Promise<ChatResult | null> {
    const maxIter = this.config.delegation.defaults.maxIterations
    const maxToolCalls = 12
    let toolCalls = 0

    while (state.iteration < maxIter && this.local) {
      if (signal?.aborted) {
        const msg = "Generation cancelled by user."
        track(createEvent("text", { text: `Worker: ${msg}` }))
        return { text: msg, events, costTracker: this.costTracker }
      }
      state.iteration++

      let response: string
      try {
        const gen = await this.local.generate(state.messages, {
          maxTokens: 512,
          temperature: 0.1,
          stop: ["<|im_end|>"],
          signal,
        })
        response = gen.text

        this.costTracker.record({
          timestamp: new Date().toISOString(),
          tier: "worker",
          model: this.local.modelId,
          tokensIn: gen.tokensIn,
          tokensOut: gen.tokensOut,
          cost: 0,
          latencyMs: gen.latencyMs,
        })
        this.requestLog.record({
          ts: new Date().toISOString(),
          kind: "worker",
          model: this.local.modelId,
          tokensIn: gen.tokensIn,
          tokensOut: gen.tokensOut,
          cost: 0,
          latencyMs: gen.latencyMs,
          ok: true,
        })
        track(createEvent("cost_update", this.costTracker.summary()))
      } catch (err) {
        const msg = `Worker error: ${err}`
        track(createEvent("error", { error: msg }))
        return { text: msg, events, costTracker: this.costTracker }
      }

      const calls = extractToolCalls(response)
      if (calls.length > 0) {
        if (!this.tools) {
          track(createEvent("error", { error: "Worker requested tools but no tools are enabled." }))
          return { text: "Worker requested tools but no tools are enabled.", events, costTracker: this.costTracker }
        }
        // Keep the worker's own tool-call turn in the transcript so every
        // local provider sees a coherent user → assistant(TOOL) → tool chain.
        // Without it, multi-step chains (list → read → answer) lose context.
        const callTurn = stripControlTokens(response)
        if (callTurn) state.messages.push({ role: "assistant", content: callTurn })
        for (const call of calls) {
          if (toolCalls >= maxToolCalls) {
            track(createEvent("error", { error: `Tool call limit reached (${maxToolCalls}).` }))
            return { text: `Tool call limit reached (${maxToolCalls}).`, events, costTracker: this.costTracker }
          }
          toolCalls++
          track(createEvent("tool_call", { name: call.name, args: call.args, iteration: state.iteration }))
          const res = await this.tools.execute(call.name, call.args)

          let toolOutput = res.output
          const comp = this.config.tools?.compression
          const threshold = comp?.maxInputChars ?? 4000
          if (comp?.enabled && toolOutput.length > threshold) {
            const c = compressToolOutput(toolOutput, { maxInputChars: threshold })
            if (c.filter !== "none") {
              this.#compressionCalls++
              this.#compressionSavedChars += c.savedChars
              toolOutput = c.text
              track(createEvent("compression", {
                name: call.name,
                filter: c.filter,
                beforeChars: res.output.length,
                afterChars: c.text.length,
                savedChars: c.savedChars,
              }))
            }
          }

          state.messages.push({ role: "tool", content: formatToolResult(call.name, toolOutput) })
          track(createEvent("tool_result", { name: call.name, ok: res.ok, outputLength: toolOutput.length }))
        }
        continue
      }

      if (hasDelegateSignal(response)) {
        track(createEvent("delegation_sent", {
          reason: extractDelegateReason(response),
          iteration: state.iteration,
        }))
        return null
      }

      if (shouldDelegate(response)) {
        track(createEvent("delegation_sent", {
          reason: "Worker answered with instructions or refusal instead of handling the request",
          iteration: state.iteration,
        }))
        return null
      }

      const clean = stripControlTokens(response)
      if (!clean) continue
      state.messages.push({ role: "assistant", content: clean })
      track(createEvent("text", { text: `Worker: ${clean}` }))
      // Worker tokens are only safe to forward after the routing decision: a
      // direct answer is replayed here; a DELEGATE response never leaks.
      if (onToken) for (const chunk of chunkText(clean)) onToken(chunk)
      return { text: clean, events, costTracker: this.costTracker }
    }

    if (this.remotes.list().length === 0) {
      const msg = `Worker failed to respond after ${maxIter} attempts and no remote provider is configured.`
      track(createEvent("error", { error: msg }))
      return { text: msg, events, costTracker: this.costTracker }
    }

    track(createEvent("delegation_sent", {
      reason: `Worker produced no usable response in ${maxIter} attempts`,
      iteration: state.iteration,
    }))
    return null
  }

  async #delegate(
    message: string,
    state: WorkerState,
    track: (ev: RouterEvent) => void,
    events: RouterEvent[],
    targetHint?: TargetHint,
    onToken?: (chunk: string) => void,
    temperature?: number,
    maxTokens?: number,
    signal?: AbortSignal,
  ): Promise<ChatResult> {
    const chain = this.#buildChain(message, targetHint)
    if (chain.length === 0) {
      const err = "No matching delegation target found and no fallback configured."
      track(createEvent("error", { error: err }))
      return { text: err, events, costTracker: this.costTracker }
    }

    const taskId = randomUUID()
    const contextMessages = state.messages.filter(m => m.role !== "system")
    const sanitizedByProvider = new Map<string, { messages: { role: string; content: string }[]; hits: { label: string; severity: string; count: number }[] }>()
    let prev: { provider: string; model: string } | null = null
    let result: DelegationResult | null = null
    let won: { provider: string; model: string } | null = null
    let attempted: string[] = []
    let skippedQuotas: string[] = []

    for (const target of chain) {
      const quota = this.quota.state(target.provider)
      if (quota?.exhausted) {
        skippedQuotas.push(`${target.provider}/${target.model} (${quota.percentUsed}%)`)
        track(createEvent("quota_skip", {
          ...quota,
          provider: target.provider,
          model: target.model,
        }))
        continue
      }
      if (!this.remotes.get(target.provider)) continue

      if (prev) {
        track(createEvent("fallback", {
          from: `${prev.provider}/${prev.model}`,
          to: `${target.provider}/${target.model}`,
          reason: "previous delegation target failed",
          attempted: [...attempted],
        }))
      }
      attempted.push(`${target.provider}/${target.model}`)

      let outbound: { role: string; content: string }[] = contextMessages
      let sanitizedHits: { label: string; severity: string; count: number }[] = []
      let sanitizedOutcome: string | null = null
      if (this.sanitizer && !this.config.legacyDelegation) {
        const cached = sanitizedByProvider.get(target.provider)
        let res
        if (cached) {
          ({ messages: outbound, hits: sanitizedHits } = cached)
          res = { outcome: "clean", hits: [] }
        } else {
          res = await this.sanitizer.sanitize(contextMessages, {
            taskId,
            targetProvider: target.provider,
            targetModel: target.model,
          })
          if (res.outcome === "blocked") {
            const msg = "Delegation blocked: critical information could not be sanitized."
            track(createEvent("error", { error: msg, hits: res.hits }))
            return { text: msg, events, costTracker: this.costTracker }
          }
          outbound = res.messages
          sanitizedHits = res.hits.map(h => ({ label: h.label, severity: h.severity, count: h.matches.length }))
          sanitizedByProvider.set(target.provider, { messages: outbound, hits: sanitizedHits })
          sanitizedOutcome = res.outcome
        }
        if (sanitizedOutcome || !cached) {
          track(createEvent("privacy_sanitized", {
            outcome: sanitizedOutcome ?? "clean",
            hits: sanitizedHits,
            taskId,
          }))
        }
      }

      track(createEvent("delegation_sent", {
        provider: target.provider,
        model: target.model,
        contextSize: contextMessages.length,
        attempted,
      }))

      const sanitizedTask = [...outbound].reverse().find(m => m.role === "user")?.content ?? message
      const delegation: Delegation = {
        taskId,
        task: sanitizedTask,
        context: outbound.map(m => ({ type: "snippet" as const, content: `${m.role}: ${m.content}` })),
        allowedTools: [],
        constraints: {
          maxIterations: target.maxIterations ?? this.config.delegation.defaults.maxIterations,
          maxCost: target.maxCost ?? this.config.delegation.defaults.maxCost,
          timeoutSec: this.config.delegation.defaults.timeoutSec,
          maxOutputTokens: maxTokens ?? 4096,
        },
        responseFormat: {
          requiredSections: ["analysis", "changes"],
          includeCodeBlocks: true,
          includeExplanation: true,
        },
      }

      const res = await this.#callRemote(target.provider, target.model, delegation, onToken, temperature, maxTokens, signal)
      if (res.success) {
        result = res
        won = target
        this.quota.record(target.provider, res.tokensIn + res.tokensOut)
        break
      }
      prev = target
    }

    if (!result) {
      const quotaNote = skippedQuotas.length ? ` (quota-exhausted: ${skippedQuotas.join(", ")})` : ""
      const err = `Delegation failed on all ${attempted.length || "available"} target${attempted.length === 1 ? "" : "s"}: ${attempted.join(", ") || "none"}${quotaNote}.`
      track(createEvent("error", { error: err }))
      return { text: err, events, costTracker: this.costTracker }
    }

    track(createEvent("delegation_result", result))

    this.costTracker.record({
      timestamp: new Date().toISOString(),
      tier: "remote",
      provider: won?.provider,
      model: won?.model,
      tokensIn: result.tokensIn,
      tokensOut: result.tokensOut,
      cost: result.cost,
      latencyMs: result.latencyMs ?? 0,
    })
    this.requestLog.record({
      ts: new Date().toISOString(),
      kind: "remote",
      provider: won?.provider,
      model: won?.model,
      tokensIn: result.tokensIn,
      tokensOut: result.tokensOut,
      cost: result.cost,
      latencyMs: result.latencyMs ?? 0,
      ok: true,
    })
    track(createEvent("cost_update", this.costTracker.summary()))

    const text = result.details || result.summary
    const display = text.length > 300 ? `${text.slice(0, 300)}...` : text
    track(createEvent("text", { text: `Remote: ${display}` }))
    return { text, events, costTracker: this.costTracker }
  }

  async #callRemote(
    providerName: string,
    model: string,
    d: Delegation,
    onToken?: (chunk: string) => void,
    temperature?: number,
    maxTokens?: number,
    signal?: AbortSignal,
  ): Promise<DelegationResult> {
    const contextStr = d.context.map(c => `--- ${c.path ?? c.type} ---\n${c.content}`).join("\n\n")
    const formatReq = [
      `Required response format:`,
      `- sections: ${d.responseFormat.requiredSections.join(", ")}`,
      d.responseFormat.includeCodeBlocks ? `- include code blocks where relevant` : "",
      d.responseFormat.includeExplanation ? `- explain your reasoning briefly` : "",
      `- stay within a $${d.constraints.maxCost} budget`,
    ].filter(Boolean).join("\n")
    const prompt = `${d.task}\n\n${contextStr ? `Context:\n${contextStr}\n\n` : ""}${formatReq}`

    // Enforce the delegation timeout contract: a hung upstream must not hang
    // the gateway stream. Combine the per-call timeout with the caller's own
    // AbortSignal (e.g. client disconnect) into one controller.
    const timeoutMs = (d.constraints.timeoutSec ?? 120) * 1000
    const abort = new AbortController()
    const timer = setTimeout(() => abort.abort(new Error(`Delegation timed out after ${d.constraints.timeoutSec}s`)), timeoutMs)
    if (signal?.aborted) abort.abort()
    const onCallerAbort = () => abort.abort()
    signal?.addEventListener("abort", onCallerAbort, { once: true })

    try {
      const res = await this.remotes.call(providerName, model, [
        { role: "system", content: this.#remotePrompt() },
        { role: "user", content: prompt },
      ], {
        maxTokens: maxTokens ?? d.constraints.maxOutputTokens,
        temperature,
        stream: !!onToken,
        onToken,
        signal: abort.signal,
      })
      return {
        taskId: d.taskId,
        success: true,
        summary: res.content.slice(0, 120),
        details: res.content,
        artifacts: [],
        cost: res.cost,
        tokensIn: res.tokensIn,
        tokensOut: res.tokensOut,
        latencyMs: res.latencyMs,
      }
    } catch (err) {
      return {
        taskId: d.taskId,
        success: false,
        summary: "Delegation failed",
        details: "",
        artifacts: [],
        cost: 0,
        tokensIn: 0,
        tokensOut: 0,
        error: String(err),
      }
    } finally {
      clearTimeout(timer)
      signal?.removeEventListener("abort", onCallerAbort)
    }
  }

  #styleDirective(mode: StyleMode | undefined, kind: "worker" | "remote"): string {
    switch (mode) {
      case "caveman":
        return `\nStyle: respond in short, direct caveman-style sentences. Minimal filler words, zero
fluff, keep every technical detail and fact intact. Short sentences beat long ones.
(Example: "Diff apply. Tests pass. Done." not "I have successfully applied the changes...")`
      case "terse":
        return `\nStyle: be terse — the shortest correct answer. Prefer concrete content (code, data,
facts) over prose. No disclaimers, no summaries, no polite padding.`
      default:
        return ""
    }
  }

  #workerPrompt(): string {
    const tools = this.tools?.list()
    const toolBlock = tools?.length
      ? `\nYou have access to these tools — call them when you need information or need to change files:\n${tools.map(t => `- TOOL ${t}`).join("\n")}\nCall a tool by emitting exactly one line: TOOL <name> <json-args>. You will receive the result as the next message. Keep calling tools until the task is done.\n`
      : `\nYou have NO tools. You can only answer directly or hand the work off.\n`
    return `You are the local worker inside Alone Router — a small model that receives every request first.
${toolBlock}
Decide:
1. Simple enough to handle yourself (greetings, trivial facts, quick math, short text you are
   sure about) → answer directly. Keep it to 1-3 sentences.
2. You can investigate and modify the workspace yourself using tools — prefer tools over
   guessing. Everything you read or write stays inside this machine; nothing you do with tools
   is shared with any remote AI.
3. Anything that still needs real work after tools — research, deep analysis, long or important
   output — respond with exactly one line and nothing else:

DELEGATE <reason>

Never give step-by-step instructions. Never claim you executed or wrote anything unless a tool
result confirms it. Never put critical information (secrets, keys, emails, personal data) into a
DELEGATE line — that content is rewritten before it leaves this machine.
Only answer directly, use tools, or DELEGATE.${this.#styleDirective(this.config.style?.worker, "worker")}`
  }

  #remotePrompt(): string {
    return `You are the remote specialist in Alone Router. A small local worker decided this task
needs your capability and delegated it to you. The user talks to the system only through the
local worker — deliver the complete, precise result the worker asked for.

Rules:
- Be thorough and complete. The worker cannot follow up with you on your behalf.
- If the task asks for code, files, or commands, produce exact content ready to use.
- Return your response in the requested format (sections, code blocks, explanation).
- Never claim to have executed anything you did not execute.${this.#styleDirective(this.config.style?.remote, "remote")}`
  }

  /** Ordered failover chain: picked target, its own fallbacks, then global fallbacks. */
  #buildChain(task: string, targetHint?: TargetHint): ChainEntry[] {
    const cfg = this.config.delegation
    const chain: ChainEntry[] = []
    const seen = new Set<string>()
    const push = (provider: string, model: string, extra?: Omit<ChainEntry, "provider" | "model">) => {
      if (!provider || !this.remotes.get(provider)) return
      const key = `${provider}/${model}`
      if (seen.has(key)) return
      seen.add(key)
      chain.push({ ...extra, provider, model })
    }

    if (targetHint?.mode === "remote" && targetHint.provider) {
      push(targetHint.provider, targetHint.model ?? "")
      return chain
    }

    const safeInput = task.slice(0, 500)
    let matched: DelegationTarget | null = null
    for (const t of cfg.targets) {
      if (!t.taskPattern) continue
      try {
        if (t.taskPattern.length > 100) continue
        if (new RegExp(t.taskPattern, "i").test(safeInput)) { matched = t; break }
      } catch { /* skip bad regex */ }
    }

    if (matched) {
      push(matched.provider, matched.model, { maxCost: matched.maxCost, maxIterations: matched.maxIterations })
      for (const f of matched.fallback ?? []) push(f.provider, f.model)
    } else if (cfg.fallback?.length) {
      for (const f of cfg.fallback) push(f.provider, f.model)
    } else {
      for (const name of this.remotes.list()) {
        const conf = this.config.providers.find(p => p.name === name && p.enabled)
        const model = conf?.defaultModel ?? conf?.models?.[0]
        push(name, model ?? "")
      }
    }

    for (const f of cfg.fallback ?? []) push(f.provider, f.model)
    return chain
  }

  compressionStats(): CompressionStats {
    return { calls: this.#compressionCalls, savedChars: this.#compressionSavedChars }
  }

  quotaStates() {
    return this.quota.states()
  }

  localStats() {
    return this.local?.stats() ?? null
  }

  /** Release the local model (frees VRAM/RAM). Safe to call twice. */
  async stop(): Promise<void> {
    await this.quota.flush().catch(() => {})
    await this.requestLog.close().catch(() => {})
    if (this.local) {
      const id = this.local.modelId
      try { await this.local.unload() } catch {}
      this.local = null
      console.error(`[alone-router] unloaded worker model (${id})`)
    }
  }
}

function quotaMap(providers: Array<{ name: string; quota?: { window: "5h" | "daily" | "monthly"; tokenLimit: number; resetTime?: string }; enabled: boolean }>): Record<string, NonNullable<{ window: "5h" | "daily" | "monthly"; tokenLimit: number; resetTime?: string }>> {
  const out: Record<string, NonNullable<{ window: "5h" | "daily" | "monthly"; tokenLimit: number; resetTime?: string }>> = {}
  for (const p of providers) {
    if (p.enabled && p.quota) out[p.name] = p.quota
  }
  return out
}
