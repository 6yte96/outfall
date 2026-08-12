import type { ProviderConfig, ProviderAccount } from "../shared/types.js"
import type { IRemoteProvider, ProviderCallResult, ProviderCallOptions } from "./remote/types.js"
import { AnthropicProvider } from "./remote/anthropic.js"
import { OpenAICompatProvider } from "./remote/openai-compat.js"

interface Pool {
  instances: IRemoteProvider[]
  cursor: number
  labels: string[]
}

function buildProvider(cfg: ProviderConfig, apiKey: string): IRemoteProvider {
  switch (cfg.type) {
    case "anthropic":
      return new AnthropicProvider({ ...cfg, apiKey })
    case "openai-compat":
      return new OpenAICompatProvider({ ...cfg, apiKey })
    default:
      throw new Error(`Unknown remote provider type: ${cfg.type}`)
  }
}

function accountKeys(cfg: ProviderConfig): ProviderAccount[] {
  const list: ProviderAccount[] = []
  if (cfg.apiKey) list.push({ apiKey: cfg.apiKey })
  for (const a of cfg.accounts ?? []) list.push({ apiKey: a.apiKey, name: a.name })
  if (list.length === 0) list.push({ apiKey: "" })
  return list
}

/**
 * Provider registry with multi-account support: each configured account gets
 * its own provider instance; calls round-robin across them and fail over to
 * the next account on error.
 */
export class RemoteProviderRegistry {
  #pools = new Map<string, Pool>()

  register(config: ProviderConfig | IRemoteProvider): void {
    if ("call" in config && typeof config.call === "function") {
      const p = config as IRemoteProvider
      this.#pools.set(p.name, { instances: [p], cursor: 0, labels: [p.name] })
      return
    }

    const cfg = config as ProviderConfig
    const accounts = accountKeys(cfg)
    const instances = accounts.map(a => buildProvider(cfg, a.apiKey))
    const labels = accounts.map((a, i) => a.name ?? (accounts.length > 1 ? `${cfg.name}#${i + 1}` : cfg.name))
    this.#pools.set(cfg.name, { instances, cursor: 0, labels })
  }

  remove(name: string): void { this.#pools.delete(name) }

  /** Facade with the IRemoteProvider shape; calls round-robin across accounts. */
  get(name: string): IRemoteProvider | undefined {
    const pool = this.#pools.get(name)
    if (!pool) return undefined
    return {
      type: pool.instances[0]?.type ?? "openai-compat",
      name,
      call: (model, messages, options) => this.call(name, model, messages, options),
    }
  }

  list(): string[] { return [...this.#pools.keys()] }

  accounts(name: string): string[] {
    return this.#pools.get(name)?.labels ?? []
  }

  async call(
    providerName: string,
    model: string,
    messages: { role: string; content: string }[],
    options?: ProviderCallOptions
  ): Promise<ProviderCallResult> {
    const pool = this.#pools.get(providerName)
    if (!pool) throw new Error(`Remote provider not found: ${providerName}`)
    const n = pool.instances.length

    for (let attempt = 0; attempt < n; attempt++) {
      const idx = pool.cursor % n
      pool.cursor = (pool.cursor + 1) % n
      try {
        return await pool.instances[idx].call(model, messages, options)
      } catch (err) {
        const last = attempt === n - 1
        if (last) throw err
        console.error(`[alone-router] ${providerName} account ${idx + 1} failed, failing over: ${err}`)
      }
    }
    throw new Error(`Remote provider not found: ${providerName}`) // unreachable
  }
}