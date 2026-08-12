import type { StatusSnapshot } from "./api"
import { fmtCost } from "./api"
import { IconCpu, IconGlobe, IconShield, IconCoin, IconGauge, IconBolt, IconSignal } from "./icons"

export function OverviewPanel(props: {
  status: StatusSnapshot | null
  onJump: (sectionId: string) => void
  onGuide: () => void
}): JSX.Element {
  const s = props.status
  if (!s) return <div className="p-8 text-center text-black font-bold italic">Loading status…</div>

  const firstRun = !s.worker && s.providers.length === 0

  return (
    <div className="space-y-8 w-full min-w-0 animate-fade-in bg-white text-black">
      {/* Overview Title Header */}
      <div>
        <h1 className="text-2xl md:text-3xl font-extrabold tracking-tight text-black">
          System Status
        </h1>
        <p className="text-sm text-zinc-700 mt-1 font-semibold">
          {s.worker
            ? `${s.worker.modelId} is running the local privacy pass`
            : firstRun
              ? "Router core initialized — connect worker or provider below"
              : "No local worker — delegating directly to remote providers"}
        </p>
      </div>

      {firstRun ? (
        <>
          <Welcome onJump={props.onJump} onGuide={props.onGuide} />
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
            <RemotesCell s={s} />
            <PrivacyCell s={s} />
            <QuotasCell s={s} />
            <SaverCell s={s} />
            <DelegationCell s={s} />
          </div>
        </>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
          <WorkerCell s={s} />
          <RemotesCell s={s} />
          <PrivacyCell s={s} />
          <CostCell s={s} />
          <QuotasCell s={s} />
          <SaverCell s={s} />
          <ToolsCell s={s} />
          <DelegationCell s={s} />
        </div>
      )}
    </div>
  )
}

function Welcome(props: { onJump: (id: string) => void; onGuide: () => void }): JSX.Element {
  return (
    <div className="bg-white rounded-xl shadow-xs border-2 border-black p-6 md:p-8 space-y-6 text-black">
      <div>
        <h2 className="text-lg font-extrabold text-black">Quick Setup Guide</h2>
        <p className="text-sm text-zinc-700 mt-1 font-medium">
          The router processes incoming prompts through a <b className="text-black font-extrabold">local worker</b> where the privacy gate rewrites outbound traffic. Complete these 3 quick steps to get started:
        </p>
      </div>

      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        <button
          onClick={() => props.onJump("sec-worker")}
          className="p-5 rounded-xl bg-white border-2 border-black text-left space-y-2 hover:bg-black hover:text-white transition-all group"
        >
          <span className="text-xs font-mono font-extrabold text-black group-hover:text-white">STEP 01</span>
          <b className="block text-sm font-bold text-black group-hover:text-white transition-colors">
            Connect Local Model
          </b>
          <span className="block text-xs text-zinc-700 group-hover:text-zinc-200 leading-relaxed font-medium">
            Run <code className="bg-black text-white px-1 py-0.5 rounded text-[11px]">ollama pull qwen2.5:3b</code> on host, then set in Config → Worker.
          </span>
        </button>

        <button
          onClick={() => props.onJump("sec-providers")}
          className="p-5 rounded-xl bg-white border-2 border-black text-left space-y-2 hover:bg-black hover:text-white transition-all group"
        >
          <span className="text-xs font-mono font-extrabold text-black group-hover:text-white">STEP 02</span>
          <b className="block text-sm font-bold text-black group-hover:text-white transition-colors">
            Add Remote Provider
          </b>
          <span className="block text-xs text-zinc-700 group-hover:text-zinc-200 leading-relaxed font-medium">
            DeepSeek, OpenAI, Anthropic, or custom endpoints. API keys safely stored on the router.
          </span>
        </button>

        <button
          onClick={() => props.onJump("sec-delegation")}
          className="p-5 rounded-xl bg-white border-2 border-black text-left space-y-2 hover:bg-black hover:text-white transition-all group"
        >
          <span className="text-xs font-mono font-extrabold text-black group-hover:text-white">STEP 03</span>
          <b className="block text-sm font-bold text-black group-hover:text-white transition-colors">
            Set Delegation Rules
          </b>
          <span className="block text-xs text-zinc-700 group-hover:text-zinc-200 leading-relaxed font-medium">
            Route heavy tasks to specialists with spend caps while keeping local privacy enforcement.
          </span>
        </button>
      </div>

      <div className="pt-2 text-xs text-black flex items-center gap-2 font-bold">
        <IconBolt size={15} />
        <span>New to local runners?</span>
        <button
          onClick={props.onGuide}
          className="font-extrabold text-black underline cursor-pointer"
        >
          Open complete setup guide →
        </button>
      </div>
    </div>
  )
}

function CardCell(props: { title: string; icon: React.ReactNode; children: React.ReactNode }): JSX.Element {
  return (
    <div className="bg-white rounded-xl shadow-xs border-2 border-black p-6 space-y-3 flex flex-col justify-between text-black">
      <div className="flex items-center gap-2.5 text-xs font-bold uppercase tracking-wider text-black">
        <span className="text-black">{props.icon}</span>
        <span>{props.title}</span>
      </div>
      <div className="flex-1 space-y-2">{props.children}</div>
    </div>
  )
}

function WorkerCell(props: { s: StatusSnapshot }): JSX.Element {
  const w = props.s.worker
  return (
    <CardCell title="Local Worker" icon={<IconCpu size={18} />}>
      <div className="text-xl font-mono font-extrabold text-black truncate">
        {w ? w.modelId : <span className="text-zinc-500 font-normal">no local worker</span>}
      </div>
      {w ? (
        <div className="text-xs font-mono text-black font-bold">
          {w.status} · ctx {w.contextUsed ?? 0}/{w.contextMax ?? "?"} · {w.avgLatencyMs ?? 0}ms ·{" "}
          {(w.memoryUsageMb ?? 0).toFixed(0)}MB RAM
        </div>
      ) : (
        <div className="text-xs text-zinc-600 font-medium">
          {props.s.providers.length ? "running remote-only" : "delegation disabled until worker is set"}
        </div>
      )}
    </CardCell>
  )
}

function RemotesCell(props: { s: StatusSnapshot }): JSX.Element {
  const ps = props.s.providers ?? []
  return (
    <CardCell title="Remote Providers" icon={<IconGlobe size={18} />}>
      <div className="text-xl font-mono font-extrabold text-black">
        {ps.length ? `${ps.length} active` : <span className="text-zinc-500 font-normal">none</span>}
      </div>
      <div className="flex flex-wrap gap-1.5 pt-1">
        {ps.slice(0, 4).map((p) => (
          <span
            key={p.name}
            className="px-2 py-0.5 rounded text-xs font-mono font-bold bg-black text-white border border-black"
          >
            {p.name}
          </span>
        ))}
        {ps.length > 4 && (
          <span className="px-2 py-0.5 rounded text-xs font-mono font-bold text-black border border-black">
            +{ps.length - 4}
          </span>
        )}
      </div>
    </CardCell>
  )
}

function PrivacyCell(props: { s: StatusSnapshot }): JSX.Element {
  const p = props.s.privacy
  const active = p?.enabled ?? false
  return (
    <CardCell title="Privacy Gate" icon={<IconShield size={18} />}>
      <div className="flex items-center gap-2">
        <span
          className="px-2.5 py-1 rounded-full text-xs font-mono font-extrabold border-2 border-black bg-black text-white"
        >
          {active ? "Active" : "Disabled"}
        </span>
      </div>
      <div className="text-xs font-mono text-black font-bold">
        {p
          ? `${p.mode}${p.blockOnCritical ? " · blocks critical" : ""}${props.s.legacyDelegation ? " · legacy" : ""}`
          : "no gate state"}
      </div>
    </CardCell>
  )
}

function CostCell(props: { s: StatusSnapshot }): JSX.Element {
  const c = props.s.cost
  const tot = c?.total.cost || 0
  const wShare = tot ? Math.round((c.worker.cost / tot) * 100) : 0
  const rShare = tot ? Math.round((c.remote.cost / tot) * 100) : 0
  return (
    <CardCell title="Session Cost" icon={<IconCoin size={18} />}>
      <div className="text-xl font-mono font-extrabold text-black">
        {c ? fmtCost(tot) : <span className="text-zinc-500 font-normal">idle</span>}
      </div>
      <div className="space-y-1.5 text-xs font-mono text-black font-bold">
        <div className="flex items-center gap-2">
          <span className="w-12 text-[10px] uppercase">local</span>
          <div className="flex-1 h-2 bg-white border border-black rounded-full overflow-hidden">
            <div className="h-full bg-black" style={{ width: `${wShare}%` }} />
          </div>
          <span className="w-12 text-right">{c ? fmtCost(c.worker.cost) : "-"}</span>
        </div>
        <div className="flex items-center gap-2">
          <span className="w-12 text-[10px] uppercase">remote</span>
          <div className="flex-1 h-2 bg-white border border-black rounded-full overflow-hidden">
            <div className="h-full bg-black" style={{ width: `${rShare}%` }} />
          </div>
          <span className="w-12 text-right">{c ? fmtCost(c.remote.cost) : "-"}</span>
        </div>
      </div>
      <div className="text-xs font-mono text-black font-bold">
        {c ? `${c.total.calls} calls · ${c.total.tokensIn}/${c.total.tokensOut} tokens` : "no requests yet"}
      </div>
    </CardCell>
  )
}

function QuotasCell(props: { s: StatusSnapshot }): JSX.Element {
  const qs = props.s.quotas ?? []
  return (
    <CardCell title="Provider Quotas" icon={<IconGauge size={18} />}>
      {qs.length ? (
        <div className="space-y-2">
          {qs.slice(0, 3).map((q) => (
            <div key={q.provider} className="space-y-1 text-xs font-mono font-bold">
              <div className="flex justify-between text-black">
                <span>{q.provider}</span>
                <span>{q.used}/{q.limit}</span>
              </div>
              <div className="h-2 bg-white border border-black rounded-full overflow-hidden">
                <div
                  className="h-full bg-black"
                  style={{ width: `${Math.min(q.percentUsed, 100)}%` }}
                />
              </div>
            </div>
          ))}
          <div className="text-[11px] font-mono font-bold text-black">
            {qs.find((q) => q.exhausted) ? "budget exhausted — fallback active" : "budgets healthy"}
          </div>
        </div>
      ) : (
        <div>
          <div className="text-sm text-zinc-600 font-bold">No quotas set</div>
          <div className="text-xs text-black font-medium mt-1">Configure quotas in Config → Providers</div>
        </div>
      )}
    </CardCell>
  )
}

function SaverCell(props: { s: StatusSnapshot }): JSX.Element {
  const t = props.s.compression
  return (
    <CardCell title="Token Compression" icon={<IconBolt size={18} />}>
      <div className="text-xl font-mono font-extrabold text-black">
        {t && t.calls > 0 ? t.savedChars.toLocaleString() : <span className="text-zinc-500 font-normal">idle</span>}
      </div>
      <div className="text-xs font-mono text-black font-bold">
        {t && t.calls > 0 ? `${t.calls} outputs compressed · characters saved` : "compresses tool outputs before context"}
      </div>
    </CardCell>
  )
}

function ToolsCell(props: { s: StatusSnapshot }): JSX.Element {
  const tools = props.s.tools
  return (
    <CardCell title="Active Tools" icon={<IconSignal size={18} />}>
      <div className="text-xl font-mono font-extrabold text-black">
        {tools.length ? `${tools.length} enabled` : <span className="text-zinc-500 font-normal">none</span>}
      </div>
      <div className="flex flex-wrap gap-1.5 pt-1">
        {tools.slice(0, 6).map((t) => (
          <span
            key={t}
            className="px-2 py-0.5 rounded text-xs font-mono bg-black text-white border border-black font-bold"
          >
            {t}
          </span>
        ))}
        {tools.length > 6 && (
          <span className="px-2 py-0.5 rounded text-xs font-mono font-bold text-black border border-black">
            +{tools.length - 6}
          </span>
        )}
      </div>
    </CardCell>
  )
}

function DelegationCell(props: { s: StatusSnapshot }): JSX.Element {
  const ts = props.s.delegationTargets ?? []
  const withPattern = ts.filter((t) => t.taskPattern)
  return (
    <CardCell title="Delegation Targets" icon={<IconGlobe size={18} />}>
      <div className="text-xl font-mono font-extrabold text-black">
        {ts.length ? `${ts.length} target${ts.length > 1 ? "s" : ""}` : <span className="text-zinc-500 font-normal">worker only</span>}
      </div>
      <div className="text-xs font-mono text-black font-bold">
        {withPattern.length
          ? withPattern.slice(0, 2).map((t) => `${t.taskPattern} → ${t.provider}/${t.model}`).join(" · ")
          : ts.length
            ? `all tasks → ${ts[0].provider}/${ts[0].model}`
            : "every task stays on local worker"}
      </div>
    </CardCell>
  )
}