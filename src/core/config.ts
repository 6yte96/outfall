import { readFile, writeFile, mkdir } from "node:fs/promises"
import { existsSync } from "node:fs"
import { homedir } from "node:os"
import { join, dirname } from "node:path"
import type { ProviderConfig, DelegationTarget, DelegationConfig, LocalModelConfig, RouterConfig, PrivacyConfig, ToolsConfig, ResponseStyleConfig, RequestLogConfig } from "../shared/types.js"

const DEFAULTS: RouterConfig = {
  local: {
    provider: "ollama",
    modelPath: "qwen2.5:3b",
    nCtx: 8192,
    nGpuLayers: -1,
    baseUrl: "http://localhost:11434",
  },
  providers: [],
  delegation: {
    targets: [],
    defaults: { maxCost: 0.1, maxIterations: 3, timeoutSec: 120 },
  },
  privacy: {
    enabled: true,
    mode: "rewrite",
    blockOnCritical: true,
  },
  tools: {
    enabled: true,
    allowList: [],
    cwd: process.cwd(),
    shell: { allowCommands: [], allowAll: false },
    compression: { enabled: true, maxInputChars: 4000 },
  },
  legacyDelegation: false,
  style: { worker: "none", remote: "none" },
  requestLog: { enabled: false },
}

/** Fresh per-load copy so no config instance can ever mutate shared defaults. */
function defaultConfig(): RouterConfig {
  return structuredClone(DEFAULTS)
}

export class ConfigManager implements RouterConfig {
  local: LocalModelConfig
  providers: ProviderConfig[]
  delegation: DelegationConfig
  privacy: PrivacyConfig
  tools: ToolsConfig
  legacyDelegation: boolean
  style: ResponseStyleConfig
  requestLog: RequestLogConfig
  #path: string

  private constructor(cfg: RouterConfig, path: string) {
    this.local = cfg.local
    this.providers = cfg.providers
    this.delegation = cfg.delegation
    this.privacy = cfg.privacy ?? { enabled: true, mode: "rewrite", blockOnCritical: true }
    this.tools = cfg.tools ?? { enabled: true, allowList: [], cwd: process.cwd() }
    this.legacyDelegation = cfg.legacyDelegation ?? false
    this.style = cfg.style ?? { worker: "none", remote: "none" }
    this.requestLog = cfg.requestLog ?? { enabled: false }
    this.#path = path
  }

  static async load(customPath?: string): Promise<ConfigManager> {
    const paths = customPath
      ? [customPath]
      : [
          "alone-router.config.json",
          join(homedir(), ".alone-router", "config.json"),
          ".alone-routerrc",
        ]

    for (const p of paths) {
      const abs = p.startsWith("~") ? join(homedir(), p.slice(1)) : p
      if (existsSync(abs)) {
        try {
          const raw = await readFile(abs, "utf-8")
          const parsed = JSON.parse(raw) as Partial<RouterConfig>
          return new ConfigManager(mergeConfig(defaultConfig(), parsed), abs)
        } catch (err) {
          console.warn(`Config load failed for ${p}:`, err)
        }
      }
    }

    return new ConfigManager(defaultConfig(), paths[0])
  }

  addProvider(p: ProviderConfig): void {
    this.providers = this.providers.filter(x => x.name !== p.name)
    this.providers.push(p)
  }

  removeProvider(name: string): void {
    this.providers = this.providers.filter(p => p.name !== name)
  }

  addDelegationTarget(t: DelegationTarget): void {
    this.delegation.targets.push(t)
  }

  /** Apply a partial patch in place (runtime config editor). */
  update(patch: Partial<RouterConfig>): void {
    if (patch.local) {
      const merged = { ...this.local, ...patch.local } as LocalModelConfig & { apiKey?: string | null }
      if (patch.local.apiKey === null) merged.apiKey = ""
      else if (patch.local.apiKey !== undefined) merged.apiKey = patch.local.apiKey
      this.local = merged as LocalModelConfig
    }
    if (patch.providers) {
      // apiKey undefined → keep the existing key for that provider name;
      // apiKey null → deliberately clear it.
      this.providers = patch.providers.map(p => {
        const prev = this.providers.find(x => x.name === p.name)
        const key = p.apiKey === null ? "" : (p.apiKey ?? prev?.apiKey ?? "")
        return { ...p, apiKey: key } as ProviderConfig
      })
    }
    if (patch.delegation) {
      this.delegation = {
        ...this.delegation,
        ...patch.delegation,
        defaults: { ...this.delegation.defaults, ...patch.delegation.defaults },
      }
    }
    if (patch.privacy) {
      this.privacy = {
        ...this.privacy,
        ...patch.privacy,
        patterns: patch.privacy.patterns ?? this.privacy.patterns,
      }
    }
    if (patch.tools) {
      this.tools = {
        ...this.tools,
        ...patch.tools,
        shell: { allowCommands: [], ...this.tools.shell, ...patch.tools.shell },
        web: { ...this.tools.web, ...patch.tools.web },
        compression: { ...this.tools.compression, ...(patch.tools.compression ?? {}) } as ToolsConfig["compression"],
      }
    }
    if (patch.legacyDelegation !== undefined) this.legacyDelegation = patch.legacyDelegation
    if (patch.style) this.style = { ...this.style, ...patch.style }
    if (patch.requestLog) this.requestLog = { ...this.requestLog, ...patch.requestLog }
  }

  get hasRemoteProviders(): boolean {
    return this.providers.some(p => p.enabled)
  }

  get sourcePath(): string {
    return this.#path
  }

  async save(): Promise<void> {
    const dir = dirname(this.#path)
    if (!existsSync(dir)) await mkdir(dir, { recursive: true })

    const out: RouterConfig = {
      local: this.local,
      providers: this.providers.map(p => ({ ...p })),
      delegation: this.delegation,
      privacy: this.privacy,
      tools: this.tools,
      legacyDelegation: this.legacyDelegation,
      style: this.style,
      requestLog: this.requestLog,
    }
    await writeFile(this.#path, JSON.stringify(out, null, 2), "utf-8")
  }
}

function mergeConfig(base: RouterConfig, override: Partial<RouterConfig>): RouterConfig {
  return {
    local: { ...base.local, ...override.local },
    providers: override.providers ?? base.providers,
    delegation: {
      ...base.delegation,
      ...override.delegation,
      defaults: { ...base.delegation.defaults, ...override.delegation?.defaults },
    },
    privacy: {
      ...base.privacy,
      ...override.privacy,
      patterns: override.privacy?.patterns ?? base.privacy?.patterns,
    } as PrivacyConfig,
    tools: {
      ...base.tools,
      ...override.tools,
      shell: { ...base.tools?.shell, ...override.tools?.shell },
      web: { ...base.tools?.web, ...override.tools?.web },
      compression: { ...base.tools?.compression, ...override.tools?.compression },
    } as ToolsConfig,
    legacyDelegation: override.legacyDelegation ?? base.legacyDelegation,
    style: { ...base.style, ...override.style } as ResponseStyleConfig,
    requestLog: { ...base.requestLog, ...override.requestLog } as RequestLogConfig,
  }
}
