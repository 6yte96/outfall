export interface CallRecord {
  timestamp: string
  tier: "worker" | "remote"
  provider?: string
  model?: string
  tokensIn: number
  tokensOut: number
  cost: number
  latencyMs: number
}

export interface CostSummary {
  worker: { calls: number; tokensIn: number; tokensOut: number; cost: number; avgLatencyMs: number }
  remote: { calls: number; tokensIn: number; tokensOut: number; cost: number; avgLatencyMs: number }
  total: { calls: number; tokensIn: number; tokensOut: number; cost: number }
  sessionDurationMs: number
}

export class CostTracker {
  #calls: CallRecord[] = []
  #start = Date.now()

  record(call: CallRecord): void {
    this.#calls.push(call)
  }

  summary(): CostSummary {
    const worker = this.#calls.filter(c => c.tier === "worker")
    const remote = this.#calls.filter(c => c.tier === "remote")

    const sum = (arr: CallRecord[], fn: (c: CallRecord) => number) =>
      arr.reduce((a, c) => a + fn(c), 0)

    const avg = (arr: CallRecord[], fn: (c: CallRecord) => number) =>
      arr.length ? Math.round(sum(arr, fn) / arr.length) : 0

    return {
      worker: {
        calls: worker.length,
        tokensIn: sum(worker, c => c.tokensIn),
        tokensOut: sum(worker, c => c.tokensOut),
        cost: sum(worker, c => c.cost),
        avgLatencyMs: avg(worker, c => c.latencyMs),
      },
      remote: {
        calls: remote.length,
        tokensIn: sum(remote, c => c.tokensIn),
        tokensOut: sum(remote, c => c.tokensOut),
        cost: sum(remote, c => c.cost),
        avgLatencyMs: avg(remote, c => c.latencyMs),
      },
      total: {
        calls: this.#calls.length,
        tokensIn: sum(this.#calls, c => c.tokensIn),
        tokensOut: sum(this.#calls, c => c.tokensOut),
        cost: sum(this.#calls, c => c.cost),
      },
      sessionDurationMs: Date.now() - this.#start,
    }
  }

  breakdown(): string {
    const s = this.summary()
    return [
      "═══════════════════════════════════════",
      "         COST BREAKDOWN",
      "═══════════════════════════════════════",
      "",
      `  WORKER (local)`,
      `    Calls:     ${s.worker.calls}`,
      `    Cost:      $${s.worker.cost.toFixed(6)}`,
      `    Avg:       ${s.worker.avgLatencyMs}ms`,
      "",
      `  REMOTE (frontier)`,
      `    Calls:     ${s.remote.calls}`,
      `    Cost:      $${s.remote.cost.toFixed(6)}`,
      `    Avg:       ${s.remote.avgLatencyMs}ms`,
      "",
      "  ─────────────────────────────────────",
      `  TOTAL`,
      `    Calls:     ${s.total.calls}`,
      `    Cost:      $${s.total.cost.toFixed(6)}`,
      `    Session:   ${(s.sessionDurationMs / 1000).toFixed(0)}s`,
      "",
    ].join("\n")
  }
}
