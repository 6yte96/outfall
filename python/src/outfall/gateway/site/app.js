/* outfall command center — light precision-blueprint SPA.
   Tabs: overview · models · runners · worker · chat · events · audit · config.
   Polls /api/runners + /api/status; streams router events over SSE. */

"use strict";

const TOKEN_KEY = "ar_dash_token";

const state = {
  token: null,
  snap: null,
  status: null,
  providers: null,
  models: null, // routable ids from /v1/models — the same catalog a harness sees
  usage: null, // /api/usage — the request-log analytics; "path" is shown in the tab
  cfg: null,
  audit: [],
  auditAt: 0,
  auditBadge: 0,
  crossings: [],
  crossingsSummary: null,
  crossingsAt: 0,
  decisions: [],
  decisionsSummary: null,
  decisionsPath: null,
  decisionsAt: 0,
  workerHost: null,
  connect: null,
  routingEditing: false,
  evFilter: "all",
  evPaused: false,
  auditOutcome: "",
  auditQ: "",
  events: [],
  pinnedEv: false,
  evBadge: 0,
  tab: "overview",
  quitted: false,
  cfgPending: null,
  lastEvent: null,
};

const $ = (id) => document.getElementById(id);
const esc = (s) =>
  String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));

/* ------------------------------------------------------------- helpers */

function fmtSize(b) {
  if (!b) return "—";
  const gb = b / 1024 ** 3;
  if (gb >= 1) return gb.toFixed(1) + " GB";
  const mb = b / 1024 ** 2;
  return (mb < 1 ? mb.toFixed(1) : Math.round(mb)) + " MB";
}

function fmtNum(n) {
  n = Number(n || 0);
  if (n >= 1e9) return (n / 1e9).toFixed(1).replace(/\.0$/, "") + "B";
  if (n >= 1e6) return (n / 1e6).toFixed(1).replace(/\.0$/, "") + "M";
  if (n >= 1e3) return (n / 1e3).toFixed(1).replace(/\.0$/, "") + "k";
  return String(n);
}

function fmtMoney(v) {
  v = Number(v || 0);
  return "$" + (v >= 0.01 ? v.toFixed(3) : v > 0 ? v.toPrecision(2) : "0.000");
}

function fmtDur(ms) {
  ms = Number(ms || 0);
  if (ms >= 60000) return (ms / 60000).toFixed(1) + " min";
  if (ms >= 1000) return (ms / 1000).toFixed(1) + " s";
  return ms + " ms";
}

function fmtTime(ts) {
  if (!ts) return "—";
  const t = new Date(ts);
  return t.toLocaleTimeString([], { hour12: false }) + ":" +
    String(t.getMilliseconds()).padStart(3, "0");
}

// Audit timestamps are stored in UTC. Show them in the viewer's local zone so
// an entry written seconds ago does not look hours old on a demo screen.
function fmtDateTime(ts) {
  if (!ts) return "—";
  const t = new Date(ts);
  const p = (n) => String(n).padStart(2, "0");
  return `${t.getFullYear()}-${p(t.getMonth() + 1)}-${p(t.getDate())} ` +
    `${p(t.getHours())}:${p(t.getMinutes())}:${p(t.getSeconds())}`;
}

function fmtAgo(ts) {
  const t = new Date(ts).getTime();
  if (!t) return "—";
  const s = Math.max(0, Math.round((Date.now() - t) / 1000));
  if (s < 60) return s + "s ago";
  if (s < 3600) return Math.round(s / 60) + "m ago";
  return Math.round(s / 3600) + "h ago";
}

// Same duplicate-message suppression the loaders need: event-driven refreshes
// can fire in quick succession while the gateway is down, and a toast per
// attempt would bury the console.
const lastToasts = new Map();
function toastOnce(key, msg) {
  const now = Date.now();
  if (now - (lastToasts.get(key) || 0) < 8000) return;
  lastToasts.set(key, now);
  toast(msg);
}

/* ------------------------------------------------------------- auth */

function consumeUrlToken() {
  const t = new URLSearchParams(location.search).get("token") || "";
  if (t) {
    const u = new URL(location.href);
    u.searchParams.delete("token");
    history.replaceState({}, "", u.pathname + u.search + u.hash);
  }
  return t;
}

async function api(path, opts = {}) {
  const headers = { ...(opts.headers || {}) };
  if (state.token) headers["Authorization"] = "Bearer " + state.token;
  const res = await fetch(path, { ...opts, headers });
  if (res.status === 401) {
    showTokenModal("token rejected — try again");
    return null;
  }
  const ct = res.headers.get("content-type") || "";
  if (!res.ok) {
    let msg = res.status + " " + res.statusText;
    let body = null;
    try {
      body = await res.json();
      msg = (body.error && body.error.message) || msg;
    } catch (_) { /* keep status text */ }
    const err = new Error(msg);
    err.status = res.status;
    err.body = body;
    throw err;
  }
  if (res.status === 204 || !ct.includes("json")) return null;
  return res.json();
}

function showTokenModal(err) {
  $("token-modal").classList.remove("hidden");
  $("token-err").classList.toggle("hidden", !err);
  if (err) $("token-err").textContent = err;
  setTimeout(() => $("token-input").focus(), 50);
}

function unlock() {
  const t = $("token-input").value.trim();
  if (!t) return;
  state.token = t;
  localStorage.setItem(TOKEN_KEY, t);
  init();
}

$("token-submit").addEventListener("click", unlock);
$("token-input").addEventListener("keydown", (e) => {
  if (e.key === "Enter") unlock();
});

/* ------------------------------------------------------------- tabs */

const PANELS = ["overview", "providers", "models", "runners", "worker", "chat", "events", "usage", "audit", "crossings", "decisions", "config"];

function switchTab(tab, silent) {
  if (!PANELS.includes(tab)) tab = "overview";
  if (tab === state.tab) return;
  state.tab = tab;
  if (!silent) history.replaceState({}, "", "#" + tab);
  for (const b of document.querySelectorAll("#tabs .tab")) {
    b.classList.toggle("on", b.dataset.tab === tab);
  }
  for (const p of PANELS) {
    $("tab-" + p).classList.toggle("on", p === tab);
  }
  if (tab === "events") {
    state.evBadge = 0;
    renderEventsTabBadge();
    renderConsole();
  }
  if (tab === "audit") {
    state.auditBadge = 0;
    renderAuditTabBadge();
    loadAudit();
  }
  if (tab === "crossings") loadCrossings();
  if (tab === "usage") loadUsage();
  if (tab === "decisions") loadDecisions();
  if (tab === "worker") loadWorkerHost();
  if (tab === "config") loadConfig();
  if (tab === "providers") loadProviders();
  if (tab === "chat") renderChatModels();
  if (tab === "overview") {
    renderAllStatus();
    loadConnect();
  }
}

for (const b of document.querySelectorAll("#tabs .tab")) {
  b.addEventListener("click", () => switchTab(b.dataset.tab));
}

window.addEventListener("hashchange", () => {
  const t = location.hash.slice(1);
  if (PANELS.includes(t)) switchTab(t, true);
});

function tabBadge(tab, cls) {
  const btn = document.querySelector(`#tabs .tab[data-tab="${tab}"]`);
  const el = document.createElement("i");
  el.className = cls + " hidden";
  btn.appendChild(el);
  return el;
}

const evBadgeEl = tabBadge("events", "ev-badge");
const auditBadgeEl = tabBadge("audit", "ev-badge");

function renderEventsTabBadge() {
  evBadgeEl.textContent = state.evBadge;
  evBadgeEl.classList.toggle("hidden", state.tab === "events" || !state.evBadge);
}

function renderAuditTabBadge() {
  auditBadgeEl.textContent = state.auditBadge;
  auditBadgeEl.classList.toggle("hidden", state.tab === "audit" || !state.auditBadge);
}

/* ------------------------------------------------------------- refresh layer */

// One place decides what needs refetching. Every mutation marks the scopes it
// invalidated; a short debounce coalesces bursts so a save that changes
// providers, models and the worker is one refresh instead of three races.
const DIRTY = new Set();
let dirtyTimer = null;
let refreshChain = Promise.resolve();

function markDirty(...scopes) {
  for (const s of scopes) DIRTY.add(s);
  if (dirtyTimer) clearTimeout(dirtyTimer);
  dirtyTimer = setTimeout(() => {
    dirtyTimer = null;
    refreshChain = refreshChain.then(flushDirty).catch(() => {});
  }, 150);
}

// The honest name for "changed something that could show up anywhere".
function refreshAll(...extra) {
  markDirty("snapshot", "status", "models", ...extra);
}

async function flushDirty() {
  const want = new Set(DIRTY);
  DIRTY.clear();
  if (!want.size || state.quitted || !state.token) return;
  const jobs = [];
  if (want.has("snapshot")) jobs.push(loadSnapshot(true));
  if (want.has("status")) jobs.push(loadStatus(true));
  if (want.has("providers")) jobs.push(loadProviders());
  if (want.has("config")) jobs.push(loadConfig());
  if (want.has("audit")) jobs.push(loadAudit());
  if (want.has("models")) jobs.push(loadModelsCatalog());
  await Promise.all(jobs);
}

/* ------------------------------------------------------------- providers */

const provDel = { id: null, at: 0 };
let provFilter = "all";

async function loadProviders() {
  try {
    const p = await api("/api/providers");
    if (!p) return;
    state.providers = p;
    renderProviders();
  } catch (err) {
    toast(String(err.message || err));
  }
}

function provAccount(id) {
  return ((state.providers && state.providers.accounts) || []).find((a) => a.name === id) || null;
}

function provFilterMatches(c) {
  if (provFilter === "configured") return !!provAccount(c.id);
  if (provFilter === "openai") return c.type === "openai-compat";
  if (provFilter === "anthropic") return c.type === "anthropic";
  return true;
}

function renderProviders() {
  const wrap = $("providers-grid");
  const data = state.providers;
  if (!data) {
    wrap.innerHTML = `<div class="empty">no registry — check the gateway token</div>`;
    return;
  }
  const readOnly = !!data.readOnly;
  const accounts = data.accounts || [];
  const routes = accounts.reduce((n, a) => n + (a.delegationTargets || []).length, 0);
  $("prov-count").textContent = `${accounts.length} keyed · ${data.catalog.length} in catalog · ${routes} routes`;
  for (const b of document.querySelectorAll("#prov-filters .pf")) {
    b.classList.toggle("on", b.dataset.pf === provFilter);
  }
  const q = ($("prov-search").value || "").trim().toLowerCase();
  let i = 0;
  const cards = data.catalog
    .filter((c) => {
      if (!provFilterMatches(c)) return false;
      if (!q) return true;
      return [c.id, c.name, c.defaultModel, ...(c.models || []), c.note].join(" ").toLowerCase().includes(q);
    })
    .map((c) => provCardHtml(c, readOnly, i++))
    .join("");
  wrap.innerHTML = cards || `<div class="empty">nothing matches “${esc($("prov-search").value)}”${provFilter !== "all" ? " in this filter" : ""}</div>`;
}

function provCardHtml(c, readOnly, idx) {
  const acc = provAccount(c.id);
  const configured = !!acc;
  const ant = c.type === "anthropic";
  const badge = `<span class="pv-badge${ant ? " ant" : ""}">${ant ? "anthropic" : "openai-compat"}</span>`;
  const dl = "prov-mods-" + c.id;
  const keyVal = configured ? acc.apiKeyMasked : "";
  const modelVal = configured && acc.defaultModel ? acc.defaultModel : c.defaultModel;
  let acts;
  if (readOnly) {
    acts = `<span class="pv-ro">read-only gateway — keys locked</span>`;
  } else if (configured) {
    acts =
      `<button class="btn ghost sm" data-test="${esc(c.id)}">test</button>` +
      `<button class="btn ghost sm" data-save="${esc(c.id)}">save</button>` +
      `<button class="btn ghost sm pv-remove" data-remove="${esc(c.id)}">remove</button>`;
  } else {
    acts = `<button class="btn primary sm pv-add" data-save="${esc(c.id)}">+ add key</button>`;
  }
  const routes =
    configured && acc.delegationTargets && acc.delegationTargets.length
      ? `<div class="pv-routes">${acc.delegationTargets.map((t) => `<span class="pv-route">→ ${esc(t)}</span>`).join("")}</div>`
      : "";
  const keyChip = configured ? `<span class="pv-key-chip" title="api key stored — masked">key ${esc(keyVal)}</span>` : "";
  return `<div class="prov-card${configured ? " on" : ""}" data-id="${esc(c.id)}" style="--i:${idx}">
    <datalist id="${dl}">${(c.models || []).map((m) => `<option value="${esc(m)}"></option>`).join("")}</datalist>
    <div class="pv-top">
      <span class="pv-lamp${configured ? " on" : ""}" title="${configured ? "key configured — live" : "no key — not enrolled"}"></span>
      <div class="pv-name-row"><b class="pv-name">${esc(c.name)}</b>${badge}</div>
      <code class="pv-id">${esc(c.id)}</code>
    </div>
    <div class="pv-wire"><span class="pv-arrow">➜</span><code>${esc(c.baseUrl)}</code>${keyChip}</div>
    ${c.note ? `<p class="pv-note">${esc(c.note)}</p>` : ""}
    ${routes}
    <div class="pv-fields">
      <label class="pv-field"><span>default model</span><input list="${dl}" id="pm-${esc(c.id)}" value="${esc(modelVal)}" spellcheck="false"></label>
      <label class="pv-field"><span>api key${configured ? " · overwrite to rotate" : ""}</span><input type="password" id="pk-${esc(c.id)}" placeholder="${configured ? esc(keyVal) : "sk-…"}" spellcheck="false" autocomplete="off"></label>
    </div>
    <div class="pv-acts">${acts}<span class="prov-test" id="pt-${esc(c.id)}"></span></div>
    <div class="prov-msg" id="pmsg-${esc(c.id)}"></div>
  </div>`;
}

$("providers-grid").addEventListener("click", async (e) => {
  const btn = e.target.closest("[data-save],[data-test],[data-remove]");
  if (!btn) return;
  const cid = btn.dataset.save || btn.dataset.test || btn.dataset.remove;
  const card = $("providers-grid").querySelector(`.prov-card[data-id="${cid}"]`);
  const msg = $("pmsg-" + cid);
  const id = (m) => $("p" + m + "-" + cid);
  if (btn.dataset.save) {
    msg.textContent = "";
    try {
      const out = await api("/api/providers/key", {
        method: "POST",
        headers: { "Content-Type": "application/json", "x-confirm-danger": "true" },
        body: JSON.stringify({ providerId: cid, apiKey: id("k").value.trim(), model: id("m").value.trim() }),
      });
      if (!out) return;
      msg.textContent = out.ok ? "saved — live now" : "save failed";
      if (out.ok) {
        msg.className = "prov-msg ok";
        refreshAll("providers");
      } else {
        msg.className = "prov-msg bad";
      }
    } catch (err) {
      toast(String(err.message || err));
    }
    return;
  }
  if (btn.dataset.test) {
    const t = $("pt-" + cid);
    t.textContent = "testing…";
    try {
      const out = await api("/api/providers/test", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ providerId: cid, model: id("m").value.trim() }),
      });
      if (!out) return;
      t.textContent = out.ok ? `✓ ${out.latencyMs}ms · ${out.reply}` : "✕ " + out.error;
      t.className = "prov-test " + (out.ok ? "ok" : "bad");
    } catch (err) {
      t.textContent = "✕ " + String(err.message || err);
      t.className = "prov-test bad";
    }
    return;
  }
  if (btn.dataset.remove) {
    const now = Date.now();
    if (provDel.id === cid && now - provDel.at < 4000) {
      try {
        const out = await api("/api/providers/key", {
          method: "DELETE",
          headers: { "Content-Type": "application/json", "x-confirm-danger": "true" },
          body: JSON.stringify({ providerId: cid }),
        });
        if (!out) return;
        provDel.id = null;
        refreshAll("providers");
        toast(cid + " removed");
      } catch (err) {
        toast(String(err.message || err));
      }
      return;
    }
    provDel.id = cid;
    provDel.at = now;
    btn.textContent = "sure?";
    setTimeout(() => {
      btn.textContent = "remove";
    }, 4000);
  }
});

$("prov-search").addEventListener("input", renderProviders);
$("prov-search").addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    $("prov-search").value = "";
    renderProviders();
  }
});
document.addEventListener("keydown", (e) => {
  if (e.key === "/" && !/^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName)) {
    e.preventDefault();
    $("prov-search").focus();
  }
});
$("prov-filters").addEventListener("click", (e) => {
  const b = e.target.closest("[data-pf]");
  if (!b) return;
  provFilter = b.dataset.pf;
  renderProviders();
});

/* ------------------------------------------------------------- polling + events */

async function loadSnapshot(quiet) {
  if (state.quitted || document.hidden) return;
  try {
    const snap = await api("/api/runners");
    if (!snap) return;
    state.snap = snap;
    renderAll();
  } catch (err) {
    if (!quiet) toastOnce("snapshot", "runners: " + String(err.message || err));
  }
}

async function loadStatus(quiet) {
  if (state.quitted || document.hidden) return;
  try {
    const s = await api("/api/status");
    if (!s) return;
    state.status = s;
    renderAllStatus();
  } catch (err) {
    if (!quiet) toastOnce("status", "status: " + String(err.message || err));
  }
}

// The chat model select is built from the same catalog /v1/models serves to
// clients — the dashboard can only offer ids the gateway would actually route.
async function loadModelsCatalog() {
  try {
    const out = await api("/v1/models");
    if (!out) return;
    state.models = out.data || [];
    renderChatModels();
  } catch (_) {
    // /v1/models failing leaves the select with "router" only; not worth a toast.
  }
}

// Every SSE frame goes through here. Events are not just console decoration:
// cost summaries patch the KPIs immediately, privacy events mark the audit log
// dirty, and delegation traffic refreshes status without waiting for the poll.
function handleEvent(ev) {
  state.lastEvent = ev;
  if (chat.evWindow) chat.evWindow.push(ev);
  pushEvent(ev);
  const d = ev.data || {};
  switch (ev.type) {
    case "cost_update":
      if (state.status && d.total) {
        state.status.cost = d;
        renderKpis();
        renderBudget();
      }
      break;
    case "delegation_sent":
    case "delegation_result":
    case "fallback":
    case "quota_skip":
    case "error":
      markDirty("status");
      break;
    case "privacy_sanitized":
      markDirty("status");
      if (state.tab !== "audit") {
        state.auditBadge += 1;
        renderAuditTabBadge();
      }
      if (state.tab === "audit") markDirty("audit");
      break;
    case "ask_sent":
    case "ask_result":
    case "ask_rejected":
    case "knowledge_hit":
      markDirty("status");
      if (state.tab !== "audit") {
        state.auditBadge += 1;
        renderAuditTabBadge();
      }
      if (state.tab === "audit") markDirty("audit");
      break;
  }
}

/* ------------------------------------------------------------- overview */

function renderKpis() {
  const wrap = $("kpis");
  const st = state.status;
  const w = state.snap && state.snap.worker ? state.snap.worker : {};
  const loaded = w.status === "loaded";
  const worker = (st && st.worker) || {};
  const cost = (st && st.cost) || {};
  const total = cost.total || {};
  const tIn = total.tokensIn || 0;
  const tOut = total.tokensOut || 0;
  const ws = wstate(w);
  const title = workerTitle(w);
  wrap.innerHTML = `
    <div class="kpi">
      <span class="k">Worker</span>
      <span class="v"><span class="dot ${ws.cls}" style="display:inline-block;vertical-align:middle;margin-right:8px"></span>${esc(shortModel(title))}<small>${loaded ? "" : " · " + ws.label}</small></span>
      <span class="s">${esc(w.provider || "—")} · ctx ${w.nCtx ?? "—"}</span>
    </div>
    <div class="kpi">
      <span class="k">Calls</span>
      <span class="v">${fmtNum(total.calls)}</span>
      <span class="s">local ${fmtNum((cost.worker || {}).calls)} · remote ${fmtNum((cost.remote || {}).calls)}</span>
    </div>
    <div class="kpi">
      <span class="k">Tokens</span>
      <span class="v">${fmtNum(tIn + tOut)}</span>
      <span class="s">${fmtNum(tIn)} in · ${fmtNum(tOut)} out</span>
    </div>
    <div class="kpi">
      <span class="k">Spend</span>
      <span class="v">${fmtMoney(total.cost)}</span>
      <span class="s">${fmtDur((worker.avgLatencyMs) || ((cost.worker || {}).avgLatencyMs) || 0)} avg worker</span>
    </div>`;
}

function shortModel(id) {
  // Drop the file extension and the quantisation suffix first: the identifier is
  // what a person reads, and "-Q4_K_M.gguf" is noise in a headline.
  let s = String(id || "").replace(/\.gguf$/i, "").replace(/-Q\d[\w]*$/i, "");
  if (!s) return "";
  if (s.length <= 24) return s;
  return s.slice(0, 21) + "…";
}

function wstate(w) {
  const raw = String((w && w.status) || "not-loaded");
  const map = {
    loaded: ["active", "live"],
    loading: ["starting…", "up"],
    down: ["down", "red"],
    error: ["failed", "red"],
    "not-loaded": ["no worker", ""],
  };
  const [label, cls] = map[raw] || ["unknown", ""];
  return { label, cls, raw };
}

function workerTitle(w) {
  // modelPath is the *configured* model from the config file — config truth,
  // not reality. Only show it once something is or was actually loaded;
  // never-loaded must say "no worker".
  if (!w || !w.status || w.status === "not-loaded") return "no worker";
  return w.activeModel || w.modelPath || "no worker";
}

function kvHtml(rows) {
  return `<div class="kv-grid">${rows
    .map(([k, v]) => `<div class="kv"><span>${k}</span><b>${v}</b></div>`)
    .join("")}</div>`;
}

function renderNextAction() {
  const el = $("ov-next");
  if (!el) return;
  const s = state.snap || {};
  const st = state.status || {};
  const w = s.worker || {};
  const loaded = w.status === "loaded";
  const remotes = (st.providers || []).length;
  el.classList.remove("next");
  if (!loaded) {
    el.classList.add("next");
    el.textContent = "No local worker is loaded. Open Worker and pick a model, or run Setup.";
    return;
  }
  if (!remotes) {
    el.classList.add("next");
    el.textContent = "Worker is up. Add a provider key if you want hard tasks to leave this machine.";
    return;
  }
  el.textContent = "Worker answers first. Hard work is delegated through the privacy gate.";
}

function renderOverview() {
  const s = state.snap;
  if (!s) return;
  const w = s.worker || {};
  const ws = wstate(w);
  renderNextAction();
  $("ov-worker-sub").innerHTML = `<span class="dot ${ws.cls}" style="display:inline-block;vertical-align:middle;margin-right:6px"></span>${ws.label}`;
  $("ov-worker").innerHTML = kvHtml([
    ["state", esc(w.status || "not-loaded") + (!w.alive && w.status !== "not-loaded" ? " · endpoint unreachable" : "")],
    ["provider", esc(w.provider || "—")],
    ["configured model", esc(w.modelPath || "—")],
    ["active model", esc(w.activeModel || "—")],
    ["ctx", esc(w.nCtx ?? "—")],
    ["gpu layers", esc(w.nGpuLayers ?? "—")],
    ["base url", esc(w.baseUrl || "—")],
  ]);

  const hw = s.hardware || {};
  const hwRows = [
    ["cpu", `${hw.cpuCores || "?"} cores`],
    ["memory", `${hw.memGb || "?"} GB`],
  ];
  if (hw.gpu) hwRows.push(["gpu", `${esc(hw.gpuName || "?")} · ${hw.gpuMemoryGb}GB vram`]);
  hwRows.push(["models dir", esc(s.modelsDir || "—")]);
  $("ov-hw").innerHTML = kvHtml(hwRows);
}

function renderRemotes() {
  const st = state.status;
  const wrap = $("ov-remotes");
  if (!st || !st.providers || !st.providers.length) {
    wrap.innerHTML = `<div class="kv-grid"><div class="kv"><span>pool</span><b>— none configured</b></div></div>`;
    return;
  }
  wrap.innerHTML = `<div class="kv-grid">` + st.providers.map((p) =>
    `<div class="kv"><span>${esc(p.name)} <span class="badge">${esc(p.type || "?")}</span></span>` +
    `<b>${p.models && p.models.length ? fmtNum(p.models.length) + " models · default " + esc((p.defaultModel || "—").split("/").pop()) : "no models"}</b></div>`
  ).join("") + `</div>`;
}

function renderDelegation() {
  const st = state.status;
  const wrap = $("ov-delegation");
  if (!st) { wrap.innerHTML = ""; return; }
  // The status poll re-renders this block every few seconds. Never clobber a
  // form someone is mid-way through editing.
  if (state.routingEditing) return;

  const rows = [];
  const p = st.privacy || {};
  const g = st.gate || {};
  const gateActive = g.active != null ? g.active : p.enabled !== false;
  const gate = !gateActive ? "off" : esc(p.mode || "redact") + (p.blockOnCritical ? " · blocks critical" : "");
  const gateNote = g.legacyIgnored ? " · legacyDelegation ignored" : !gateActive ? " · BYPASSED" : "";
  const gateTip = g.warnings && g.warnings.length ? ` title="${esc(g.warnings.join(" · "))}"` : "";
  rows.push(`<div class="kv"><span>privacy gate</span><b${gateActive ? "" : ' class="bad"'}${gateTip}>${gate}${gateNote}</b></div>`);

  const targets = st.delegationTargets || [];
  if (!targets.length) {
    rows.push(`<div class="kv"><span>targets</span><b>none — all local</b></div>`);
  } else {
    for (const t of targets) {
      rows.push(`<div class="kv"><span>${esc(t.taskPattern || "*")}</span><b>${esc(t.provider)}/${esc(t.model)}</b></div>`);
    }
  }

  const providers = (st.providers || []).map((x) => x.name);
  rows.push(
    providers.length
      ? `<div class="row gap" style="margin-top:10px"><button class="btn sm" id="routing-edit">edit routing</button></div>`
      : `<div class="note">Hard work stays local until a provider key is added.</div>`
  );
  wrap.innerHTML = `<div class="kv-grid">${rows.join("")}</div>`;
  const edit = $("routing-edit");
  if (edit) {
    edit.addEventListener("click", () => {
      state.routingEditing = true;
      state.routingDraft = (state.status.delegationTargets || []).map((t) => ({
        taskPattern: t.taskPattern || ".*",
        provider: t.provider,
        model: t.model,
      }));
      renderRoutingEditor();
    });
  }
}

function renderRoutingEditor() {
  const wrap = $("ov-delegation");
  const st = state.status || {};
  const providers = (st.providers || []).map((p) => p.name);
  const draft = state.routingDraft || [];
  const rows = draft
    .map(
      (t, i) => `<div class="rule-row" data-row="${i}">
        <input class="rule-pattern" value="${esc(t.taskPattern || ".*")}" placeholder=".*">
        <select class="rule-provider">${providers
          .map((p) => `<option${p === t.provider ? " selected" : ""}>${esc(p)}</option>`)
          .join("")}</select>
        <input class="rule-model" value="${esc(t.model || "")}" placeholder="model">
      </div>`
    )
    .join("");
  wrap.innerHTML = `<div class="kv-grid">
    <div class="kv"><span>route</span><b>${draft.length} target(s)</b></div>
    ${rows || '<div class="note">No targets yet — add one.</div>'}
    <div class="row gap" style="margin-top:10px">
      <button class="btn sm ghost" id="routing-add">+ target</button>
      <button class="btn sm" id="routing-save">save</button>
      <button class="btn sm ghost" id="routing-cancel">cancel</button>
    </div>
    <div class="note">Saving redirects outbound work. Every crossing is still gated and ledgered.</div>
  </div>`;

  $("routing-add").addEventListener("click", () => {
    state.routingDraft = [...(state.routingDraft || []), { taskPattern: ".*", provider: providers[0] || "", model: "" }];
    renderRoutingEditor();
  });
  $("routing-cancel").addEventListener("click", () => {
    state.routingEditing = false;
    state.routingDraft = null;
    renderDelegation();
  });
  $("routing-save").addEventListener("click", saveRouting);
}

async function saveRouting() {
  const rows = [...document.querySelectorAll("#ov-delegation .rule-row")];
  const targets = rows
    .map((r) => ({
      taskPattern: r.querySelector(".rule-pattern").value.trim() || null,
      provider: r.querySelector(".rule-provider").value,
      model: r.querySelector(".rule-model").value.trim(),
    }))
    .filter((t) => t.provider && t.model);
  try {
    await api("/api/config", {
      method: "POST",
      headers: { "x-confirm-danger": "true" },
      body: JSON.stringify({ delegation: { targets } }),
    });
    state.routingEditing = false;
    state.routingDraft = null;
    toastOnce("routing", targets.length ? "routing saved (" + targets.length + ")" : "routing saved — all local");
    loadStatus(true);
    loadSnapshot(true);
  } catch (err) {
    toastOnce("routing", "save failed: " + String(err.message || err));
  }
}

function renderBudget() {
  const st = state.status;
  const wrap = $("ov-budget");
  if (!st) {
    wrap.innerHTML = "";
    return;
  }
  const cost = st.cost || {};
  const total = cost.total || {};
  const rows = [
    ["total cost", fmtMoney(total.cost)],
    ["worker / remote", `${fmtMoney((cost.worker || {}).cost)} / ${fmtMoney((cost.remote || {}).cost)}`],
  ];
  const ask = st.ask || {};
  if (ask.remoteAsks != null) {
    rows.push(["ask ledger", `${ask.remoteAsks} remote · ${ask.knowledgeHits} known · ${ask.cacheHits} cached · ${ask.rejected} rej`]);
  }
  let quotas = "";
  const qs = st.quotas || [];
  if (qs.length) {
    quotas = `<div class="policy-list" style="padding:4px 18px 12px">` + qs.map((q) => {
      const pct = Math.min(100, q.percentUsed || 0);
      const cls = q.exhausted ? "bad" : pct >= 80 ? "warn" : "";
      return `<div style="margin-top:8px">
        <div style="display:flex;justify-content:space-between;font-size:11px;color:var(--muted);margin-bottom:4px">
          <span>${esc(q.provider)} · ${esc(q.window)}</span>
          <span>${fmtNum(q.used)} / ${fmtNum(q.limit)} · resets ${esc(q.resetsAt || "—")}</span>
        </div>
        <div class="task-bar"><i class="${cls}" style="width:${pct}%"></i></div>
      </div>`;
    }).join("") + `</div>`;
  }

  // Per-account credential health: which keys are live, which are dead, and when
  // a throttled one becomes usable again.
  let health = "";
  const ph = st.providerHealth || {};
  const accounts = Object.entries(ph).flatMap(([provider, list]) =>
    (list || []).map((a) => ({ ...a, provider }))
  );
  if (accounts.length > 1) {
    health = `<div class="policy-list" style="padding:4px 18px 12px">` + accounts.map((a) => {
      const tone = { ok: "ok", degraded: "warn", dead: "bad", rate_limited: "warn" }[a.status] || "";
      const retry = a.status === "ok"
        ? `${fmtNum(a.calls)} calls`
        : a.cooldownRemainingSec > 0
          ? `retry in ${Math.round(a.cooldownRemainingSec)}s`
          : "ready";
      const err = a.lastError ? ` · ${esc(a.lastError).slice(0, 60)}` : "";
      return `<div style="margin-top:8px">
        <div style="display:flex;justify-content:space-between;font-size:11px;color:var(--muted)">
          <span>${esc(a.provider)} / ${esc(a.label)}</span>
          <span><b style="color:var(--${tone === "ok" ? "ok" : tone === "bad" ? "bad" : "warn"})">${esc(a.status)}</b> · ${esc(retry)}</span>
        </div>
        ${err ? `<div style="font-size:10px;color:var(--muted);opacity:.75">${err}</div>` : ""}
      </div>`;
    }).join("") + `</div>`;
  }

  wrap.innerHTML = kvHtml(rows) + quotas + health;
}

function renderAllStatus() {
  renderKpis();
  renderNextAction();
  renderRemotes();
  renderDelegation();
  renderBudget();
  renderWorkerStats();
}

/* ------------------------------------------------------------- header + footer */

function renderHeader() {
  const s = state.snap;
  if (!s) return;
  const worker = s.worker || {};
  const ws = wstate(worker);
  const hw = s.hardware || {};
  const st = state.status || {};
  const chips = [];
  chips.push(
    `<span class="hchip big"><span class="dot ${ws.cls}"></span><b>${esc(shortModel(workerTitle(worker)))}</b><i>${ws.label}</i></span>`
  );
  const remotes = (st.providers || []).length;
  chips.push(
    `<span class="hchip" title="${remotes ? "remote providers configured" : "no remote providers — the worker handles everything"}">remotes <b>${remotes}</b></span>`
  );
  const p = st.privacy || {};
  const g = st.gate || {};
  const gateActive = g.active != null ? g.active : p.enabled !== false;
  const gateLabel = !gateActive ? "off" : p.mode || "redact";
  const gateTip =
    g.warnings && g.warnings.length ? esc(g.warnings.join(" · ")) : "privacy gate on outbound delegations";
  chips.push(
    `<span class="hchip${gateActive ? "" : " bad"}" title="${gateTip}">gate <b>${esc(gateLabel)}</b></span>`
  );
  if (hw.gpu) chips.push(`<span class="hchip">gpu <b>${esc(hw.gpuName || "?")}</b> ${hw.gpuMemoryGb}GB</span>`);
  else chips.push(`<span class="hchip">cpu <b>${hw.cpuCores || "?"}</b> cores</span>`);
  $("header-chips").innerHTML = chips.join("");
}

function renderBottom() {
  const s = state.snap;
  if (!s) return;
  const hw = s.hardware || {};
  const parts = [];
  if (hw.gpu) parts.push(`gpu <b>${esc(hw.gpuName || "?")}</b> · ${hw.gpuMemoryGb}GB vram`);
  parts.push(`cpu <b>${hw.cpuCores || "?"}</b> · ${hw.memGb || "?"}GB ram`);
  parts.push(`models dir <b>${esc(s.modelsDir || "—")}</b>`);
  $("hw").innerHTML = `hw · ${parts.join(" · ")}`;
  $("ro").textContent = s.readOnly ? "read-only gateway — config and model ops disabled" : "";
}

/* ------------------------------------------------------------- models tab */

async function runLoad(key, payload, note) {
  try {
    const out = await api(key === "upload" ? "/api/models/upload" : "/api/" + key, {
      method: "POST",
      headers: key === "upload" ? {} : { "Content-Type": "application/json" },
      body: key === "upload" ? payload : JSON.stringify(payload),
    });
    if (!out) return;
    if (out.ok === false) toast(out.error || "action failed");
    else {
      toast(note || "started");
      markDirty("snapshot");
    }
  } catch (err) {
    toast(String(err.message || err));
  }
}

function bindLoadActions() {
  const btn = (el) => el && el.addEventListener("click", () => {
    const act = el.dataset.load;
    if (act === "hf") {
      const repo = $("m-repo").value.trim();
      const file = $("m-file").value.trim();
      if (repo && file) runLoad("models/download", { repo, file }, "downloading " + file);
    } else if (act === "url") {
      const v = $("m-url").value.trim();
      if (v) runLoad("models/download-url", { url: v }, "downloading " + v);
    } else if (act === "register") {
      const v = $("m-path").value.trim();
      if (v) runLoad("models/register", { path: v }, "registering " + v);
    } else if (act === "convert") {
      const repo = $("m-conv").value.trim();
      const quant = $("m-quant").value;
      if (repo) runLoad("models/convert", { repo, quant }, "converting " + repo);
    } else if (act === "upload") {
      $("m-upload").click();
    }
  });
  for (const el of document.querySelectorAll("button[data-load]")) btn(el);
  const up = $("m-upload");
  up.addEventListener("change", () => {
    const file = up.files && up.files[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    runLoad("upload", fd, "uploading " + file.name);
    up.value = "";
  });
}

function runnerBadge(id) {
  return `<span class="badge">${esc(id)}</span>`;
}

function renderModels() {
  const s = state.snap;
  const rows = $("model-rows");
  if (!s) {
    rows.innerHTML = "";
    return;
  }
  const models = s.models || [];
  const active = (s.worker && s.worker.activeModel) || null;
  rows.innerHTML = "";
  $("lib-count").textContent = models.length + " installed" + (active ? " · loaded: " + active : "");
  $("lib-empty").classList.toggle("hidden", models.length > 0);
  const readOnly = !!s.readOnly;
  for (const m of models) {
    const isActive = !!active && m.id === active;
    const tr = document.createElement("tr");
    if (isActive) tr.className = "row-active";
    tr.innerHTML = `
      <td class="model-id">${esc(m.id)}${isActive ? ' <span class="badge on-badge">worker</span>' : ""}</td>
      <td>${runnerBadge(m.runner)}</td>
      <td>${esc(m.quant || "—")}</td>
      <td>${fmtSize(m.sizeBytes)}</td>
      <td class="model-acts">
        <button class="btn ${isActive ? "ghost" : "primary"} sm" data-launch="${esc(m.id)}" data-runner="${esc(m.runner || "")}">${isActive ? "reload" : "load"}</button>
        ${isActive || readOnly ? "" : `<button class="btn ghost sm del" data-del="${esc(m.id)}" data-runner="${esc(m.runner || "")}">delete</button>`}
      </td>`;
    rows.appendChild(tr);
  }
  for (const b2 of rows.querySelectorAll("button[data-launch]")) {
    b2.addEventListener("click", () => {
      launchWorker(b2.dataset.launch, b2.dataset.runner || null);
    });
  }
  for (const b2 of rows.querySelectorAll("button[data-del]")) {
    b2.addEventListener("click", () => deleteModel(b2));
  }
}

// Deleting weights is irreversible and disk is the scarce resource, so: two
// clicks, one danger header, never the model the worker currently holds loaded.
const modelDel = { id: null, at: 0 };

async function deleteModel(btn) {
  const id = btn.dataset.del;
  const runner = btn.dataset.runner || "llama.cpp";
  if (state.snap && state.snap.worker && state.snap.worker.activeModel === id) {
    toast("that model is the loaded worker — load a different one first");
    return;
  }
  const now = Date.now();
  if (modelDel.id !== id || now - modelDel.at > 4000) {
    modelDel.id = id;
    modelDel.at = now;
    btn.textContent = "sure?";
    setTimeout(() => {
      if (btn.isConnected) btn.textContent = "delete";
    }, 4000);
    return;
  }
  modelDel.id = null;
  try {
    const out = await api("/api/models/delete", {
      method: "POST",
      headers: { "Content-Type": "application/json", "x-confirm-danger": "true" },
      body: JSON.stringify({ model: id, runner }),
    });
    if (!out) return;
    if (out.ok) {
      toast(`deleted ${id}${out.freedBytes ? " · freed " + fmtSize(out.freedBytes) : ""}`);
      refreshAll();
    } else {
      toast(out.error || "delete failed");
    }
  } catch (err) {
    toast(String(err.message || err));
  }
}

async function launchWorker(model, runner) {
  const nCtx = parseInt($("worker-ctx").value, 10) || 8192;
  const nGpuLayers = parseInt($("worker-gpu").value, 10) || 0;
  const errEl = $("worker-err");
  errEl.classList.add("hidden");
  try {
    const out = await api("/api/runner/launch", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ model, runner, nCtx, nGpuLayers }),
    });
    if (!out) return;
    if (out.ok) {
      toast(`worker → ${out.worker || model}`);
      refreshAll("providers");
    } else {
      errEl.textContent = out.error || "launch failed";
      errEl.classList.remove("hidden");
    }
  } catch (err) {
    errEl.textContent = String(err.message || err);
    errEl.classList.remove("hidden");
  }
}

function renderTasks() {
  const s = state.snap;
  const wrap = $("tasks");
  wrap.innerHTML = "";
  if (!s) return;
  const tasks = s.tasks || {};
  const keys = Object.keys(tasks);
  if (!keys.length) {
    wrap.innerHTML = `<span class="task" style="color:var(--faint)">Idle — no downloads in progress</span>`;
    renderTaskPill();
    return;
  }
  for (const key of keys) {
    const t = tasks[key];
    const pct = Math.max(0, Math.min(100, t.pct || 0));
    const cls = t.status === "error" ? "bad" : t.status === "done" ? "warn" : "";
    const el = document.createElement("div");
    el.className = "task";
    el.innerHTML = `
      <div><b>${esc(key)}</b> <span class="task-detail">${esc(t.status || "")}${t.detail ? " · " + esc(t.detail) : ""}</span></div>
      <div class="task-bar"><i class="${cls}" style="width:${pct}%"></i></div>`;
    wrap.appendChild(el);
  }
  renderTaskPill();
}

// A long pull keeps running while the user is on another tab — the header pill
// is the cross-tab reminder, and clicking it lands on the transfers it belongs to.
function renderTaskPill() {
  const el = $("task-pill");
  if (!el) return;
  const tasks = (state.snap && state.snap.tasks) || {};
  const active = Object.entries(tasks).filter(([, t]) => t && !t.done && t.status !== "error");
  if (!active.length) {
    el.classList.add("hidden");
    return;
  }
  const [key, t] = active[0];
  el.classList.remove("hidden");
  el.innerHTML = `<span class="tp-spin"></span><b>${esc(key)}</b><span>${Math.round(t.pct || 0)}%</span>`;
  el.title = active.map(([k, v]) => `${k}: ${v.status || ""} ${Math.round(v.pct || 0)}%`).join("\n");
}

/* ------------------------------------------------------------- runners tab */

function renderRunnerCards() {
  const wrap = $("runner-cards");
  wrap.innerHTML = "";
  const s = state.snap;
  if (!s) return;
  const readOnly = !!s.readOnly;
  for (const r of s.runners || []) {
    const dot = r.running ? "live" : r.detected ? "up" : "down";
    const rows = [
      ["binary", r.binary ? `<code>${esc(r.binary)}</code>` : "not detected"],
      ["endpoint", r.endpoint ? `<code>${esc(r.endpoint)}</code>` : "—"],
      ["models", String(r.modelCount || 0) + " on disk"],
    ];
    if (r.version) rows.push(["version", esc(r.version)]);
    if (r.latencyMs != null) rows.push(["probe", r.latencyMs + " ms round-trip"]);
    if (r.probeError) rows.push(["probe error", `<span class="bad">${esc(r.probeError)}</span>`]);
    if (r.loadedModels && r.loadedModels.length) {
      rows.push(["loaded", r.loadedModels.map((m) => esc(typeof m === "string" ? m : m.name || m.id || "")).join(", ")]);
    }
    const acts = [];
    if (!readOnly) {
      if (r.id === "llama.cpp") {
        if (r.running) acts.push(`<button class="btn ghost sm" data-runner-stop="llama.cpp">stop server</button>`);
        acts.push(`<button class="btn ghost sm" data-log="llama.cpp">log</button>`);
      }
    }
    for (const hint of r.installHint || []) {
      acts.push(`<div class="hint">install: <code>${esc(hint)}</code></div>`);
    }
    const el = document.createElement("div");
    el.className = "runner-card";
    el.innerHTML = `
      <div class="rc-head"><h3><span class="dot ${dot}"></span>${esc(r.name)}</h3><span class="muted">${r.running ? "running" : r.detected ? "detected" : "not detected"}</span></div>
      <div class="rc-body">${rows.map(([k, v]) => `<div class="kv"><span>${k}</span><b>${v}</b></div>`).join("")}</div>
      <div class="rc-actions">${acts.join("")}</div>`;
    wrap.appendChild(el);
  }
  for (const b2 of wrap.querySelectorAll("button[data-runner-stop]")) {
    b2.addEventListener("click", () => stopRunner(b2));
  }
  for (const b2 of wrap.querySelectorAll("button[data-log]")) {
    b2.addEventListener("click", () => openLog(b2.dataset.log));
  }
}

/* ------------------------------------------------------------- server log */

const logDrawer = { timer: null, runner: "llama.cpp" };

async function openLog(runner) {
  logDrawer.runner = runner;
  $("log-drawer").classList.remove("hidden");
  $("ld-title").textContent = runner + " server log";
  await loadLog();
  if (logDrawer.timer) clearInterval(logDrawer.timer);
  logDrawer.timer = setInterval(loadLog, 3000);
}

function closeLog() {
  $("log-drawer").classList.add("hidden");
  if (logDrawer.timer) {
    clearInterval(logDrawer.timer);
    logDrawer.timer = null;
  }
}

async function loadLog() {
  const body = $("ld-body");
  try {
    const out = await api(`/api/runners/log?runner=${encodeURIComponent(logDrawer.runner)}&lines=400`);
    if (!out) return;
    const lines = out.lines || [];
    body.textContent = lines.length
      ? lines.join("\n")
      : out.note || "no log yet — it is written when a worker is launched from here";
    body.scrollTop = body.scrollHeight;
  } catch (err) {
    body.textContent = String(err.message || err);
  }
}

$("ld-close").addEventListener("click", closeLog);
$("ld-refresh").addEventListener("click", loadLog);

/* ------------------------------------------------------------- worker tab */

async function loadConnect() {
  try {
    const out = await api("/api/connect");
    if (!out) return;
    state.connect = out;
    const rows = (out.harnesses || []).map((h) => {
      const cmds = [h.setup, h.run].filter(Boolean);
      return `<div class="connect-row">
        <div class="connect-name">${esc(h.name)}</div>
        <div class="connect-cmds">${cmds
          .map((c) => `<pre class="connect-cmd">${esc(c)}</pre>`)
          .join("")}</div>
        <button class="btn sm ghost" data-copy="${esc(cmds.join("\n"))}">copy</button>
      </div>`;
    });
    $("connect-body").innerHTML = rows.join("");
    for (const b of document.querySelectorAll("#connect-body [data-copy]")) {
      b.addEventListener("click", () => {
        const text = b.dataset.copy || "";
        if (navigator.clipboard) navigator.clipboard.writeText(text);
        toastOnce("connect-copy", "copied");
      });
    }
  } catch (err) {
    toastOnce("connect", "connect: " + String(err.message || err));
  }
}

async function loadWorkerHost() {
  try {
    const out = await api("/api/worker/host");
    if (!out) return;
    state.workerHost = out;
    const sel = $("worker-host-model");
    const models = out.models || [];
    sel.innerHTML = models.length
      ? models.map((m) => `<option value="${esc(m)}"${m === out.current ? " selected" : ""}>${esc(m)}</option>`).join("")
      : `<option value="">no models installed</option>`;
    $("worker-host-label").textContent =
      out.host + " · " + (out.current || "no model") + (out.switchable ? "" : " · fixed host");
    $("worker-host-use").disabled = !out.switchable || !models.length;
    $("worker-host-pull").disabled = !out.switchable;
    $("worker-host-note").textContent = out.switchable
      ? "Switching reloads the worker; nothing else changes. Pull by name if the list is empty."
      : "This host is configured by file; switch it from Config or `outfall init`.";
  } catch (err) {
    toastOnce("worker-host", "worker host: " + String(err.message || err));
  }
}

$("worker-host-use").addEventListener("click", async () => {
  const host = state.workerHost || {};
  const model = $("worker-host-model").value;
  if (!model) return;
  try {
    const out = await api("/api/worker/connect", {
      method: "POST",
      body: JSON.stringify({ baseUrl: host.baseUrl, model }),
    });
    if (out && out.ok === false) throw new Error(out.error || "switch failed");
    toastOnce("worker-host-use", "worker → " + model);
    await loadWorkerHost();
    loadSnapshot(true);
  } catch (err) {
    toastOnce("worker-host-use", "switch failed: " + String(err.message || err));
  }
});

$("worker-host-pull").addEventListener("click", async () => {
  const model = ($("worker-host-pull-input").value || "").trim();
  if (!model) return;
  try {
    await api("/api/worker/pull", { method: "POST", body: JSON.stringify({ model }) });
    toastOnce("worker-host-pull", "pulling " + model + " — this can take a few minutes");
    $("worker-host-pull-input").value = "";
  } catch (err) {
    toastOnce("worker-host-pull", "pull failed: " + String(err.message || err));
  }
});

function renderWorker() {
  const s = state.snap;
  if (!s) return;
  const w = s.worker || {};

  const host = state.workerHost || {};
  const loadBlock = $("worker-load-block");
  if (loadBlock) loadBlock.classList.toggle("hidden", host.host === "ollama");

  const sel = $("worker-model");
  const models = s.models || [];
  const current = new Set([w.activeModel, w.modelPath]);
  sel.innerHTML = "";
  for (const m of models) {
    const opt = document.createElement("option");
    opt.value = m.id;
    opt.textContent = m.id;
    sel.appendChild(opt);
  }
  if (!models.length) {
    const opt = document.createElement("option");
    opt.value = w.modelPath || "";
    opt.textContent = w.modelPath || "no models installed";
    sel.appendChild(opt);
  }
  const preferred = [...current].find((id) => id && models.some((m) => m.id === id));
  if (preferred) sel.value = preferred;
  $("worker-ctx").value = w.nCtx ?? 8192;
  $("worker-gpu").value = w.nGpuLayers ?? -1;
}

function renderWorkerStats() {
  const st = state.status;
  const wrap = $("worker-stats");
  const sw = state.snap && state.snap.worker ? state.snap.worker : null;
  if (!st || !st.worker) {
    wrap.innerHTML = `<div class="kv-grid"><div class="kv"><span>status</span><b>no worker loaded</b></div></div>`;
    return;
  }
  const w = st.worker;
  const ws = wstate(sw);
  let stateRow = sw ? esc(sw.status) : esc(w.status || "—");
  if (sw && !sw.alive) stateRow += " · endpoint unreachable";
  wrap.innerHTML = kvHtml([
    ["state", stateRow],
    ["memory", (w.memoryUsageMb || 0) + " MB"],
    ["context", `${w.contextUsed || 0} / ${w.contextMax || "—"}`],
    ["tokens out", fmtNum(w.totalTokensGenerated)],
    ["avg latency", fmtDur(w.avgLatencyMs)],
    ["model", esc(w.modelId || "—")],
  ]);
}

$("worker-reload").addEventListener("click", () => {
  const model = $("worker-model").value;
  if (model) launchWorker(model, null);
});

$("worker-stop").addEventListener("click", async () => {
  try {
    const out = await api("/api/runner/stop", { method: "POST", body: "{}" });
    if (out && out.note) toast(out.note);
    else toast("runner stopped");
    refreshAll("providers");
  } catch (err) {
    toast(String(err.message || err));
  }
});

$("wc-connect").addEventListener("click", async () => {
  const url = $("wc-url").value.trim();
  const model = $("wc-model").value.trim();
  const key = $("wc-key").value.trim();
  if (!url || !model) {
    toast("endpoint url and model are required");
    return;
  }
  const payload = { baseUrl: url, model };
  if (key) payload.apiKey = key;
  try {
    const out = await api("/api/worker/connect", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!out) return;
    if (out.ok) {
      toast(`worker → ${out.worker || model} via ${url}`);
      refreshAll("providers");
    } else {
      toast(out.error || "connect failed");
    }
  } catch (err) {
    toast(String(err.message || err));
  }
});

/* ------------------------------------------------------------- chat test */

const chat = {
  thread: [],
  msgs: [],
  streaming: false,
  abort: null,
};

// The select is rebuilt from the catalog /v1/models serves to clients, so the
// dashboard can only offer ids the gateway would actually route — and it picks
// up new providers/workers without a page reload.
function renderChatModels() {
  const sel = $("chat-model");
  if (!sel) return;
  const prev = sel.value;
  const entries = [{ id: "router", label: "router (auto — worker first)" }];
  const w = (state.snap && state.snap.worker) || {};
  if (w.activeModel) entries.push({ id: "local", label: "local worker — " + w.activeModel });
  for (const m of state.models || []) {
    if (m.owned_by === "router") continue;
    const isLocal = m.owned_by === "local";
    const value = isLocal ? "local" : m.owned_by + "/" + m.id;
    if (entries.some((e) => e.id === value)) continue;
    entries.push({
      id: value,
      label: (isLocal ? "worker · " : "") + m.id + (isLocal ? "" : " · " + m.owned_by),
    });
  }
  sel.innerHTML = entries
    .map((e) => `<option value="${esc(e.id)}">${esc(e.label)}</option>`)
    .join("");
  sel.value = entries.some((e) => e.id === prev) ? prev : "router";
}

// The badge under each answer. `outfall` comes from the gateway's per-response
// route summary; routeFromEvents is the fallback for older gateways.
function routeHtml(r) {
  if (!r) return "";
  const bits = [];
  const modelName = r.model ? String(r.model).split("/").pop() : "worker";
  if (r.route === "remote") bits.push(`<span class="rchip remote">remote · ${esc(r.provider || "?")}/${esc(modelName)}</span>`);
  else if (r.route === "worker") bits.push(`<span class="rchip worker">worker · ${esc(modelName)}</span>`);
  else if (r.route === "fallback") bits.push(`<span class="rchip fallback">stayed local${r.reason ? " — " + esc(r.reason) : ""}</span>`);
  else if (r.route === "error") bits.push(`<span class="rchip error">failed${r.reason ? " — " + esc(r.reason) : ""}</span>`);
  const p = r.privacy;
  if (p) {
    const gen = Object.entries(p.generalised || {}).map(([k, n]) => `${k}×${n}`).join(", ");
    const hits = (p.hits || []).map((h) => `${h.label || h.kind || "hit"}×${h.count || 1}`).join(", ");
    const what = [gen, hits].filter(Boolean).join(" · ");
    bits.push(`<span class="rchip gate-${esc(p.outcome)}">gate: ${esc(p.outcome)}${what ? " · " + esc(what) : ""}</span>`);
  } else if (r.gated === false) {
    bits.push(`<span class="rchip gate-off">gate bypassed (privacy off)</span>`);
  }
  if (r.cost > 0) bits.push(`<span class="rchip cost">${fmtMoney(r.cost)}</span>`);
  return bits.join("");
}

function routeFromEvents(evs) {
  if (!evs || !evs.length) return null;
  const out = { route: "worker", provider: null, model: null, reason: null, privacy: null, gated: true, cost: 0 };
  for (const ev of evs) {
    const d = ev.data || {};
    if (ev.type === "delegation_sent" && d.provider) {
      out.route = "remote";
      out.provider = d.provider;
      out.model = d.model || "";
    } else if (ev.type === "privacy_sanitized" && !out.privacy) {
      out.privacy = { outcome: d.outcome, hits: d.hits || [], generalised: d.generalised || {} };
    } else if (ev.type === "delegation_result" && typeof d.cost === "number") {
      out.cost += d.cost;
    } else if (ev.type === "fallback" && out.route === "worker") {
      out.route = "fallback";
      out.reason = d.reason || "";
    } else if (ev.type === "error") {
      out.route = "error";
      out.reason = d.error || "";
    }
  }
  return out;
}

function renderChatLog() {
  const box = $("chat-log");
  box.innerHTML = "";
  if (!chat.msgs.length) {
    const empty = document.createElement("div");
    empty.className = "chat-empty";
    empty.textContent = "No messages yet. Send a request — each answer shows the route it took.";
    box.appendChild(empty);
    return;
  }
  for (const m of chat.msgs) {
    const el = document.createElement("div");
    el.className = "msg " + (m.role === "user" ? "user" : "asst");
    if (chat.streaming && m === chat.msgs[chat.msgs.length - 1] && m.role === "assistant") {
      el.classList.add("streaming");
    }
    const body = document.createElement("div");
    body.className = "msg-body";
    body.textContent = m.content;
    el.appendChild(body);
    if (m.meta) {
      const meta = document.createElement("div");
      meta.className = "msg-meta";
      meta.textContent = m.meta;
      el.appendChild(meta);
    }
    if (m.route) {
      const line = document.createElement("div");
      line.className = "msg-route";
      line.innerHTML = routeHtml(m.route);
      el.appendChild(line);
    }
    box.appendChild(el);
  }
  box.scrollTop = box.scrollHeight;
}

function renderChatSendBtn() {
  const send = $("chat-send");
  send.textContent = chat.streaming ? "stop" : "send";
  send.classList.toggle("danger", chat.streaming);
  send.classList.toggle("primary", !chat.streaming);
}

async function sendChat() {
  if (chat.streaming) {
    if (chat.abort) chat.abort.abort();
    return;
  }
  const input = $("chat-input");
  const text = input.value.trim();
  if (!text) return;
  const model = $("chat-model").value || "router";
  input.value = "";
  chat.thread.push({ role: "user", content: text });
  chat.msgs.push({ role: "user", content: text, meta: null });
  chat.msgs.push({ role: "asst", content: "", meta: "thinking…" });
  renderChatLog();
  chat.streaming = true;
  renderChatSendBtn();
  const box = $("chat-log");
  const bodyEl = box.lastElementChild.querySelector(".msg-body");
  const metaEl = box.lastElementChild.querySelector(".msg-meta");
  const t0 = performance.now();
  const ab = new AbortController();
  chat.abort = ab;
  // Correlate this request with the events it emits; the final chunk's
  // `outfall` is authoritative when present, this window is the fallback.
  const evWindow = [];
  chat.evWindow = evWindow;
  let outfall = null;
  let answer = "";
  try {
    const res = await fetch("/v1/chat/completions", {
      method: "POST",
      headers: {
        "Authorization": "Bearer " + state.token,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ model, messages: chat.thread, stream: true }),
      signal: ab.signal,
    });
    if (res.status === 401) {
      showTokenModal("token rejected — try again");
      throw new Error("auth");
    }
    if (!res.ok) {
      let msg = res.status + " " + res.statusText;
      try {
        const b2 = await res.json();
        msg = (b2.error && b2.error.message) || msg;
      } catch (_) { /* keep status text */ }
      throw new Error(msg);
    }
    const reader = res.body.getReader();
    const dec = new TextDecoder();
    let buf = "";
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      buf += dec.decode(value, { stream: true });
      let nl;
      while ((nl = buf.indexOf("\n")) >= 0) {
        const line = buf.slice(0, nl).trim();
        buf = buf.slice(nl + 1);
        if (!line.startsWith("data:")) continue;
        const payload = line.slice(5).trim();
        if (!payload || payload === "[DONE]") continue;
        let obj;
        try {
          obj = JSON.parse(payload);
        } catch (_) { continue; }
        if (obj.error) {
          const msg = "error: " + (obj.error.message || "server error");
          answer += "\n[" + msg + "]";
          chat.msgs[chat.msgs.length - 1].meta = msg;
          break;
        }
        const delta = ((obj.choices || [])[0] || {}).delta;
        if (delta && typeof delta.content === "string") answer += delta.content;
        chat.msgs[chat.msgs.length - 1].content = answer;
        if (bodyEl) bodyEl.textContent = answer;
        if (metaEl) metaEl.textContent = "streaming…";
        box.scrollTop = box.scrollHeight;
        if (obj.outfall) outfall = obj.outfall;
        if (obj.usage) {
          const u = obj.usage;
          const ms = Math.round(performance.now() - t0);
          let meta = model + " · " + ms + "ms";
          if (u.total_tokens != null) meta += " · " + u.total_tokens + " tok";
          if (u.prompt_tokens != null) meta += " (" + u.prompt_tokens + " in / " + (u.completion_tokens || 0) + " out)";
          chat.msgs[chat.msgs.length - 1].meta = meta;
          if (metaEl) metaEl.textContent = meta;
        }
      }
    }
    if (ab.signal.aborted) {
      chat.msgs[chat.msgs.length - 1].meta = "stopped by you";
    } else if (!String(chat.msgs[chat.msgs.length - 1].meta || "").startsWith(model)) {
      chat.msgs[chat.msgs.length - 1].meta = model + " · " + Math.round(performance.now() - t0) + "ms";
    }
    chat.msgs[chat.msgs.length - 1].content = answer;
    chat.msgs[chat.msgs.length - 1].route = outfall || routeFromEvents(evWindow);
    chat.thread.push({ role: "assistant", content: answer });
    renderChatLog();
  } catch (err) {
    if (err && err.name === "AbortError") {
      chat.msgs[chat.msgs.length - 1].meta = "stopped by you";
    } else {
      const msg = err && err.message ? err.message : String(err);
      answer += "\n[" + msg + "]";
      chat.msgs[chat.msgs.length - 1].meta = "error";
      chat.msgs[chat.msgs.length - 1].content = answer;
    }
    chat.thread.push({ role: "assistant", content: answer });
    renderChatLog();
  } finally {
    chat.streaming = false;
    chat.abort = null;
    chat.evWindow = null;
    renderChatSendBtn();
  }
}

$("chat-send").addEventListener("click", sendChat);
$("chat-input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    sendChat();
  }
});
$("chat-clear").addEventListener("click", () => {
  if (chat.abort) chat.abort.abort();
  chat.thread = [];
  chat.msgs = [];
  renderChatLog();
  renderChatSendBtn();
});
$("chat-input").addEventListener("input", () => {
  const el = $("chat-input");
  el.style.height = "auto";
  el.style.height = Math.min(el.scrollHeight, 160) + "px";
});

/* ------------------------------------------------------------- events console */

const EV_LABEL = {
  ask_sent: "ask", ask_result: "ask done", ask_rejected: "ask rej",
  knowledge_hit: "knowledge", delegation_sent: "delegate", delegation_result: "remote",
  privacy_sanitized: "privacy", tool_args_rehydrated: "tools",
  fallback: "fallback", quota_skip: "quota", budget_skip: "budget",
  brief_incomplete: "brief",
  cost_update: "cost", error: "error", text: "worker",
};

function evFilter(t) {
  if (state.evFilter === "all") return true;
  const map = { ask: ["ask_sent", "ask_result", "ask_rejected", "knowledge_hit"] };
  for (const [f, types] of Object.entries(map)) if (f === state.evFilter && types.includes(t)) return true;
  if (state.evFilter === "delegate" && (t === "delegation_sent" || t === "delegation_result" || t === "fallback" || t === "budget_skip" || t === "brief_incomplete")) return true;
  if (state.evFilter === "privacy" && (t === "privacy_sanitized" || t === "quota_skip" || t === "tool_args_rehydrated")) return true;
  if (state.evFilter === "error" && t === "error") return true;
  return false;
}

function evText(t, d) {
  switch (t) {
    case "ask_sent": return `ASK → <b>${esc(d.goal)}</b> via ${esc(d.provider)}/${esc(d.model)}`;
    case "ask_result": {
      if (d.cache) return "served from session cache";
      if (d.fromKnowledge) return `knowledge note → <b>${esc(d.goal)}</b>`;
      return `teacher answered <b>${esc(d.goal)}</b> (${d.instructionChars} chars)`;
    }
    case "ask_rejected": return `<b>${esc(d.goal || "ask")}</b> rejected: ${esc(d.reason || "")}`;
    case "knowledge_hit": return `note <b>${esc(d.signature)}</b> (uses ${d.uses})`;
    case "delegation_sent": return esc(d.reason || "delegated");
    case "delegation_result": return `${esc(d.summary || "done")}${d.success ? "" : " — FAILED"}`;
    case "privacy_sanitized": {
      const gen = Object.entries(d.generalised || {}).map(([k, n]) => `${k}×${n}`).join(", ");
      const hits = (d.hits || []).map((h) => `${h.label || h.kind || "hit"}×${h.count || 1}`).join(", ");
      const what = [gen, hits].filter(Boolean).join(" + ");
      return `outcome ${esc(d.outcome)}${what ? " · " + esc(what) : ""}`;
    }
    case "fallback": return `fell back ${esc(d.from)} → <b>${esc(d.to)}</b> (${esc(d.reason || "")})`;
    case "tool_args_rehydrated": {
      const restored = (d.rehydrated || []).map((x) => x.path).join(", ");
      const held = (d.withheld || []).map((x) => x.path).join(", ");
      return `tool args ${esc(d.mode || "always")}${restored ? " · restored " + esc(restored) : ""}${held ? " · withheld " + esc(held) : ""}`;
    }
    case "quota_skip": return `provider ${esc(d.provider)} quota exhausted (${d.percentUsed}%)`;
    case "brief_incomplete": {
      const what = d.phrase ? `brief refers to <b>${esc(d.phrase)}</b>` : "brief points outward";
      if (d.action === "attached") {
        const cut = d.omittedChars ? `, ${d.omittedChars} omitted` : "";
        return `${what} — attached ${d.attachedChars || 0} chars of material${cut}`;
      }
      return `${what} — worker asked to rewrite it`;
    }
    case "error": return esc(d.error || "error");
    case "text": return esc((d.text || "").slice(0, 220));
    default: return esc(JSON.stringify(d || {}).slice(0, 200));
  }
}

function evRow(ev) {
  const el = document.createElement("div");
  el.className = "ev k-" + ev.type;
  const d = ev.data || {};
  el.innerHTML =
    `<span class="t">${esc(fmtTime(ev.timestamp))}</span>` +
    `<span class="k">${esc(EV_LABEL[ev.type] || ev.type)}</span>` +
    `<span class="d">${evText(ev.type, d)}</span>`;
  return el;
}

// Re-renders the console from state. It must NOT push back into state.events —
// the old version called pushEvent() while iterating, so every filter change
// duplicated the whole log.
function renderConsole() {
  const box = $("console");
  box.innerHTML = "";
  const visible = state.events.filter((ev) => evFilter(ev.type));
  if (!visible.length) {
    box.innerHTML = state.events.length
      ? `<div class="empty">Nothing matches this filter — <button class="btn ghost sm" id="ev-reset">show all ${state.events.length}</button></div>`
      : `<div class="empty">Waiting for traffic. Chat or hit the API — events show up here.</div>`;
    const reset = $("ev-reset");
    if (reset) reset.addEventListener("click", () => setEvFilter("all"));
    return;
  }
  for (const ev of visible) box.appendChild(evRow(ev));
  box.scrollTop = box.scrollHeight;
}

function pushEvent(ev) {
  state.events.push(ev);
  if (state.events.length > 250) state.events.shift();
  if (state.tab !== "events" && evFilter(ev.type)) {
    state.evBadge += 1;
    renderEventsTabBadge();
  }
  if (state.tab !== "events" || !evFilter(ev.type) || state.evPaused) return;
  const box = $("console");
  const emptyState = box.querySelector(".empty");
  if (emptyState) emptyState.remove();
  box.appendChild(evRow(ev));
  while (box.childElementCount > 240) box.removeChild(box.firstChild);
  if (!state.pinnedEv) box.scrollTop = box.scrollHeight;
}

let eventsConnecting = false;
async function connectEvents() {
  if (eventsConnecting) return;
  eventsConnecting = true;
  const headers = {};
  if (state.token) headers["Authorization"] = "Bearer " + state.token;
  let reconnect = true;
  try {
    const res = await fetch("/api/events", { headers });
    if (res.status === 401) {
      showTokenModal("token rejected — try again");
      reconnect = false;
    } else if (!res.ok || !res.body) {
      throw new Error("events " + res.status);
    } else {
      const reader = res.body.getReader();
      const dec = new TextDecoder();
      let buf = "";
      while (true) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        const parts = buf.split("\n\n");
        buf = parts.pop() || "";
        for (const block of parts) {
          const line = block.split("\n").find((l) => l.startsWith("data: "));
          if (!line) continue;
          try {
            const item = JSON.parse(line.slice(6));
            if (item.kind === "event" && item.event) handleEvent(item.event);
          } catch (_) { /* skip malformed frames */ }
        }
      }
    }
  } catch (_) { /* reconnect below */ }
  eventsConnecting = false;
  if (reconnect) setTimeout(connectEvents, 2000);
}
$("console").addEventListener("wheel", () => {
  const box = $("console");
  state.pinnedEv = box.scrollTop + box.clientHeight < box.scrollHeight - 60;
});

function setEvFilter(f) {
  state.evFilter = f;
  for (const c of document.querySelectorAll("#ev-filters .chip")) c.classList.toggle("on", c.dataset.f === f);
  renderConsole();
}

for (const chip of document.querySelectorAll("#ev-filters .chip")) {
  chip.addEventListener("click", () => setEvFilter(chip.dataset.f));
}

$("ev-pause").addEventListener("click", () => {
  state.evPaused = !state.evPaused;
  $("ev-pause").textContent = state.evPaused ? "resume" : "pause";
  $("ev-pause").classList.toggle("on", state.evPaused);
  if (!state.evPaused) renderConsole();
});
$("ev-clear").addEventListener("click", () => {
  state.events = [];
  renderConsole();
});

/* ------------------------------------------------------------- audit */

async function loadAudit() {
  try {
    const params = new URLSearchParams({ limit: "300" });
    if (state.auditOutcome) params.set("outcome", state.auditOutcome);
    if (state.auditQ) params.set("q", state.auditQ);
    const out = await api("/api/audit?" + params.toString());
    if (!out) return;
    state.audit = out.entries || out || [];
    state.auditAt = Date.now();
    renderAudit();
  } catch (err) {
    toastOnce("audit", "audit: " + String(err.message || err));
  }
}

function outcomeClass(o) {
  if (o === "blocked") return "outcome-blocked";
  if (o === "redacted" || o === "rewritten") return "outcome-redacted";
  if (o === "generalised") return "outcome-generalised";
  if (o === "ask") return "outcome-ask";
  if (o === "pass") return "outcome-clean";
  return "outcome-none";
}

function renderAudit() {
  const rows = $("audit-rows");
  const entries = state.audit;
  rows.innerHTML = "";
  const count = entries.length === 1 ? "1 entry" : entries.length + " entries";
  $("audit-count").textContent = count + (state.auditAt ? " · updated " + fmtAgo(state.auditAt) : "");
  $("audit-empty").classList.toggle("hidden", entries.length > 0);
  for (const e of entries) {
    const hits = (e.hits || []).map((h) => h.kind || h.label || "hit").join(", ");
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td class="model-id" style="white-space:nowrap">${esc(fmtDateTime(e.timestamp))}</td>
      <td>${esc(e.kind || "privacy")}</td>
      <td class="model-id">${esc(e.taskId || "—")}</td>
      <td>${esc(e.targetProvider || "—")}<span style="color:var(--faint)">/${esc(e.targetModel || "?")}</span></td>
      <td><span class="outcome ${outcomeClass(e.outcome)}">${esc(e.outcome || "—")}</span></td>
      <td>${hits ? `<span class="badge">${esc(hits)}</span>` : "—"}</td>
      <td style="white-space:nowrap">${e.messagesIn || 0} in / ${e.messagesOut || 0} out · ${fmtSize(e.charsIn || 0)} → ${fmtSize(e.charsOut || 0)}</td>`;
    rows.appendChild(tr);
  }
}

for (const chip of document.querySelectorAll("#audit-outcomes .chip")) {
  chip.addEventListener("click", () => {
    for (const c of document.querySelectorAll("#audit-outcomes .chip")) c.classList.remove("on");
    chip.classList.add("on");
    state.auditOutcome = chip.dataset.o || "";
    loadAudit();
  });
}

let auditQTimer = null;
$("audit-q").addEventListener("input", () => {
  clearTimeout(auditQTimer);
  auditQTimer = setTimeout(() => {
    state.auditQ = $("audit-q").value.trim();
    loadAudit();
  }, 300);
});

/* ------------------------------------------------------------ decisions */

async function loadDecisions() {
  try {
    const out = await api("/api/decisions?limit=200");
    if (!out) return;
    state.decisions = out.records || [];
    state.decisionsSummary = out.summary || null;
    state.decisionsPath = out.path || null;
    state.decisionsAt = Date.now();
    renderDecisions();
  } catch (err) {
    toastOnce("decisions", "decisions: " + String(err.message || err));
  }
}

function renderDecisions() {
  const rows = $("decisions-rows");
  const records = state.decisions;
  const s = state.decisionsSummary || {};
  rows.innerHTML = "";
  $("decisions-count").textContent =
    records.length + " records" + (state.decisionsAt ? " · updated " + fmtAgo(state.decisionsAt) : "");
  const modes = s.byMode || {};
  $("decisions-summary").textContent =
    (modes.answer || 0) + " answer · " + (modes.help || 0) + " help · " + (modes.delegate || 0) +
    " delegate · avg complexity " + (typeof s.avgComplexity === "number" ? s.avgComplexity.toFixed(2) : "—") +
    " · " + (s.lessonCandidates || 0) + " lesson candidates";
  $("decisions-empty").classList.toggle("hidden", records.length > 0);
  for (const r of records) {
    const inferred = (r.selfAssessment || {}).inferred || {};
    const declared = (r.selfAssessment || {}).declared;
    const d = r.decision || {};
    const o = r.outcome || {};
    const x = r.crossing || {};
    const lesson = r.lesson || {};
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td class="model-id" style="white-space:nowrap">${esc(fmtDateTime(r.ts))}</td>
      <td>${esc((r.turn || {}).kind || "?")}${(r.turn || {}).tools ? " · " + (r.turn || {}).tools + " tools" : ""}</td>
      <td style="white-space:nowrap">${typeof inferred.score === "number" ? inferred.score.toFixed(2) : "—"}${declared ? " · declared" : ""}</td>
      <td class="model-id">${esc((inferred.signals || []).join(", ") || "—")}</td>
      <td><span class="badge">${esc(d.mode || "?")}</span></td>
      <td>${esc(d.reason || "—")}</td>
      <td>${esc(o.kind || "—")}${o.recovered ? " · after failure" : ""}${o.latencyMs != null ? " · " + o.latencyMs + " ms" : ""}</td>
      <td style="white-space:nowrap">${x.tier ? esc(x.tier) + " · " + (x.chars || 0) + " chars · " + pct(x.keptFraction) : "—"}</td>
      <td>${lesson.candidate ? '<span class="badge">' + esc(lesson.state || "candidate") + "</span>" : "—"}</td>`;
    rows.appendChild(tr);
  }
}

$("decisions-refresh").addEventListener("click", loadDecisions);

/* ------------------------------------------------------------- crossings */

/* ------------------------------------------------------------- usage tab */

async function loadUsage() {
  try {
    const out = await api("/api/usage?days=14");
    if (!out) return;
    state.usage = out;
    renderUsage();
  } catch (err) {
    toastOnce("usage", "usage: " + String(err.message || err));
  }
}

function fmtMoney(v) {
  if (typeof v !== "number") return "—";
  if (v && Math.abs(v) < 1) return "$" + v.toFixed(4);
  return "$" + v.toFixed(2);
}

function renderUsage() {
  const u = state.usage || {};
  const t = u.totals || {};
  const providers = Object.entries(u.providers || {});
  // KPIs read like the overview's: one row, the four numbers a person asks first.
  $("usage-kpis").innerHTML = `
    <div class="kpi"><span class="k">Requests</span><span class="v">${fmtNum(t.requests ?? 0)}</span><span class="s">${fmtNum(t.workerCalls ?? 0)} local · ${fmtNum(t.remoteCalls ?? 0)} remote</span></div>
    <div class="kpi"><span class="k">Tokens</span><span class="v">${fmtNum((t.workerTokensIn ?? 0) + (t.workerTokensOut ?? 0) + (t.remoteTokensIn ?? 0) + (t.remoteTokensOut ?? 0))}</span><span class="s">in/out across both tiers</span></div>
    <div class="kpi"><span class="k">Remote cost</span><span class="v">${esc(fmtMoney(t.remoteCost ?? 0))}</span><span class="s">local turns are free by design</span></div>
    <div class="kpi"><span class="k">Errors</span><span class="v">${fmtNum(t.errors ?? 0)}</span><span class="s">failed turns in the log</span></div>`;
  $("usage-summary").textContent =
    u.path && u.path !== "null.requests.jsonl" ? "log: " + esc(u.path) : "no request log configured";
  $("usage-count").textContent = providers.length + " provider" + (providers.length === 1 ? "" : "s");
  $("usage-empty").classList.toggle("hidden", providers.length > 0);
  const rows = $("usage-rows");
  rows.innerHTML = "";
  for (const [name, p] of providers) {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td class="model-id">${esc(name)}</td>
      <td>${fmtNum(p.calls ?? 0)}</td>
      <td>${(p.failed ?? 0) > 0 ? `<span class="badge">${fmtNum(p.failed)}</span>` : "—"}</td>
      <td>${fmtNum(p.tokensIn ?? 0)}</td>
      <td>${fmtNum(p.tokensOut ?? 0)}</td>
      <td>${esc(fmtMoney(p.cost ?? 0))}</td>`;
    rows.appendChild(tr);
  }
  const trend = u.trend || [];
  $("usage-days").textContent = "last 14 days of the log";
  $("usage-trend-empty").classList.toggle("hidden", trend.length > 0);
  const tbody = $("usage-trend-rows");
  tbody.innerHTML = "";
  for (const point of [...trend].reverse()) {
    const tr = document.createElement("tr");
    const width = Math.max((point.share ?? 0) * 100, point.tokens ? 2 : 0);
    tr.innerHTML = `
      <td class="model-id" style="white-space:nowrap">${esc(point.day || "—")}</td>
      <td>${fmtNum(point.calls ?? 0)}</td>
      <td style="white-space:nowrap">${fmtNum(point.tokens ?? 0)}</td>
      <td style="width:42%">
        <span class="trend-bar" style="width:${width.toFixed(1)}%"></span>
      </td>`;
    tbody.appendChild(tr);
  }
}

$("usage-refresh").addEventListener("click", loadUsage);

async function loadCrossings() {
  try {
    const out = await api("/api/crossings?limit=200");
    if (!out) return;
    state.crossings = out.records || [];
    state.crossingsSummary = out.summary || null;
    state.crossingsAt = Date.now();
    renderCrossings();
  } catch (err) {
    toastOnce("crossings", "crossings: " + String(err.message || err));
  }
}

function pct(v) {
  return typeof v === "number" ? (v * 100).toFixed(1) + "%" : "—";
}

function renderCrossings() {
  const rows = $("crossings-rows");
  const records = state.crossings;
  const s = state.crossingsSummary || {};
  rows.innerHTML = "";
  $("crossings-count").textContent =
    records.length + " records" + (state.crossingsAt ? " · updated " + fmtAgo(state.crossingsAt) : "");
  $("crossings-summary").textContent =
    (s.crossings || 0) + " crossed · " + (s.failed || 0) + " failed · " +
    (s.payloadChars || 0).toLocaleString() + " of " + (s.taskChars || 0).toLocaleString() + " chars sent";
  $("crossings-empty").classList.toggle("hidden", records.length > 0);
  for (const r of records) {
    const tr = document.createElement("tr");
    const cost = typeof r.costCrossed === "number"
      ? "$" + r.costCrossed.toFixed(6) + " vs $" + Number(r.costFull || 0).toFixed(6)
      : "—";
    tr.innerHTML = `
      <td class="model-id" style="white-space:nowrap">${esc(fmtDateTime(r.timestamp))}</td>
      <td><span class="badge">${esc(r.event || "?")}</span></td>
      <td class="model-id">${esc(r.taskId || "—")}</td>
      <td>${esc(r.provider || "—")}<span style="color:var(--faint)">/${esc(r.model || "?")}</span></td>
      <td>${esc(pct(r.keptFraction))}</td>
      <td style="white-space:nowrap">${r.crossedChars || 0} / ${r.payloadChars || 0}</td>
      <td style="white-space:nowrap">${r.tokensCrossed || 0} vs ${r.tokensFull || 0}</td>
      <td style="white-space:nowrap">${esc(cost)}</td>
      <td>${r.ok === true ? "ok" : r.ok === false ? "failed" : "—"}${r.latencyMs != null ? " · " + r.latencyMs + " ms" : ""}</td>`;
    if (r.payload) {
      tr.style.cursor = "pointer";
      tr.addEventListener("click", () => {
        const box = $("crossings-detail");
        box.textContent = r.payload.map((m) => `[${m.role}]\n${m.content || ""}`).join("\n\n");
        box.classList.remove("hidden");
      });
    }
    rows.appendChild(tr);
  }
}

$("crossings-refresh").addEventListener("click", loadCrossings);

/* ------------------------------------------------------------- config */

async function loadConfig() {
  try {
    const cfg = await api("/api/config");
    if (!cfg) return;
    state.cfg = cfg;
    state.cfgPending = null;
    $("cfg-err").classList.add("hidden");
    $("cfg-danger").classList.add("hidden");
    if (!state.cfgEditDirty) {
      $("cfg-edit").value = JSON.stringify(cfg, null, 2);
    }
    renderPolicy(cfg);
    const ro = state.snap ? state.snap.readOnly : false;
    $("cfg-status").textContent = ro ? "read-only gateway — apply disabled" : "loaded from disk · keys are masked";
  } catch (err) {
    toast(String(err.message || err));
  }
}

function renderPolicy(cfg) {
  const wrap = $("cfg-policy");
  const items = [];
  const p = cfg.privacy || {};
  items.push(["privacy", p.enabled ? `<span class="plug">on · ${esc(p.mode || "redact")}</span>${p.blockOnCritical ? " · hard-block critical" : ""}` : `<span class="plug">off</span>`]);
  const d = cfg.delegation || {};
  items.push(["delegation", `${(d.targets || []).length} targets · ${(d.fallback || []).length} fallbacks`]);
  items.push(["legacy mode", cfg.legacyDelegation ? `<span class="plug">DELEGATE</span>` : `<span class="plug">ASK</span>`]);
  const l = cfg.local || {};
  items.push(["worker", `${esc(l.provider || "—")} · ${esc(l.modelPath || "—")}${l.apiKeySet ? " · key set" : ""}`]);
  items.push(["remotes", `${(cfg.providers || []).filter((x) => x.enabled).length} enabled / ${(cfg.providers || []).length}`]);
  if (cfg.teacher && cfg.teacher.model) items.push(["teacher", esc(cfg.teacher.model)]);
  items.push(["audit log", p.auditLogPath ? `<code style="font-size:10.5px">${esc(p.auditLogPath)}</code>` : "off"]);
  wrap.innerHTML = `<div class="policy-list">${items
    .map(([k, v]) => `<div class="row"><span class="lbl">${k}</span><span class="val">${v}</span></div>`)
    .join("")}</div>`;
}

$("cfg-edit").addEventListener("input", () => {
  state.cfgEditDirty = true;
  $("cfg-danger").classList.add("hidden");
  $("cfg-err").classList.add("hidden");
  state.cfgPending = null;
});

async function applyConfig(confirm) {
  let patch;
  try {
    patch = JSON.parse($("cfg-edit").value);
  } catch (err) {
    $("cfg-err").textContent = "invalid JSON: " + err.message;
    $("cfg-err").classList.remove("hidden");
    return;
  }
  const headers = { "Content-Type": "application/json" };
  if (confirm) headers["X-Confirm-Danger"] = "true";
  try {
    const out = await api("/api/config", { method: "POST", headers, body: JSON.stringify(patch) });
    if (!out) return;
    toast("config applied");
    state.cfgEditDirty = false;
    $("cfg-edit").value = JSON.stringify(out, null, 2);
    $("cfg-danger").classList.add("hidden");
    $("cfg-err").classList.add("hidden");
    state.cfg = out;
    renderPolicy(out);
    state.snap = state.snap || {};
    state.snap.readOnly = (out && (out.readOnly || false)) || (state.snap.readOnly || false);
    refreshAll("providers", "config");
  } catch (err) {
    if (err.status === 409 && err.body && err.body.error && err.body.error.dangerous_changes) {
      state.cfgPending = patch;
      const list = $("cfg-danger-list");
      list.innerHTML = err.body.error.dangerous_changes.map((x) => `<li>${esc(x)}</li>`).join("");
      $("cfg-danger").classList.remove("hidden");
      return;
    }
    $("cfg-err").textContent = String(err.message || err);
    $("cfg-err").classList.remove("hidden");
  }
}

$("cfg-apply").addEventListener("click", () => applyConfig(false));
$("cfg-confirm").addEventListener("click", () => applyConfig(true));
$("cfg-reload").addEventListener("click", () => {
  $("cfg-edit").value = state.cfg ? JSON.stringify(state.cfg, null, 2) : "{}";
  state.cfgEditDirty = false;
  loadConfig();
});
$("lib-refresh").addEventListener("click", () => refreshAll());
$("task-pill").addEventListener("click", () => switchTab("models"));

/* ------------------------------------------------------------- first-run setup wizard */

const wiz = {
  open: false,
  step: 1,
  provider: null, // "llama.cpp" | "unsloth"
  model: null, // catalog entry ({id,size,..}) or {local:true, id, runner}
  busy: false,
  pollTimer: null,
};

function wizCatalogKey(p) {
  if (p === "unsloth") return "unsloth";
  return "gguf";
}

async function loadSetup() {
  try {
    const s = await api("/api/setup");
    if (!s) return;
    state.setup = s;
  } catch (err) {
    toast(String(err.message || err));
  }
}

function sleep(ms) {
  return new Promise((r) => setTimeout(r, ms));
}

async function waitForTask(key, statusEl) {
  const deadline = Date.now() + 30 * 60 * 1000;
  while (Date.now() < deadline) {
    await sleep(1200);
    if (state.quitted) return true;
    let snap;
    try {
      snap = await api("/api/runners");
    } catch (err) {
      toast(String(err.message || err));
      return false;
    }
    if (!snap) return true;
    state.snap = snap;
    const t = (snap.tasks || {})[key];
    if (statusEl) {
      if (t) {
        statusEl.innerHTML = `<div class="task"><div style="display:flex;justify-content:space-between"><span>${esc(t.status || "")}</span><span>${t.pct || 0}%</span></div><div class="task-bar"><i class="${t.status === "error" ? "bad" : ""}" style="width:${Math.max(2, t.pct || 0)}%"></i></div></div>`;
      } else {
        statusEl.innerHTML = `<div class="sw-progress-line">done</div>`;
      }
    }
    if (t && t.status === "error") {
      toast(t.detail || "that step failed");
      return false;
    }
    if (!t || t.done) return true;
  }
  toast("that step timed out");
  return false;
}

function wizPickModel(m) {
  wiz.model = m;
  renderWiz();
}

function wizInstallProvider(p) {
  wiz.provider = p;
  wiz.model = null;
  renderWiz();
}

function wizOpen() {
  wiz.open = true;
  wiz.step = 1;
  wiz.provider = null;
  wiz.model = null;
  loadSetup().then(renderWiz);
}

function wizClose() {
  wiz.open = false;
  wiz.step = 1;
  wiz.provider = null;
  wiz.model = null;
  $("setup-wizard").classList.add("hidden");
  refreshAll("providers");
}

async function wizSkip() {
  try {
    await api("/api/setup/complete", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ skipped: true }),
    });
    toast("setup skipped — the command center is fully unlocked");
    wizClose();
  } catch (err) {
    toast(String(err.message || err));
  }
}

function wizTaskStatus(p) {
  const t = state.snap && state.snap.tasks ? state.snap.tasks["setup::" + p] : null;
  return t || null;
}

function renderWiz() {
  const el = $("setup-wizard");
  if (!wiz.open) {
    el.classList.add("hidden");
    return;
  }
  el.classList.remove("hidden");
  const body = $("sw-body");
  $("sw-back").classList.toggle("hidden", wiz.step === 1);
  $("sw-back").classList.toggle("disabled", wiz.busy);
  $("sw-back").disabled = wiz.busy;
  $("sw-next").classList.toggle("hidden", wiz.step !== 2);
  $("sw-next").textContent = wiz.model ? "finish →" : "pick a model first";
  if (wiz.step === 1) {
    $("sw-step-label").textContent = "1 of 3 — pick a local runner";
    $("sw-bar-fill").style.width = "33%";
    body.innerHTML = renderWizRunners();
    const cards = body.querySelectorAll(".sw-provider[data-id]");
    for (const c of cards) {
      c.addEventListener("click", () => {
        const p = state.setup.providers.find((x) => x.id === c.dataset.id);
        wizPickProvider(p);
      });
    }
    for (const b of body.querySelectorAll("button[data-install]")) {
      b.addEventListener("click", async (e) => {
        e.stopPropagation();
        if (wiz.busy) return;
        const id = b.dataset.install;
        wiz.busy = true;
        renderWiz();
        try {
          const out = await api("/api/setup/install", {
            method: "POST",
            headers: { "Content-Type": "application/json", "x-confirm-danger": "true" },
            body: JSON.stringify({ provider: id }),
          });
          if (!out) {
            wiz.busy = false;
            renderWiz();
            return;
          }
          const statusEl = $("sw-body").querySelector(`.sw-provider[data-id="${id}"] .sw-install-status`);
          const ok = await waitForTask("setup::" + id, statusEl);
          wiz.busy = false;
          if (ok) {
            await loadSetup();
            toast(id + " is ready");
          }
          renderWiz();
        } catch (err) {
          wiz.busy = false;
          toast(String(err.message || err));
          renderWiz();
        }
      });
    }
    return;
  }
  if (wiz.step === 2) {
    $("sw-step-label").textContent = "2 of 3 — pick a model";
    $("sw-bar-fill").style.width = "66%";
    body.innerHTML = renderWizModels();
    const rows = body.querySelectorAll(".sw-model[data-model]");
    for (const row of rows) {
      row.addEventListener("click", () => {
        if (wiz.busy) return;
        const m = JSON.parse(row.dataset.model);
        wizPickModel(m);
      });
    }
    const search = $("sw-model-search");
    if (search) {
      search.addEventListener("input", () => {
        const q = search.value.trim().toLowerCase();
        for (const row of body.querySelectorAll(".sw-model")) {
          const label = (row.dataset.label || "").toLowerCase();
          row.style.display = label.includes(q) ? "" : "none";
        }
      });
    }
    return;
  }
  $("sw-step-label").textContent = "3 of 3 — start the worker";
  $("sw-bar-fill").style.width = "100%";
  body.innerHTML = renderWizRun();
  const go = $("sw-run");
  if (go) go.addEventListener("click", wizExecute);
}

function wizPickProvider(p, force) {
  if (!p || p.id === wiz.provider) return;
  wiz.provider = p.id;
  wiz.model = null;
  if (!force && !p.installed) return;
  wiz.step = 2;
  renderWiz();
}

function renderWizRunners() {
  const prov = state.setup ? state.setup.providers || [] : [];
  const readOnly = state.setup ? state.setup.readOnly : false;
  if (!prov.length) {
    return `<div class="empty">no runner information — check the gateway token</div>`;
  }
  const html = prov.map((p) => {
    const t = wizTaskStatus(p.id);
    const installing = t && !t.done && t.status !== "error";
    const status =
      p.running ? `<span class="dot live" style="display:inline-block;vertical-align:middle;margin-right:6px"></span>running` :
      p.installed ? "installed" : "not detected";
    const sel = wiz.provider === p.id ? " sel" : "";
    const statusHtml = installing
      ? `<div class="sw-install-status"><div class="task"><div style="display:flex;justify-content:space-between"><span>${esc(t.status || "installing")}…</span><span>${t.pct || 0}%</span></div><div class="task-bar"><i style="width:${Math.max(2, t.pct || 0)}%"></i></div></div></div>`
      : `<div class="sw-install-status"></div>`;
    const btns = [];
    if (!installing) {
      if (p.installed) {
        btns.push(`<button class="btn primary sm" data-choose="${esc(p.id)}">use this runner</button>`);
      } else if (!readOnly) {
        btns.push(`<button class="btn sm" data-install="${esc(p.id)}">install ${esc(p.name)}</button>`);
        btns.push(`<button class="btn ghost sm" data-choose="${esc(p.id)}">i already have it</button>`);
      }
    }
    return `<div class="sw-provider${sel}" data-id="${esc(p.id)}">
      <div class="sw-p-head">
        <b>${esc(p.name)}</b>
        <span class="sw-p-status">${status}</span>
      </div>
      <div class="sw-p-note">${esc(p.note || "")}</div>
      ${p.binary ? `<div class="sw-p-bin">${esc(p.binary)}</div>` : ""}
      ${statusHtml}
      <div class="sw-p-acts">${btns.join("")}</div>
    </div>`;
  }).join("");
  return `<div class="sw-hint">everything the router needs to run local is one of these. Already installed? Just pick it — installing from here is optional.</div>
          <div class="sw-runners">${html}</div>`;
}

$("sw-body").addEventListener("click", (e) => {
  const choose = e.target.closest("button[data-choose]");
  if (choose) {
    const p = state.setup.providers.find((x) => x.id === choose.dataset.choose);
    wizPickProvider(p, true);
  }
});

function wizExistingModels() {
  const models = state.snap ? state.snap.models || [] : [];
  return models.map((m) => ({ local: true, id: m.id, runner: m.runner, size: m.sizeBytes }));
}

function renderWizModels() {
  if (!wiz.provider) return `<div class="empty">pick a runner first</div>`;
  const cat = wizCatalogKey(wiz.provider);
  const catalog = (state.setup && state.setup.catalog ? state.setup.catalog[cat] : []) || [];
  const existing = wizExistingModels();
  const rows = [];
  for (const m of catalog) {
    const label = m.id + (m.size ? " · " + m.size : "");
    rows.push(`<div class="sw-model" data-model="${esc(JSON.stringify({ catalog: true, ...m, runner: wiz.provider }))}" data-label="${esc(label.toLowerCase())}">
      <span class="sw-m-id"><b>${esc(m.id)}</b>${m.quant ? ` <span class="badge">${esc(m.quant)}</span>` : ""}</span>
      <span class="sw-m-size">${esc(m.size || "")}${m.note ? " · " + esc(m.note) : ""}</span>
    </div>`);
  }
  let existingHtml = "";
  if (existing.length) {
    existingHtml = `<div class="sw-sec-title">already on this machine</div>` +
      existing.map((m) => `<div class="sw-model" data-model="${esc(JSON.stringify(m))}" data-label="${esc(m.id.toLowerCase())}">
        <span class="sw-m-id"><b>${esc(m.id)}</b></span>
        <span class="sw-m-size">${runnerBadge(m.runner)} · ${fmtSize(m.size)}</span>
      </div>`).join("");
  }
  return `<div class="sw-hint">these run on <b>${esc(wiz.provider)}</b> — all open-source. Pick one and the wizard will fetch + launch it.</div>
          <input id="sw-model-search" class="search" style="width:100%" placeholder="filter models…" spellcheck="false">
          <div class="sw-models">${rows.join("")}</div>
          ${existingHtml}`;
}

function renderWizRun() {
  const m = wiz.model;
  if (!m) return `<div class="empty">no model picked</div>`;
  const plan = [];
  if (m.local) {
    plan.push(["runner", wiz.provider], ["model", m.id], ["action", "launch as the worker"]);
  } else if (wiz.provider === "llama.cpp") {
    plan.push(["runner", "llama.cpp"], ["model", m.id], ["source", m.repo], ["action", "download the GGUF, then launch"]);
  } else {
    plan.push(["runner", "unsloth → llama.cpp"], ["model", m.id], ["action", "convert to GGUF, then launch (takes a while)"]);
  }
  return `<div class="sw-summary">${plan
    .map(([k, v]) => `<div class="kv"><span>${esc(k)}</span><b>${esc(v)}</b></div>`)
    .join("")}</div>
    <div class="sw-run-status" id="sw-run-status"></div>
    <button class="btn primary" id="sw-run" ${wiz.busy ? "disabled" : ""}>${wiz.busy ? "working…" : "set up the worker"}</button>`;
}

async function wizExecute() {
  if (wiz.busy) return;
  const m = wiz.model;
  if (!m) return;
  wiz.busy = true;
  renderWiz();
  const statusEl = $("sw-run-status");
  const setStatus = (txt) => {
    if (statusEl) statusEl.textContent = txt;
  };
  let target = null;
  let runner = wiz.provider;
  try {
    if (m.local) {
      target = m.id;
      runner = m.runner || wiz.provider;
      setStatus("launching…");
    } else if (wiz.provider === "llama.cpp") {
      setStatus("downloading " + m.file + "…");
      await api("/api/models/download", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ repo: m.repo, file: m.file }),
      });
      if (!(await waitForTask("download", statusEl))) throw new Error("download failed");
      const found = (state.snap.models || []).find((x) => x.id === m.file);
      target = found ? found.id : m.file;
    } else {
      setStatus("converting " + m.repo + " to GGUF…");
      await api("/api/models/convert", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ repo: m.repo, quant: "q4_k_m" }),
      });
      if (!(await waitForTask("convert", statusEl))) throw new Error("convert failed");
      const before = new Set((state.snap.models || []).map((x) => x.id));
      const deadline = Date.now() + 3 * 60 * 1000;
      while (Date.now() < deadline) {
        await sleep(1200);
        let snap;
        try {
          snap = await api("/api/runners");
        } catch { continue; }
        if (!snap) break;
        state.snap = snap;
        const fresh = (snap.models || []).find((x) => !before.has(x.id) && String(x.id).endsWith(".gguf"));
        if (fresh) {
          target = fresh.id;
          break;
        }
      }
      if (!target) throw new Error("converted model not found");
    }
    setStatus("loading the worker…");
    const out = await api("/api/runner/launch", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ model: target, runner }),
    });
    if (!out) return;
    if (out.ok) {
      await api("/api/setup/complete", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ provider: wiz.provider, model: target }),
      });
      toast(`worker → ${out.worker || target}`);
      wiz.busy = false;
      wizClose();
    } else {
      throw new Error(out.error || "launch failed");
    }
  } catch (err) {
    wiz.busy = false;
    toast(String(err.message || err));
    renderWiz();
  }
}

$("sw-back").addEventListener("click", () => {
  if (wiz.busy || wiz.step === 1) return;
  wiz.step -= 1;
  wiz.model = null;
  if (wiz.step === 1) wiz.provider = null;
  renderWiz();
});
$("sw-next").addEventListener("click", () => {
  if (wiz.busy || wiz.step !== 2 || !wiz.model) return;
  wiz.step = 3;
  renderWiz();
});
$("sw-skip").addEventListener("click", wizSkip);

$("setup-btn").addEventListener("click", () => {
  loadSetup().then(() => {
    if (state.setup && state.setup.readOnly) {
      toast("this gateway is read-only — setup is disabled");
      return;
    }
    wizOpen();
  });
});

/* ------------------------------------------------------------- quit */

$("quit-btn").addEventListener("click", async () => {
  if (state.quitted || !confirm("Stop the gateway? This kills the serve process and the dashboard.")) return;
  try {
    const out = await api("/api/quit", { method: "POST", body: "{}" });
    if (!out) return;
    state.quitted = true;
    $("quit-overlay").classList.remove("hidden");
  } catch (err) {
    toast(String(err.message || err));
  }
});

/* ------------------------------------------------------------- toasts */

const toastBox = document.createElement("div");
toastBox.id = "toasts";
document.body.appendChild(toastBox);

function toast(msg) {
  const el = document.createElement("div");
  el.className = "toast";
  el.textContent = msg;
  toastBox.appendChild(el);
  setTimeout(() => el.remove(), 4200);
}

/* ------------------------------------------------------------- boot */

function renderAll() {
  if (!state.snap) return;
  renderHeader();
  renderOverview();
  // `/api/status` and `/api/runners` load in parallel. If status wins the
  // race, its KPIs see an empty snapshot and say "no worker"; re-render them
  // once the snapshot arrives. (Caught live on a remote completion host.)
  renderKpis();
  renderModels();
  renderRunnerCards();
  renderWorker();
  renderTasks();
  renderBottom();
}

function init() {
  if (!state.token) {
    const t = consumeUrlToken() || localStorage.getItem(TOKEN_KEY);
    if (!t) {
      showTokenModal();
      return;
    }
    state.token = t;
    localStorage.setItem(TOKEN_KEY, t);
  }
  $("token-modal").classList.add("hidden");
  const hashTab = location.hash.slice(1);
  if (PANELS.includes(hashTab)) switchTab(hashTab, true);
  bindLoadActions();
  connectEvents();
  refreshAll("providers");
  loadModelsCatalog();
  // The overview is already the active tab on boot, so `switchTab` returns
  // early and never loads this. Without it the harness card stays blank until
  // the user clicks away and back.
  loadConnect();
  renderEventsTabBadge();
  renderAuditTabBadge();
  setInterval(() => loadSnapshot(true), 4000);
  setInterval(() => loadStatus(true), 10000);
  // Keep the audit table current while it is open even with no traffic.
  setInterval(() => {
    if (state.tab === "audit" && !document.hidden && !state.quitted) loadAudit();
  }, 15000);
  loadSetup().then(() => {
    const s = state.setup;
    if (s && s.firstRun && !s.readOnly && !state.quitted) {
      wiz.open = true;
      wiz.step = 1;
      renderWiz();
    }
  });
}

init();