import { useEffect, useRef, useState } from "react"
import {
  api,
  ALL_TOOLS,
  DangerError,
  type SanitizedConfig,
  type SanitizedLocal,
  type StatusSnapshot,
  type DelegationTargetCfg,
} from "./api"
import {
  Field,
  Text,
  Num,
  Sel,
  Toggle,
  Key,
  Section,
  SaveBtn,
  TagInputString,
  PrimaryButton,
  SecondaryButton,
  csv,
  joinCsv,
} from "./forms"
import { IconTrash, IconAlertTriangle } from "./icons"

const CATS: { id: string; label: string }[] = [
  { id: "sec-worker", label: "Worker" },
  { id: "sec-providers", label: "Providers" },
  { id: "sec-delegation", label: "Delegation" },
  { id: "sec-privacy", label: "Privacy" },
  { id: "sec-tools", label: "Tools" },
  { id: "sec-advanced", label: "Advanced" },
]

type Msg = { kind: "ok" | "err"; text: string }

export function ConfigPanel(props: {
  status: StatusSnapshot | null
  jumpId?: string | null
  focusCategory?: string | null
  onSelectCategory?: (id: string) => void
}): JSX.Element {
  const [cfg, setCfg] = useState<SanitizedConfig | null>(null)
  const [err, setErr] = useState("")
  const [danger, setDanger] = useState<string[] | null>(null)
  const [savedTick, setSavedTick] = useState(0)
  const [activeCat, setActiveCat] = useState<string>(props.focusCategory ?? props.jumpId ?? CATS[0].id)
  const confirmNext = useRef<(() => void) | null>(null)
  const readOnly = props.status?.readOnly === true

  useEffect(() => {
    if (props.focusCategory) {
      setActiveCat(props.focusCategory)
    }
  }, [props.focusCategory])

  useEffect(() => {
    api.config().then(setCfg).catch((e) => setErr(`config load failed: ${(e as Error).message}`))
  }, [])

  useEffect(() => {
    const target = props.focusCategory ?? props.jumpId
    if (!target) return
    document.getElementById(target)?.scrollIntoView({ behavior: "smooth", block: "start" })
  }, [props.jumpId, props.focusCategory])

  const save = async (patch: unknown, confirm = false): Promise<void> => {
    if (readOnly) return
    try {
      const conf = await api.saveConfig(patch, confirm)
      setCfg(conf)
      setSavedTick((t) => t + 1)
    } catch (e) {
      if (e instanceof DangerError) {
        confirmNext.current = () => { void save(patch, true) }
        setDanger(e.changes)
      }
    }
  }

  if (err) return <div className="p-4 rounded-lg bg-white text-black font-mono text-sm border-2 border-black">{err}</div>
  if (!cfg) return <div className="p-8 text-center text-black font-bold italic">Loading configuration…</div>

  const showAll = !props.focusCategory
  const showWorker = showAll || activeCat === "sec-worker"
  const showProviders = showAll || activeCat === "sec-providers"
  const showDelegation = showAll || activeCat === "sec-delegation"
  const showPrivacy = showAll || activeCat === "sec-privacy"
  const showTools = showAll || activeCat === "sec-tools"
  const showAdvanced = showAll || activeCat === "sec-advanced"

  return (
    <div className="space-y-8 w-full min-w-0 bg-white text-black">
      {showWorker && (
        <WorkerSection
          key={`worker-${savedTick}`}
          local={cfg.local}
          readOnly={readOnly}
          workerModel={props.status?.worker?.modelId}
          onSave={(patch) => void save(patch)}
        />
      )}
      {showProviders && (
        <ProviderSection
          key={`prov-${savedTick}`}
          providers={cfg.providers}
          readOnly={readOnly}
          live={new Set((props.status?.providers ?? []).map((p) => p.name))}
          onSave={(patch) => void save(patch)}
        />
      )}
      {showDelegation && (
        <DelegationSection
          key={`dele-${savedTick}`}
          targets={cfg.delegation.targets}
          fallback={cfg.delegation.fallback ?? []}
          defaults={cfg.delegation.defaults}
          providers={cfg.providers.map((p) => p.name)}
          readOnly={readOnly}
          onSave={(patch) => void save(patch)}
        />
      )}
      {showPrivacy && (
        <PrivacySection
          key={`priv-${savedTick}`}
          privacy={cfg.privacy}
          readOnly={readOnly}
          onSave={(patch) => void save(patch)}
        />
      )}
      {showTools && (
        <ToolsSection
          key={`tool-${savedTick}`}
          tools={cfg.tools}
          readOnly={readOnly}
          onSave={(patch) => void save(patch)}
        />
      )}
      {showAdvanced && (
        <RawSection
          key={`raw-${savedTick}`}
          cfg={cfg}
          readOnly={readOnly}
          onSave={(patch) => void save(patch)}
        />
      )}

      {danger && (
        <div className="fixed inset-0 bg-black/70 backdrop-blur-xs z-50 flex items-center justify-center p-4" role="dialog" aria-modal="true">
          <div className="bg-white border-2 border-black rounded-xl shadow-2xl max-w-lg w-full p-6 space-y-4 animate-fade-in text-black">
            <div className="flex items-center gap-3 text-black">
              <IconAlertTriangle size={24} />
              <h3 className="text-lg font-bold text-black">Security Area Surface Expanded</h3>
            </div>
            <p className="text-sm text-zinc-700 font-medium">
              Applying this configuration permits wider system access or outbound transmission:
            </p>
            <ul className="list-disc list-inside text-xs font-mono bg-white border-2 border-black rounded-lg p-3 space-y-1 text-black font-bold">
              {danger.map((d, i) => (
                <li key={i}>{d}</li>
              ))}
            </ul>
            <div className="flex items-center justify-end gap-3 pt-2">
              <button
                type="button"
                className="px-4 py-2 text-sm font-bold rounded-lg border-2 border-black bg-white text-black hover:bg-zinc-100 transition-colors"
                onClick={() => {
                  setDanger(null)
                  confirmNext.current = null
                }}
              >
                CANCEL
              </button>
              <button
                type="button"
                className="px-4 py-2 text-sm font-bold rounded-lg bg-black text-white hover:bg-zinc-800 transition-colors shadow-xs"
                onClick={() => {
                  setDanger(null)
                  confirmNext.current?.()
                }}
              >
                CONFIRM & APPLY
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}

/* ------------------------------------------------------------------ */
/*  LOCAL WORKER                                                       */
/* ------------------------------------------------------------------ */

function WorkerSection(props: {
  local: SanitizedLocal
  readOnly: boolean
  workerModel?: string | null
  onSave: (patch: unknown) => void
}): JSX.Element {
  const [provider, setProvider] = useState(props.local.provider)
  const [modelPath, setModelPath] = useState(props.local.modelPath)
  const [baseUrl, setBaseUrl] = useState(props.local.baseUrl ?? "")
  const [nCtx, setNCtx] = useState(props.local.nCtx)
  const [nGpuLayers, setNGpuLayers] = useState(props.local.nGpuLayers)
  const [key, setKey] = useState("")
  const [cleared, setCleared] = useState(false)
  const [msg, setMsg] = useState<Msg | null>(null)
  const [busy, setBusy] = useState(false)

  const save = async (): Promise<void> => {
    if (props.readOnly || !modelPath.trim()) {
      if (!modelPath.trim()) setMsg({ kind: "err", text: "model path / tag is required" })
      return
    }
    setBusy(true)
    const patch = {
      local: {
        provider,
        modelPath: modelPath.trim(),
        ...(provider !== "node-llama-cpp" && baseUrl.trim() ? { baseUrl: baseUrl.trim() } : {}),
        nCtx,
        nGpuLayers,
        ...(provider === "openai"
          ? key.trim()
            ? { apiKey: key.trim() }
            : cleared
              ? { apiKey: null }
              : {}
          : {}),
      },
    }
    try {
      await api.saveConfig(patch)
      setMsg({ kind: "ok", text: `worker configured — reloading ${provider}` })
      setKey("")
      setCleared(false)
      props.onSave(patch)
    } catch (e) {
      setMsg({ kind: "err", text: (e as Error).message })
    } finally {
      setBusy(false)
    }
  }

  const runnerHint =
    provider === "ollama"
      ? "run `ollama pull <model>` on host first; baseUrl defaults to http://localhost:11434"
      : provider === "node-llama-cpp"
        ? "absolute path to GGUF file, e.g. /models/qwen2.5-3b-instruct-q4_k_m.gguf"
        : "any OpenAI-compatible endpoint — vLLM, llama.cpp server, LM Studio, unsloth export"

  return (
    <Section
      id="sec-worker"
      title="LOCAL WORKER"
      note="Runs local privacy scanning and zero-latency routing for straightforward tasks."
      readOnly={props.readOnly}
      live={
        props.workerModel
          ? `LOADED ${props.workerModel}`
          : props.local.provider === "ollama"
            ? "not loaded — is runner running?"
            : undefined
      }
      msg={msg}
      actions={<SaveBtn readonly={props.readOnly} busy={busy} onClick={() => void save()} label="CONFIGURE & RELOAD" />}
    >
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
        <Field label="Runner Engine">
          <Sel
            value={provider}
            onChange={(v) => setProvider(v as SanitizedLocal["provider"])}
            options={[
              ["ollama", "Ollama (recommended)"],
              ["node-llama-cpp", "node-llama-cpp (GGUF file)"],
              ["openai", "OpenAI-compatible server"],
            ]}
          />
        </Field>
        <Field label={provider === "ollama" ? "Model Tag" : "Model Path / ID"}>
          <Text value={modelPath} onChange={setModelPath} mono placeholder="qwen2.5:3b" />
        </Field>
        {provider !== "node-llama-cpp" && (
          <Field label="Base Endpoint URL">
            <Text
              value={baseUrl}
              onChange={setBaseUrl}
              mono
              placeholder={provider === "ollama" ? "http://localhost:11434" : "http://127.0.0.1:8000/v1"}
            />
          </Field>
        )}
        <Field label="Context Window (Tokens)">
          <Num value={nCtx} onChange={setNCtx} step={1024} min={256} />
        </Field>
        <Field label="GPU Layers (−1 = all)">
          <Num value={nGpuLayers} onChange={setNGpuLayers} />
        </Field>
        {provider === "openai" && (
          <Field label="Server API Key (Optional)">
            <Key value={key} onChange={setKey} set={props.local.apiKeySet} onClear={() => setCleared(true)} />
          </Field>
        )}
      </div>

      <p className="text-xs text-black font-mono bg-white p-3 rounded-lg border-2 border-black font-bold">
        💡 {runnerHint}
      </p>
    </Section>
  )
}

/* ------------------------------------------------------------------ */
/*  REMOTE PROVIDERS                                                   */
/* ------------------------------------------------------------------ */

interface Row {
  type: "anthropic" | "openai-compat"
  name: string
  baseUrl: string
  models: string
  defaultModel: string
  enabled: boolean
  priceIn: string
  priceOut: string
  quotaWindow: "" | "5h" | "daily" | "monthly"
  tokenLimit: string
  resetTime: string
  accounts: string
  apiKeySet: boolean
}

function ProviderSection(props: {
  providers: Array<{
    type: "anthropic" | "openai-compat"
    name: string
    enabled: boolean
    apiKeySet: boolean
    baseUrl?: string
    defaultModel?: string
    models: string[]
    pricing?: { inputPerMtok: number; outputPerMtok: number }
    quota?: { window: "5h" | "daily" | "monthly"; tokenLimit: number; resetTime?: string }
    accounts: { name?: string; apiKeySet: boolean }[]
  }>
  readOnly: boolean
  live: Set<string>
  onSave: (patch: unknown) => void
}): JSX.Element {
  const [rows, setRows] = useState<Row[]>(() =>
    props.providers.map((p) => ({
      type: p.type,
      name: p.name,
      baseUrl: p.baseUrl ?? "",
      models: joinCsv(p.models),
      defaultModel: p.defaultModel ?? "",
      enabled: p.enabled,
      priceIn: p.pricing ? String(p.pricing.inputPerMtok) : "",
      priceOut: p.pricing ? String(p.pricing.outputPerMtok) : "",
      quotaWindow: p.quota?.window ?? "",
      tokenLimit: p.quota ? String(p.quota.tokenLimit) : "",
      resetTime: p.quota?.resetTime ?? "",
      accounts: p.accounts.map((a) => (a.name ? `${a.name}:` : "")).filter(Boolean).join("\n"),
      apiKeySet: p.apiKeySet,
    })),
  )
  const [keys, setKeys] = useState<Record<string, string>>({})
  const [clearedKey, setClearedKey] = useState<Record<string, boolean>>({})
  const [msg, setMsg] = useState<Msg | null>(null)
  const [busy, setBusy] = useState(false)
  const [adding, setAdding] = useState(false)

  const setRow = (i: number, f: (r: Row) => Row): void =>
    setRows((rs) => rs.map((r, j) => (j === i ? f(r) : r)))

  interface ProviderPatch {
    type: "anthropic" | "openai-compat"
    name: string
    enabled: boolean
    models: string[]
    baseUrl?: string
    defaultModel?: string
    pricing?: { inputPerMtok: number; outputPerMtok: number }
    quota?: { window: "5h" | "daily" | "monthly"; tokenLimit: number; resetTime?: string }
    apiKey?: string | null
    accounts?: { name?: string; apiKey: string }[]
  }

  const build = (): ProviderPatch[] =>
    rows
      .filter((r) => r.name.trim() && r.models.trim())
      .map((r) => ({
        type: r.type,
        name: r.name.trim(),
        enabled: r.enabled,
        models: csv(r.models),
        ...(r.baseUrl.trim() ? { baseUrl: r.baseUrl.trim() } : {}),
        ...(r.defaultModel.trim() ? { defaultModel: r.defaultModel.trim() } : {}),
        ...(r.priceIn && r.priceOut
          ? { pricing: { inputPerMtok: Number(r.priceIn), outputPerMtok: Number(r.priceOut) } }
          : {}),
        ...(r.quotaWindow && r.tokenLimit
          ? {
              quota: {
                window: r.quotaWindow,
                tokenLimit: Number(r.tokenLimit),
                ...(r.resetTime.trim() ? { resetTime: r.resetTime.trim() } : {}),
              },
            }
          : {}),
        ...(keys[r.name]?.trim() ? { apiKey: keys[r.name].trim() } : clearedKey[r.name] ? { apiKey: null } : {}),
        ...(r.accounts.trim()
          ? {
              accounts: r.accounts
                .split("\n")
                .map((l) => l.trim())
                .filter(Boolean)
                .map((l) => {
                  const [name, ...rest] = l.split(/[:\s]+/)
                  return { ...(name ? { name } : {}), apiKey: rest.join("") }
                }),
            }
          : {}),
      }))

  const save = async (): Promise<void> => {
    if (props.readOnly) return
    const providers = build()
    if (providers.length === 0) {
      setMsg({ kind: "err", text: "need at least one provider with a name and models" })
      return
    }
    setBusy(true)
    setMsg(null)
    try {
      await api.saveConfig({ providers })
      setMsg({ kind: "ok", text: `saved & applied — ${new Date().toLocaleTimeString()}` })
      props.onSave({ providers })
    } catch (e) {
      setMsg({ kind: "err", text: (e as Error).message })
    } finally {
      setBusy(false)
    }
  }

  return (
    <Section
      id="sec-providers"
      title="REMOTE PROVIDERS"
      note="Manage external LLM endpoints, credentials round-robin, and quota tracking."
      readOnly={props.readOnly}
      msg={msg}
      actions={
        <>
          <SaveBtn readonly={props.readOnly} busy={busy} onClick={() => void save()} />
          {!props.readOnly && (
            <SecondaryButton disabled={adding} onClick={() => setAdding(true)}>
              ADD PROVIDER
            </SecondaryButton>
          )}
        </>
      }
    >
      <div className="space-y-6">
        {rows.map((r, i) => (
          <ProviderRow
            key={r.name}
            row={r}
            setRow={(nr) => setRow(i, () => nr)}
            readOnly={props.readOnly}
            live={props.live.has(r.name)}
            keyState={keys[r.name] ?? ""}
            onKey={(v) => {
              setKeys((k) => ({ ...k, [r.name]: v }))
              if (v) setClearedKey((k) => ({ ...k, [r.name]: false }))
            }}
            onClearKey={() => setClearedKey((k) => ({ ...k, [r.name]: true }))}
            onRemove={props.readOnly ? undefined : () => setRows((rs) => rs.filter((_, j) => j !== i))}
          />
        ))}

        {adding && (
          <NewProviderRow
            onCommit={(r) => {
              setRows((rs) => [...rs, r])
              setAdding(false)
            }}
            onCancel={() => setAdding(false)}
          />
        )}

        {rows.length === 0 && !adding && (
          <div className="p-8 text-center text-black font-bold italic border-2 border-dashed border-black rounded-xl">
            No remote providers configured — add DeepSeek, OpenAI, Anthropic, or custom endpoints.
          </div>
        )}
      </div>
    </Section>
  )
}

function ProviderRow(props: {
  row: Row
  setRow: (r: Row) => void
  readOnly: boolean
  live: boolean
  keyState: string
  onKey: (v: string) => void
  onClearKey: () => void
  onRemove?: () => void
}): JSX.Element {
  const r = props.row
  const set = (f: Partial<Row>): void => props.setRow({ ...r, ...f })
  const [confirming, setConfirming] = useState(false)

  return (
    <div className="p-6 rounded-xl bg-white border-2 border-black space-y-6 text-black">
      <div className="flex items-center justify-between border-b-2 border-black pb-3">
        <div className="flex items-center gap-3">
          <b className="font-mono text-base font-extrabold text-black">{r.name}</b>
          {props.live && (
            <span className="px-2 py-0.5 rounded text-xs font-mono font-bold bg-black text-white border border-black">
              ● REGISTERED
            </span>
          )}
        </div>
        {props.onRemove &&
          (confirming ? (
            <div className="flex items-center gap-2">
              <button
                type="button"
                className="px-2.5 py-1 text-xs font-bold rounded border-2 border-black bg-white text-black"
                onClick={() => setConfirming(false)}
              >
                KEEP
              </button>
              <button
                type="button"
                className="px-2.5 py-1 text-xs font-bold rounded border-2 border-black bg-black text-white"
                onClick={() => {
                  setConfirming(false)
                  props.onRemove?.()
                }}
              >
                REMOVE
              </button>
            </div>
          ) : (
            <button
              type="button"
              className="text-xs font-bold text-black hover:bg-black hover:text-white px-2 py-1 rounded transition-colors flex items-center gap-1 border border-black"
              onClick={() => setConfirming(true)}
            >
              <IconTrash size={14} /> Remove Provider
            </button>
          ))}
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
        <Field label="Provider Name">
          <Text value={r.name} onChange={(v) => set({ name: v })} mono placeholder="deepseek" />
        </Field>
        <Field label="API Protocol">
          <Sel
            value={r.type}
            onChange={(v) => set({ type: v as Row["type"] })}
            options={[
              ["openai-compat", "OpenAI Compatible"],
              ["anthropic", "Anthropic Native"],
            ]}
          />
        </Field>
        <Field label="Enabled Status">
          <Toggle on={r.enabled} onChange={(v) => set({ enabled: v })} />
        </Field>
        <Field label="Base Endpoint URL">
          <Text value={r.baseUrl} onChange={(v) => set({ baseUrl: v })} mono placeholder="https://api.deepseek.com/v1" />
        </Field>
        <Field label="Available Models">
          <TagInputString
            value={r.models}
            onChange={(v) => set({ models: v })}
            mono
            placeholder="deepseek-chat, deepseek-reasoner"
          />
        </Field>
        <Field label="Default Model Selection">
          <Text value={r.defaultModel} onChange={(v) => set({ defaultModel: v })} mono placeholder="deepseek-chat" />
        </Field>
        <Field label="Primary API Key">
          <Key
            value={props.keyState}
            onChange={props.onKey}
            set={r.apiKeySet || props.keyState !== ""}
            onClear={props.onClearKey}
          />
        </Field>
        <Field label="Price Input ($/Mtok)">
          <Text value={r.priceIn} onChange={(v) => set({ priceIn: v })} mono placeholder="0.14" />
        </Field>
        <Field label="Price Output ($/Mtok)">
          <Text value={r.priceOut} onChange={(v) => set({ priceOut: v })} mono placeholder="0.28" />
        </Field>
        <Field label="Quota Window">
          <Sel
            value={r.quotaWindow}
            onChange={(v) => set({ quotaWindow: v as Row["quotaWindow"] })}
            options={[
              ["", "No Quota Limit"],
              ["5h", "5h Rolling"],
              ["daily", "Daily Reset"],
              ["monthly", "Monthly Reset"],
            ]}
          />
        </Field>
        <Field label="Token Limit / Window">
          <Text value={r.tokenLimit} onChange={(v) => set({ tokenLimit: v })} mono placeholder="1000000" />
        </Field>
        <Field label="Reset Time (HH:MM)">
          <Text value={r.resetTime} onChange={(v) => set({ resetTime: v })} mono placeholder="04:00" />
        </Field>
      </div>

      <Field label="Extra Secondary Accounts (One per line: name key)">
        <TagInputString
          value={r.accounts}
          onChange={(v) => set({ accounts: v })}
          mono
          placeholder="backup sk-xxx"
        />
      </Field>
    </div>
  )
}

function NewProviderRow(props: { onCommit: (r: Row) => void; onCancel: () => void }): JSX.Element {
  const [r, setR] = useState<Row>({
    type: "openai-compat",
    name: "",
    baseUrl: "",
    models: "",
    defaultModel: "",
    enabled: true,
    priceIn: "",
    priceOut: "",
    quotaWindow: "",
    tokenLimit: "",
    resetTime: "",
    accounts: "",
    apiKeySet: false,
  })
  const set = (f: Partial<Row>): void => setR((cur) => ({ ...cur, ...f }))

  return (
    <div className="p-6 rounded-xl bg-white border-2 border-black space-y-6 text-black animate-fade-in">
      <div className="flex items-center justify-between border-b-2 border-black pb-3">
        <b className="font-mono text-sm font-extrabold text-black">New Provider Target</b>
        <div className="flex items-center gap-2">
          <button
            type="button"
            className="px-3 py-1.5 text-xs font-bold rounded border-2 border-black bg-white text-black"
            onClick={props.onCancel}
          >
            CANCEL
          </button>
          <PrimaryButton
            disabled={!r.name.trim() || !r.models.trim()}
            onClick={() => props.onCommit(r)}
            className="px-3 py-1.5 text-xs"
          >
            ADD PROVIDER
          </PrimaryButton>
        </div>
      </div>
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4">
        <Field label="Name">
          <Text value={r.name} onChange={(v) => set({ name: v })} mono placeholder="deepseek" />
        </Field>
        <Field label="Type">
          <Sel
            value={r.type}
            onChange={(v) => set({ type: v as Row["type"] })}
            options={[
              ["openai-compat", "openai-compat"],
              ["anthropic", "anthropic"],
            ]}
          />
        </Field>
        <Field label="Base URL">
          <Text value={r.baseUrl} onChange={(v) => set({ baseUrl: v })} mono placeholder="https://api.deepseek.com/v1" />
        </Field>
        <Field label="Models">
          <TagInputString value={r.models} onChange={(v) => set({ models: v })} mono placeholder="deepseek-chat" />
        </Field>
      </div>
    </div>
  )
}

/* ------------------------------------------------------------------ */
/*  DELEGATION                                                         */
/* ------------------------------------------------------------------ */

function DelegationSection(props: {
  targets: DelegationTargetCfg[]
  fallback: { provider: string; model: string }[]
  defaults: { maxCost: number; maxIterations: number; timeoutSec: number }
  providers: string[]
  readOnly: boolean
  onSave: (patch: unknown) => void
}): JSX.Element {
  const [targets, setTargets] = useState<DelegationTargetCfg[]>(props.targets)
  const [fallback, setFallback] = useState(props.fallback.map((f) => `${f.provider}, ${f.model}`).join("\n"))
  const [maxCost, setMaxCost] = useState(props.defaults.maxCost)
  const [maxIter, setMaxIter] = useState(props.defaults.maxIterations)
  const [timeoutSec, setTimeoutSec] = useState(props.defaults.timeoutSec)
  const [msg, setMsg] = useState<Msg | null>(null)
  const [busy, setBusy] = useState(false)

  const providerOptions = (): [string, string][] => {
    const seen = new Set<string>()
    const opts: [string, string][] = []
    for (const p of ["worker", ...props.providers]) {
      if (!seen.has(p)) {
        seen.add(p)
        opts.push([p, p])
      }
    }
    return opts
  }

  const update = (i: number, f: Partial<DelegationTargetCfg>): void =>
    setTargets((ts) => ts.map((t, j) => (j === i ? { ...t, ...f } : t)))

  const save = async (): Promise<void> => {
    if (props.readOnly) return
    const fb = fallback
      .split("\n")
      .map((l) => l.split(",").map((s) => s.trim()))
      .filter((p) => p.length >= 2 && p[0] && p[1])
      .map(([provider, model]) => ({ provider, model }))
    const patch = {
      delegation: {
        targets: targets.map((t) => ({
          ...(t.taskPattern ? { taskPattern: t.taskPattern } : {}),
          provider: t.provider,
          model: t.model,
          ...(t.maxCost ? { maxCost: t.maxCost } : {}),
          ...(t.maxIterations ? { maxIterations: t.maxIterations } : {}),
        })),
        ...(fb.length ? { fallback: fb } : {}),
        defaults: { maxCost, maxIterations: maxIter, timeoutSec },
      },
    }
    setBusy(true)
    setMsg(null)
    try {
      await api.saveConfig(patch)
      setMsg({ kind: "ok", text: `saved & applied — ${new Date().toLocaleTimeString()}` })
      props.onSave(patch)
    } catch (e) {
      setMsg({ kind: "err", text: (e as Error).message })
    } finally {
      setBusy(false)
    }
  }

  return (
    <Section
      id="sec-delegation"
      title="TASK DELEGATION"
      note="Configure prompt routing rules, spend limits, and fallback targets when local models cannot satisfy task requirements."
      readOnly={props.readOnly}
      msg={msg}
      actions={
        <>
          <SaveBtn readonly={props.readOnly} busy={busy} onClick={() => void save()} />
          {!props.readOnly && (
            <SecondaryButton onClick={() => setTargets((t) => [...t, { provider: "worker", model: "" }])}>
              TARGET
            </SecondaryButton>
          )}
        </>
      }
    >
      {/* Target Routing Rules */}
      <div className="space-y-4">
        {targets.map((t, i) => (
          <div
            key={i}
            className="p-5 rounded-xl bg-white border-2 border-black space-y-4 text-black transition-all"
          >
            <div className="flex items-center justify-between">
              <span className="text-xs font-mono font-bold uppercase tracking-wider text-black">
                Rule Target #{i + 1}
              </span>
              {!props.readOnly && (
                <button
                  type="button"
                  onClick={() => setTargets((ts) => ts.filter((_, j) => j !== i))}
                  className="text-xs font-bold text-black hover:bg-black hover:text-white px-2 py-1 rounded transition-colors flex items-center gap-1 border border-black"
                >
                  <IconTrash size={14} /> Remove Target
                </button>
              )}
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-5 gap-4">
              <Field label="Task Pattern (Regex)">
                <Text
                  value={t.taskPattern ?? ""}
                  onChange={(v) => update(i, { taskPattern: v })}
                  mono
                  placeholder="coding|refactor"
                />
              </Field>

              <Field label="Provider">
                <Sel value={t.provider} onChange={(v) => update(i, { provider: v })} options={providerOptions()} />
              </Field>

              <Field label="Model">
                <Text value={t.model} onChange={(v) => update(i, { model: v })} mono placeholder="deepseek-chat" />
              </Field>

              <Field label="Max Cost ($)">
                <Num value={t.maxCost ?? 0} onChange={(v) => update(i, { maxCost: v })} step={0.01} />
              </Field>

              <Field label="Max Iterations">
                <Num value={t.maxIterations ?? 0} onChange={(v) => update(i, { maxIterations: v })} step={1} />
              </Field>
            </div>
          </div>
        ))}

        {targets.length === 0 && (
          <div className="p-6 rounded-xl border-2 border-dashed border-black text-center space-y-2 bg-white text-black">
            <p className="text-sm text-black font-bold">
              No custom targets configured. Every task routes to the local worker first, with fallback handling.
            </p>
            {!props.readOnly && (
              <SecondaryButton onClick={() => setTargets((t) => [...t, { provider: "worker", model: "" }])}>
                Add Target Rule
              </SecondaryButton>
            )}
          </div>
        )}
      </div>

      {/* Global Defaults: 3-column Grid for Max Cost, Max Iterations, Timeout */}
      <div className="space-y-4 pt-4 border-t-2 border-black">
        <h3 className="text-xs font-bold uppercase tracking-wider text-black">
          Global Default Execution Limits
        </h3>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-6 p-5 rounded-xl bg-white border-2 border-black text-black">
          <Field label="Default Max Cost ($)">
            <Num value={maxCost} onChange={setMaxCost} step={0.01} />
          </Field>
          <Field label="Default Max Iterations">
            <Num value={maxIter} onChange={setMaxIter} />
          </Field>
          <Field label="Timeout (Seconds)">
            <Num value={timeoutSec} onChange={setTimeoutSec} />
          </Field>
        </div>
      </div>

      {/* Fallback Targets using Chip/Tag input */}
      <div className="space-y-2 pt-2">
        <Field label="Global Fallback Providers & Models" hint="Press Enter after each provider/model target string (e.g. deepseek, deepseek-chat)">
          <TagInputString
            value={fallback}
            onChange={setFallback}
            mono
            placeholder="deepseek, deepseek-chat"
          />
        </Field>
      </div>
    </Section>
  )
}

/* ------------------------------------------------------------------ */
/*  PRIVACY                                                            */
/* ------------------------------------------------------------------ */

function PrivacySection(props: {
  privacy: {
    enabled: boolean
    mode: string
    patterns?: { label: string; regex: string; severity: string }[]
    blockOnCritical?: boolean
  }
  readOnly: boolean
  onSave: (patch: unknown) => void
}): JSX.Element {
  const [enabled, setEnabled] = useState(props.privacy.enabled)
  const [mode, setMode] = useState(props.privacy.mode)
  const [block, setBlock] = useState(props.privacy.blockOnCritical ?? false)
  const [patterns, setPatterns] = useState(props.privacy.patterns ?? [])
  const [msg, setMsg] = useState<Msg | null>(null)
  const [busy, setBusy] = useState(false)

  const setPattern = (i: number, f: Partial<{ label: string; regex: string; severity: string }>): void =>
    setPatterns((ps) => ps.map((p, j) => (j === i ? { ...p, ...f } : p)))

  const save = async (): Promise<void> => {
    if (props.readOnly) return
    setBusy(true)
    setMsg(null)
    try {
      await api.saveConfig({
        privacy: {
          enabled,
          mode,
          blockOnCritical: block,
          patterns: patterns.filter((p) => p.label.trim() && p.regex.trim()),
        },
      })
      setMsg({ kind: "ok", text: "saved & applied" })
      props.onSave(null as unknown as unknown)
    } catch (e) {
      setMsg({ kind: "err", text: (e as Error).message })
    } finally {
      setBusy(false)
    }
  }

  return (
    <Section
      id="sec-privacy"
      title="PRIVACY GATE"
      note="Scans all prompts and outputs before outbound/inbound network transmission."
      readOnly={props.readOnly}
      msg={msg}
      actions={<SaveBtn readonly={props.readOnly} busy={busy} onClick={() => void save()} />}
    >
      <div className="grid grid-cols-1 md:grid-cols-3 gap-6 p-5 rounded-xl bg-white border-2 border-black text-black">
        <Field label="Privacy Gate Status">
          <Toggle on={enabled} onChange={setEnabled} />
        </Field>
        <Field label="Enforcement Mode">
          <Sel
            value={mode}
            onChange={setMode}
            options={[
              ["rewrite", "Rewrite (Neutralize in local worker)"],
              ["redact", "Redact (Remove matched strings)"],
            ]}
          />
        </Field>
        <Field label="Block On Critical Severity">
          <Toggle on={block} onChange={setBlock} />
        </Field>
      </div>

      <div className="space-y-4">
        <h3 className="text-xs font-bold uppercase tracking-wider text-black">
          Redaction Patterns
        </h3>
        <div className="space-y-3">
          {patterns.map((p, i) => (
            <div key={i} className="grid grid-cols-1 md:grid-cols-4 gap-3 p-3 rounded-lg bg-white border-2 border-black items-center text-black">
              <Text value={p.label} onChange={(v) => setPattern(i, { label: v })} mono placeholder="Label" />
              <Text value={p.regex} onChange={(v) => setPattern(i, { regex: v })} mono placeholder="(api[_-]?key|token)" />
              <Sel
                value={p.severity}
                onChange={(v) => setPattern(i, { severity: v })}
                options={[
                  ["critical", "Critical"],
                  ["high", "High"],
                  ["low", "Low"],
                ]}
              />
              {!props.readOnly && (
                <button
                  type="button"
                  onClick={() => setPatterns((ps) => ps.filter((_, j) => j !== i))}
                  className="text-xs font-bold text-black hover:bg-black hover:text-white px-2 py-1 rounded border border-black transition-colors flex items-center justify-center gap-1"
                >
                  <IconTrash size={14} /> Remove Pattern
                </button>
              )}
            </div>
          ))}
        </div>
        {!props.readOnly && (
          <SecondaryButton onClick={() => setPatterns((ps) => [...ps, { label: "", regex: "", severity: "high" }])}>
            Add Redaction Pattern
          </SecondaryButton>
        )}
      </div>
    </Section>
  )
}

/* ------------------------------------------------------------------ */
/*  TOOLS                                                              */
/* ------------------------------------------------------------------ */

function ToolsSection(props: {
  tools: {
    enabled: boolean
    allowList: string[]
    cwd: string
    shell?: { allowCommands: string[]; allowAll?: boolean }
    web?: { searchBaseUrl?: string; allowedHosts?: string[] }
    maxOutputChars?: number
    compression?: { enabled: boolean; maxInputChars?: number }
  }
  readOnly: boolean
  onSave: (patch: unknown) => void
}): JSX.Element {
  const [enabled, setEnabled] = useState(props.tools.enabled)
  const [allow, setAllow] = useState<Set<string>>(new Set(props.tools.allowList))
  const [cwd, setCwd] = useState(props.tools.cwd)
  const [maxOut, setMaxOut] = useState(props.tools.maxOutputChars ?? 0)
  const [shCmds, setShCmds] = useState(joinCsv(props.tools.shell?.allowCommands))
  const [shAll, setShAll] = useState(props.tools.shell?.allowAll ?? false)
  const [hosts, setHosts] = useState(joinCsv(props.tools.web?.allowedHosts))
  const [comp, setComp] = useState(props.tools.compression?.enabled ?? false)
  const [compChars, setCompChars] = useState(props.tools.compression?.maxInputChars ?? 4000)
  const [msg, setMsg] = useState<Msg | null>(null)
  const [busy, setBusy] = useState(false)

  const save = async (): Promise<void> => {
    if (props.readOnly) return
    setBusy(true)
    setMsg(null)
    try {
      await api.saveConfig({
        tools: {
          enabled,
          allowList: [...allow].sort(),
          cwd: cwd.trim() || "/",
          ...(maxOut > 0 ? { maxOutputChars: maxOut } : {}),
          shell: { allowCommands: csv(shCmds), allowAll: shAll },
          web: { allowedHosts: csv(hosts) },
          compression: { enabled: comp, maxInputChars: compChars },
        },
      })
      setMsg({ kind: "ok", text: "saved & applied" })
      props.onSave(null as unknown as unknown)
    } catch (e) {
      setMsg({ kind: "err", text: (e as Error).message })
    } finally {
      setBusy(false)
    }
  }

  return (
    <Section
      id="sec-tools"
      title="TOOL ALLOWLIST"
      note="Permitted local execution capabilities available to local worker models."
      readOnly={props.readOnly}
      msg={msg}
      actions={<SaveBtn readonly={props.readOnly} busy={busy} onClick={() => void save()} />}
    >
      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        <Field label="Tools Enabled">
          <Toggle on={enabled} onChange={setEnabled} />
        </Field>
        <Field label="Working Directory (CWD)">
          <Text value={cwd} onChange={setCwd} mono placeholder="/" />
        </Field>
        <Field label="Max Output Chars (0 = unlimited)">
          <Num value={maxOut} onChange={setMaxOut} />
        </Field>
      </div>

      <div className="space-y-3">
        <h3 className="text-xs font-bold uppercase tracking-wider text-black">
          Built-in Tool Allowlist
        </h3>
        <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-4 gap-3">
          {ALL_TOOLS.map((t) => (
            <label
              key={t}
              className={`p-3 rounded-lg border-2 border-black flex items-center gap-3 cursor-pointer transition-all ${
                allow.has(t)
                  ? "bg-black text-white font-bold"
                  : "bg-white text-black font-medium"
              }`}
            >
              <input
                type="checkbox"
                checked={allow.has(t)}
                onChange={(e) =>
                  setAllow((s) => {
                    const n = new Set(s)
                    if (e.target.checked) n.add(t)
                    else n.delete(t)
                    return n
                  })
                }
                className="w-4 h-4 accent-black rounded"
              />
              <span className="font-mono text-xs truncate">{t}</span>
            </label>
          ))}
        </div>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-2 gap-6 pt-4 border-t-2 border-black">
        <Field label="Allowed Shell Commands">
          <TagInputString
            value={shCmds}
            onChange={setShCmds}
            mono
            placeholder="git, npm run, cargo"
          />
        </Field>
        <Field label="Allow All Unrestricted Shell Commands">
          <Toggle on={shAll} onChange={setShAll} />
        </Field>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
        <Field label="Allowed Web Search Hosts">
          <TagInputString
            value={hosts}
            onChange={setHosts}
            mono
            placeholder="api.github.com"
          />
        </Field>
        <Field label="Token Output Saver (Compress)">
          <Toggle on={comp} onChange={setComp} />
        </Field>
        <Field label="Compress Outputs Longer Than">
          <Num value={compChars} onChange={setCompChars} step={1000} />
        </Field>
      </div>
    </Section>
  )
}

/* ------------------------------------------------------------------ */
/*  RAW JSON                                                           */
/* ------------------------------------------------------------------ */

function RawSection(props: {
  cfg: SanitizedConfig
  readOnly: boolean
  onSave: (patch: unknown) => void
}): JSX.Element {
  const [text, setText] = useState(JSON.stringify(props.cfg, null, 2))
  const [msg, setMsg] = useState<Msg | null>(null)

  const save = async (): Promise<void> => {
    if (props.readOnly) return
    try {
      const parsed = JSON.parse(text) as Record<string, unknown>
      await api.saveConfig(parsed)
      setMsg({ kind: "ok", text: "saved & applied" })
      props.onSave(parsed)
    } catch (e) {
      setMsg({ kind: "err", text: (e as Error).message })
    }
  }

  return (
    <Section
      id="sec-advanced"
      title="RAW CONFIGURATION JSON"
      note="Direct JSON editor for low-level configuration modifications."
      readOnly={props.readOnly}
      msg={msg}
      actions={<SaveBtn readonly={props.readOnly} busy={false} onClick={() => void save()} />}
    >
      <textarea
        className="w-full h-96 p-4 bg-black text-white font-mono text-xs rounded-xl border-2 border-black focus:outline-none focus:ring-2 focus:ring-black leading-relaxed font-bold"
        spellCheck={false}
        readOnly={props.readOnly}
        value={text}
        onChange={(e) => setText(e.target.value)}
      />
    </Section>
  )
}