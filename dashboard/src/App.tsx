import { useCallback, useEffect, useRef, useState } from "react"
import { api, eventsUrl, type AuditEntry, type ServerMessage, type StatusSnapshot } from "./api"
import { ConfigPanel } from "./config-panel"
import { GuidePanel } from "./guide-panel"
import { OverviewPanel } from "./overview-panel"
import {
  IconArrow,
  IconBook,
  IconClose,
  IconCode,
  IconCpu,
  IconGlobe,
  IconPulse,
  IconShield,
  IconSignal,
  IconSliders,
  IconSun,
  IconWrench,
  IconTable,
} from "./icons"
import "./styles.css"

export type Tab =
  | "overview"
  | "live"
  | "audit"
  | "sec-worker"
  | "sec-providers"
  | "sec-delegation"
  | "sec-privacy"
  | "sec-tools"
  | "sec-advanced"

interface StreamRow {
  id: number
  ts: string
  type: string
  body: string
}

const EVT_CLASS: Record<string, string> = {
  text: "text-zinc-300",
  tool_call: "text-white font-mono font-bold",
  tool_result: "text-zinc-300 font-mono",
  delegation_sent: "text-white font-mono font-bold underline",
  delegation_result: "text-zinc-200 font-mono font-bold",
  cost_update: "text-zinc-400 font-mono",
  privacy_sanitized: "text-zinc-300 font-mono",
  compression: "text-zinc-400 font-mono",
  fallback: "text-white font-bold",
  quota_skip: "text-zinc-400 font-bold",
  error: "text-white font-extrabold bg-zinc-800 px-1",
}

const esc = (s: unknown): string => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;")
const timeOf = (iso: string): string => iso.slice(11, 19)

function useClock(): string {
  const [now, setNow] = useState(() => new Date())
  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), 1000)
    return () => clearInterval(t)
  }, [])
  return now.toLocaleTimeString()
}

export default function App(): JSX.Element {
  const [status, setStatus] = useState<StatusSnapshot | null>(null)
  const [rows, setRows] = useState<StreamRow[]>([])
  const [link, setLink] = useState<"connecting" | "open" | "down">("connecting")
  const [tab, setTab] = useState<Tab>("overview")
  const [guideOpen, setGuideOpen] = useState(false)
  const rowId = useRef(0)
  const clock = useClock()

  const [dark, setDark] = useState<boolean>(false)

  useEffect(() => {
    document.documentElement.dataset.theme = "light"
    document.documentElement.classList.remove("dark")
    document.querySelector('meta[name="theme-color"]')?.setAttribute("content", "#ffffff")
  }, [dark])

  useEffect(() => {
    const es = new EventSource(eventsUrl())
    es.onopen = () => setLink("open")
    es.onerror = () => setLink("down")
    es.onmessage = (m) => {
      const data = JSON.parse(m.data) as ServerMessage
      if (data.kind === "snapshot") {
        setStatus(data.status)
        setLink("open")
      } else if (data.kind === "event") {
        const ev = data.event
        const body = typeof ev.data === "object" ? JSON.stringify(ev.data).slice(0, 200) : String(ev.data ?? "")
        setRows((prev) => {
          const next = [...prev, { id: ++rowId.current, ts: timeOf(ev.timestamp), type: ev.type, body }]
          return next.length > 400 ? next.slice(next.length - 400) : next
        })
      }
    }
    return () => es.close()
  }, [])

  useEffect(() => {
    api.status().then(setStatus).catch(() => {})
  }, [])

  const goConfig = useCallback((sectionId: string) => {
    setTab(sectionId as Tab)
  }, [])

  const isConfigTab = tab.startsWith("sec-")

  return (
    <div className="min-h-screen w-full flex flex-row overflow-hidden bg-white text-black font-sans selection:bg-black selection:text-white">
      {/* Sidebar Navigation */}
      <Sidebar
        tab={tab}
        onTab={setTab}
        onGuide={() => setGuideOpen(true)}
        clock={clock}
      />

      {/* Main Content Workspace */}
      <div className="flex-1 flex flex-col min-w-0 h-screen overflow-hidden bg-white">
        {/* Top Header Bar */}
        <Header
          status={status}
          link={link}
          dark={dark}
          onToggleDark={() => setDark((d) => !d)}
          onNavigate={(targetTab) => setTab(targetTab)}
        />

        {/* Dynamic Screen Viewport */}
        <div className="flex-1 overflow-y-auto overflow-x-hidden p-4 md:p-6 lg:p-8 min-w-0 flex flex-col bg-white">
          <main className="w-full max-w-7xl mx-auto flex-1 min-w-0 flex flex-col bg-white">
            {tab === "overview" && <OverviewPanel status={status} onJump={goConfig} onGuide={() => setGuideOpen(true)} />}
            {tab === "live" && <LivePanel rows={rows} link={link} />}
            {tab === "audit" && <AuditPanel key="audit" />}
            {isConfigTab && (
              <ConfigPanel
                key={`config-${tab}`}
                status={status}
                focusCategory={tab}
                onSelectCategory={(catId) => setTab(catId as Tab)}
              />
            )}
          </main>
        </div>
      </div>

      {guideOpen && <GuideDrawer onClose={() => setGuideOpen(false)} status={status} />}
    </div>
  )
}

function Sidebar(props: {
  tab: Tab
  onTab: (t: Tab) => void
  onGuide: () => void
  clock: string
}): JSX.Element {
  const monitoringGroup: { id: Tab; label: string; icon: React.ReactNode }[] = [
    { id: "overview", label: "Status Overview", icon: <IconPulse size={17} /> },
    { id: "live", label: "Live Stream", icon: <IconSignal size={17} /> },
    { id: "audit", label: "Audit Log", icon: <IconTable size={17} /> },
  ]

  const configGroup: { id: Tab; label: string; icon: React.ReactNode }[] = [
    { id: "sec-worker", label: "Local Worker", icon: <IconCpu size={17} /> },
    { id: "sec-providers", label: "Remote Providers", icon: <IconGlobe size={17} /> },
    { id: "sec-delegation", label: "Task Delegation", icon: <IconArrow size={17} /> },
    { id: "sec-privacy", label: "Privacy Gate", icon: <IconShield size={17} /> },
    { id: "sec-tools", label: "Tool Allowlist", icon: <IconSliders size={17} /> },
    { id: "sec-advanced", label: "Advanced Raw", icon: <IconCode size={17} /> },
  ]

  return (
    <aside
      aria-label="Navigation"
      className="w-64 flex-none h-screen bg-white text-black border-r-2 border-black flex flex-col z-30 select-none"
    >
      {/* Brand Header */}
      <div className="h-16 px-5 border-b-2 border-black flex items-center gap-3 flex-none bg-white">
        <span className="w-8 h-8 rounded-lg bg-black text-white flex items-center justify-center flex-shrink-0 font-extrabold shadow-xs">
          <IconPulse size={19} strokeWidth={2.5} />
        </span>
        <div className="flex flex-col">
          <span className="font-extrabold tracking-tight text-sm text-black leading-none">
            ALONE<span className="text-black font-extrabold mx-0.5">·</span>ROUTER
          </span>
          <span className="text-[10px] font-mono font-bold text-zinc-700 mt-1 uppercase tracking-wider">
            Control Room
          </span>
        </div>
      </div>

      {/* Navigation Group Items */}
      <nav className="flex-1 overflow-y-auto px-3 py-4 space-y-6 bg-white">
        <div>
          <div className="text-[10px] font-bold text-black uppercase tracking-wider px-3 mb-2">
            MONITORING
          </div>
          <div className="space-y-1">
            {monitoringGroup.map((item) => {
              const active = props.tab === item.id
              return (
                <button
                  key={item.id}
                  onClick={() => props.onTab(item.id)}
                  aria-current={active ? "page" : undefined}
                  className={`w-full flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-bold transition-all ${
                    active
                      ? "border-l-4 border-black bg-black text-white rounded-l-none pl-2.5"
                      : "text-black hover:bg-black hover:text-white"
                  }`}
                >
                  <span className={active ? "text-white" : "text-black"}>{item.icon}</span>
                  <span className="truncate">{item.label}</span>
                </button>
              )
            })}
          </div>
        </div>

        <div>
          <div className="text-[10px] font-bold text-black uppercase tracking-wider px-3 mb-2">
            CONFIGURATION
          </div>
          <div className="space-y-1">
            {configGroup.map((item) => {
              const active = props.tab === item.id
              return (
                <button
                  key={item.id}
                  onClick={() => props.onTab(item.id)}
                  aria-current={active ? "page" : undefined}
                  className={`w-full flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-bold transition-all ${
                    active
                      ? "border-l-4 border-black bg-black text-white rounded-l-none pl-2.5"
                      : "text-black hover:bg-black hover:text-white"
                  }`}
                >
                  <span className={active ? "text-white" : "text-black"}>{item.icon}</span>
                  <span className="truncate">{item.label}</span>
                </button>
              )
            })}
          </div>
        </div>

        <div>
          <div className="text-[10px] font-bold text-black uppercase tracking-wider px-3 mb-2">
            DOCUMENTATION
          </div>
          <button
            onClick={props.onGuide}
            className="w-full flex items-center gap-3 px-3 py-2.5 rounded-lg text-sm font-bold text-black hover:bg-black hover:text-white transition-all"
          >
            <span className="text-black">
              <IconBook size={17} />
            </span>
            <span className="truncate">Setup Guide</span>
          </button>
        </div>
      </nav>

      {/* Sidebar Footer with Clock */}
      <div className="px-4 py-3.5 border-t-2 border-black flex items-center justify-between text-xs font-mono text-black font-extrabold bg-white">
        <span className="flex items-center gap-2">
          <span className="w-2 h-2 rounded-full bg-black animate-pulse" />
          <span>SYS ONLINE</span>
        </span>
        <span>{props.clock}</span>
      </div>
    </aside>
  )
}

function Header(props: {
  status: StatusSnapshot | null
  link: "connecting" | "open" | "down"
  dark: boolean
  onToggleDark: () => void
  onNavigate: (t: Tab) => void
}): JSX.Element {
  const st = props.status

  const isPrivacyOn = st?.privacy.enabled ?? false
  const isWorkerSet = Boolean(st?.worker)
  const isConnected = props.link === "open"

  return (
    <header className="h-16 px-6 border-b-2 border-black bg-white flex items-center justify-between gap-4 flex-none z-20 text-black">
      {/* Status Badges Header Section */}
      <div className="flex items-center gap-3 overflow-x-auto py-1 no-scrollbar">
        {/* Privacy Pill */}
        <div
          className="flex items-center gap-2 px-3 py-1.5 rounded-full text-xs font-mono font-bold border-2 border-black bg-white text-black transition-all"
        >
          <span className={`w-2 h-2 rounded-full ${isPrivacyOn ? "bg-black" : "bg-zinc-400 animate-pulse"}`} />
          <span>{isPrivacyOn ? "PRIVACY ACTIVE" : "PRIVACY OFF"}</span>
          {!isPrivacyOn && (
            <button
              onClick={() => props.onNavigate("sec-privacy")}
              className="ml-1 px-2 py-0.5 rounded text-[10px] font-sans font-bold bg-black text-white hover:bg-zinc-800 transition-colors flex items-center gap-1"
            >
              <IconWrench size={11} /> Fix
            </button>
          )}
        </div>

        {/* Worker Status Pill */}
        <div
          className="flex items-center gap-2 px-3 py-1.5 rounded-full text-xs font-mono font-bold border-2 border-black bg-white text-black transition-all"
        >
          <span className={`w-2 h-2 rounded-full ${isWorkerSet ? "bg-black" : "bg-zinc-400 animate-pulse"}`} />
          <span>{isWorkerSet ? `WORKER ${st?.worker?.modelId.slice(0, 20)}` : "WORKER UNSET"}</span>
          {!isWorkerSet && (
            <button
              onClick={() => props.onNavigate("sec-worker")}
              className="ml-1 px-2 py-0.5 rounded text-[10px] font-sans font-bold bg-black text-white hover:bg-zinc-800 transition-colors flex items-center gap-1"
            >
              <IconWrench size={11} /> Fix
            </button>
          )}
        </div>

        {/* Link Connection Pill */}
        <div
          className="flex items-center gap-2 px-3 py-1.5 rounded-full text-xs font-mono font-bold border-2 border-black bg-white text-black transition-all"
        >
          <span
            className={`w-2 h-2 rounded-full ${
              isConnected ? "bg-black animate-pulse" : "bg-zinc-400"
            }`}
          />
          <span>{isConnected ? "STREAM LIVE" : props.link === "connecting" ? "CONNECTING…" : "DISCONNECTED"}</span>
          {!isConnected && (
            <button
              onClick={() => props.onNavigate("live")}
              className="ml-1 px-2 py-0.5 rounded text-[10px] font-sans font-bold bg-black text-white hover:bg-zinc-800 transition-colors flex items-center gap-1"
            >
              <IconWrench size={11} /> Fix
            </button>
          )}
        </div>

        {st?.readOnly && (
          <span className="px-2.5 py-1 rounded-full text-xs font-mono font-bold bg-black text-white border border-black">
            READ-ONLY
          </span>
        )}
      </div>

      {/* Floating Compact Icon Mode Indicator */}
      <button
        type="button"
        onClick={props.onToggleDark}
        aria-label="Mode indicator"
        className="p-2.5 rounded-lg border-2 border-black bg-white text-black hover:bg-black hover:text-white transition-all shadow-xs flex items-center justify-center flex-none font-bold"
      >
        <IconSun size={18} />
      </button>
    </header>
  )
}

function GuideDrawer(props: { onClose: () => void; status: StatusSnapshot | null }): JSX.Element {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") props.onClose()
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [props])

  return (
    <>
      <div
        className="fixed inset-0 bg-black/60 backdrop-blur-xs z-40 transition-opacity"
        onClick={props.onClose}
      />
      <aside
        role="dialog"
        aria-modal="true"
        aria-label="Setup guide"
        className="fixed inset-y-0 right-0 w-full max-w-xl bg-white border-l-2 border-black shadow-2xl z-50 flex flex-col animate-fade-in text-black"
      >
        <div className="h-16 px-6 border-b-2 border-black flex items-center justify-between flex-none bg-white">
          <span className="font-extrabold text-base text-black">Setup Guide</span>
          <button
            onClick={props.onClose}
            aria-label="Close guide"
            className="p-2 rounded-lg text-black hover:bg-black hover:text-white transition-colors"
          >
            <IconClose size={18} />
          </button>
        </div>
        <div className="flex-1 overflow-y-auto p-6 bg-white">
          <GuidePanel status={props.status} />
        </div>
      </aside>
    </>
  )
}

function LivePanel(props: { rows: StreamRow[]; link: string }): JSX.Element {
  const ref = useRef<HTMLDivElement>(null)
  const pinned = useRef(true)

  const onScroll = () => {
    const el = ref.current
    if (!el) return
    pinned.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40
  }

  useEffect(() => {
    const el = ref.current
    if (el && pinned.current) el.scrollTop = el.scrollHeight
  }, [props.rows])

  return (
    <div className="bg-white rounded-xl shadow-xs border-2 border-black flex flex-col h-[calc(100vh-140px)] min-w-0 overflow-hidden text-black">
      <div className="px-6 py-4 border-b-2 border-black flex items-center justify-between flex-none bg-white">
        <span className="font-bold text-base text-black">Realtime Event Stream</span>
        <span
          className="px-3 py-1 rounded-full text-xs font-mono font-bold border-2 border-black bg-white text-black flex items-center gap-1.5"
        >
          <span className={`w-2 h-2 rounded-full ${props.link === "open" ? "bg-black animate-pulse" : "bg-zinc-400"}`} />
          {props.link.toUpperCase()}
        </span>
      </div>
      <div
        ref={ref}
        onScroll={onScroll}
        className="flex-1 overflow-y-auto p-4 space-y-2 bg-black font-mono text-xs text-white min-w-0"
      >
        {props.rows.length === 0 ? (
          <div className="h-full flex items-center justify-center text-zinc-400 italic">
            {props.link === "open" ? "Connected — waiting for incoming requests…" : "Stream disconnected — retrying…"}
          </div>
        ) : (
          props.rows.map((r) => (
            <div key={r.id} className="flex items-start gap-3 py-1 border-b border-zinc-900 leading-relaxed break-all">
              <span className="text-zinc-400 flex-none">{r.ts}</span>
              <span className={`flex-none px-1.5 py-0.5 rounded text-[11px] font-bold bg-zinc-900 ${EVT_CLASS[r.type] ?? "text-zinc-300"}`}>
                {r.type}
              </span>
              <span className="flex-1 text-white break-all">{esc(r.body)}</span>
            </div>
          ))
        )}
      </div>
    </div>
  )
}

function AuditPanel(): JSX.Element {
  const [entries, setEntries] = useState<AuditEntry[] | null>(null)
  const [outcome, setOutcome] = useState("")
  const [q, setQ] = useState("")
  const [err, setErr] = useState("")

  const load = useCallback(async () => {
    setErr("")
    try {
      const data = await api.audit(outcome, q)
      setEntries(data.entries)
    } catch (e) {
      setErr((e as Error).message)
      setEntries([])
    }
  }, [outcome, q])

  useEffect(() => {
    void load()
  }, [load])

  return (
    <div className="bg-white rounded-xl shadow-xs border-2 border-black p-6 space-y-6 flex flex-col min-w-0 overflow-hidden text-black">
      <div className="flex flex-col md:flex-row items-stretch md:items-center justify-between gap-4">
        <div className="flex flex-1 items-center gap-3">
          <input
            className="flex-1 bg-white border-2 border-black rounded-lg px-3.5 py-2 text-sm text-black placeholder:text-zinc-500 focus:outline-none focus:ring-2 focus:ring-black transition-all font-medium"
            placeholder="Filter by task ID, target provider, or pattern hit…"
            value={q}
            onChange={(e) => setQ(e.target.value)}
          />
          <select
            className="bg-white border-2 border-black rounded-lg px-3.5 py-2 text-sm text-black focus:outline-none focus:ring-2 focus:ring-black transition-all font-bold cursor-pointer"
            value={outcome}
            onChange={(e) => setOutcome(e.target.value)}
          >
            <option value="">All Outcomes</option>
            <option value="pass">Pass</option>
            <option value="rewritten">Rewritten</option>
            <option value="redacted">Redacted</option>
            <option value="blocked">Blocked</option>
          </select>
        </div>
        <button
          onClick={() => void load()}
          className="px-4 py-2 rounded-lg bg-black text-white font-bold text-sm hover:bg-zinc-800 transition-colors"
        >
          Reload
        </button>
        {err && <span className="text-xs font-mono text-black font-bold">{err}</span>}
      </div>

      <div className="overflow-x-auto border-2 border-black rounded-lg">
        <table className="w-full text-left text-sm">
          <thead className="bg-black text-white text-xs font-bold uppercase tracking-wider border-b-2 border-black">
            <tr>
              <th className="px-4 py-3">Timestamp</th>
              <th className="px-4 py-3">Task ID</th>
              <th className="px-4 py-3">Target Model</th>
              <th className="px-4 py-3">Outcome</th>
              <th className="px-4 py-3">Hits</th>
              <th className="px-4 py-3 text-right">In Chars</th>
              <th className="px-4 py-3 text-right">Out Chars</th>
            </tr>
          </thead>
          <tbody className="divide-y-2 divide-black text-black font-semibold bg-white">
            {entries === null ? (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-zinc-600 italic font-medium">
                  Loading audit entries…
                </td>
              </tr>
            ) : entries.length === 0 ? (
              <tr>
                <td colSpan={7} className="px-4 py-8 text-center text-zinc-600 italic font-medium">
                  No audit entries found
                </td>
              </tr>
            ) : (
              entries.map((e, i) => (
                <tr key={i} className="hover:bg-zinc-100 transition-colors">
                  <td className="px-4 py-3 text-xs font-mono font-bold text-black">{e.timestamp.slice(11, 19)}</td>
                  <td className="px-4 py-3 text-xs font-mono font-extrabold text-black">{e.taskId.slice(0, 8)}</td>
                  <td className="px-4 py-3 text-xs font-mono font-bold">{e.targetProvider}/{e.targetModel}</td>
                  <td className="px-4 py-3">
                    <span className="px-2 py-0.5 rounded text-xs font-mono font-bold bg-black text-white border border-black">
                      {e.outcome}
                    </span>
                  </td>
                  <td className="px-4 py-3 text-xs font-mono font-bold text-zinc-700">{e.hits.map((h) => h.label).join(", ") || "-"}</td>
                  <td className="px-4 py-3 text-right font-mono text-xs font-bold">{e.charsIn.toLocaleString()}</td>
                  <td className="px-4 py-3 text-right font-mono text-xs font-bold">{e.charsOut.toLocaleString()}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  )
}