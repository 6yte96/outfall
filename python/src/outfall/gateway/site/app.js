/* outfall dashboard — Swiss instrument-panel SPA.
   Sections: status · chat · models · runtimes · worker · provider keys ·
   events · usage · audit · crossings · decisions · config.
   Polls /api/runners + /api/status; streams router events over SSE.
   The rail is plain buttons wired through the same #tabs .tab selectors, so the
   theme changed markup and CSS only; every data loader is untouched. */

"use strict";

const TOKEN_KEY = "ar_dash_token";
const THEME_KEY = "outfall-theme";
// Shown in the sidebar foot so "did the new build load?" is answerable at a
// glance instead of by guesswork about caches. Bump it with any visible change.
const UI_BUILD = "2026.11.14a";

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

/* ------------------------------------------------------------- markdown */

// Model answers are markdown, and model output is untrusted. Everything is
// escaped first, so nothing here can inject HTML; links are limited to
// http(s), mailto and in-page/relative targets. Fenced code is lifted out
// before the inline rules so its bytes are never rewritten as emphasis.
function renderMarkdown(src) {
  if (!src) return "";
  const codes = [];
  let text = esc(String(src)).replace(/\r\n?/g, "\n");
  text = text.replace(/```([\w.+-]*)[ \t]*\n?([\s\S]*?)(?:```|$)/g, (_m, lang, code) => {
    const cls = lang ? ` class="language-${lang}"` : "";
    codes.push(`<pre class="md-pre"><code${cls}>${code.replace(/\n+$/, "")}</code></pre>`);
    return `\u0000C${codes.length - 1}\u0000`;
  });

  const spans = [];
  const inline = (s) => {
    s = s.replace(/`([^`]+)`/g, (_m, c) => `\u0000I${spans.push(`<code>${c}</code>`) - 1}\u0000`);
    s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    s = s.replace(/~~([^~]+)~~/g, "<del>$1</del>");
    s = s.replace(/(^|[^*])\*([^*\n]+)\*/g, "$1<em>$2</em>");
    s = s.replace(/(^|[^_])_([^_\n]+)_/g, "$1<em>$2</em>");
    s = s.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_m, label, url) =>
      /^(https?:|mailto:|#|\/)/i.test(url)
        ? `<a href="${url}" target="_blank" rel="noopener noreferrer">${label}</a>`
        : label);
    return s.replace(/\u0000I(\d+)\u0000/g, (_m, i) => spans[+i]);
  };

  const lines = text.split("\n");
  const out = [];
  let list = null;
  let para = [];
  const flush = () => {
    if (!para.length) return;
    out.push(`<p>${inline(para.join("<br>"))}</p>`);
    para = [];
  };
  const closeList = () => {
    if (list) {
      out.push(`</${list}>`);
      list = null;
    }
  };

  for (let i = 0; i < lines.length; i++) {
    const t = lines[i].trim();
    if (!t) {
      flush();
      closeList();
      continue;
    }
    if (/^\u0000C\d+\u0000$/.test(t)) {
      flush();
      closeList();
      out.push(t);
      continue;
    }
    let m = t.match(/^(#{1,6})\s+(.*)$/);
    if (m) {
      flush();
      closeList();
      const n = m[1].length;
      out.push(`<h${n}>${inline(m[2])}</h${n}>`);
      continue;
    }
    if (/^(-{3,}|\*{3,}|_{3,})$/.test(t)) {
      flush();
      closeList();
      out.push("<hr>");
      continue;
    }
    m = t.match(/^>\s?(.*)$/);
    if (m) {
      flush();
      closeList();
      out.push(`<blockquote>${inline(m[1])}</blockquote>`);
      continue;
    }
    // A table is a pipe row followed by a separator row.
    if (t.startsWith("|") && i + 1 < lines.length && /^\|?\s*:?-{2,}/.test(lines[i + 1].trim())) {
      flush();
      closeList();
      const rows = [];
      let j = i;
      while (j < lines.length && lines[j].trim().startsWith("|")) {
        rows.push(lines[j].trim());
        j++;
      }
      const cells = (r) => r.replace(/^\||\|$/g, "").split("|");
      const head = cells(rows[0]).map((c) => inline(c.trim()));
      let html =
        '<div class="md-table"><table><thead><tr>' +
        head.map((c) => `<th>${c}</th>`).join("") +
        "</tr></thead><tbody>";
      for (const row of rows.slice(2)) {
        html += "<tr>" + cells(row).map((c) => `<td>${inline(c.trim())}</td>`).join("") + "</tr>";
      }
      out.push(html + "</tbody></table></div>");
      i = j - 1;
      continue;
    }
    m = t.match(/^[-*+]\s+(.*)$/);
    if (m) {
      flush();
      if (list !== "ul") {
        closeList();
        out.push("<ul>");
        list = "ul";
      }
      out.push(`<li>${inline(m[1])}</li>`);
      continue;
    }
    m = t.match(/^\d+[.)]\s+(.*)$/);
    if (m) {
      flush();
      if (list !== "ol") {
        closeList();
        out.push("<ol>");
        list = "ol";
      }
      out.push(`<li>${inline(m[1])}</li>`);
      continue;
    }
    if (list) closeList();
    para.push(t);
  }
  flush();
  closeList();
  return out.join("").replace(/\u0000C(\d+)\u0000/g, (_m, i) => codes[+i]);
}

/* ------------------------------------------------------------- shell */

// The theme is stored as an explicit choice ("light" / "dark"), never as the
// resolved class: "system" must keep following the OS after the first paint.
function applyTheme(theme) {
  const dark = theme === "dark" ||
    (theme === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches);
  document.documentElement.classList.toggle("dark", dark);
  const icon = document.querySelector("#theme-toggle use");
  if (icon) icon.setAttribute("href", dark ? "#i-sun" : "#i-moon");
  const btn = $("theme-toggle");
  if (btn) {
    const label = dark ? "Switch to light mode" : "Switch to dark mode";
    btn.title = label;
    btn.setAttribute("aria-label", label);
  }
}

function initTheme() {
  let theme = "system";
  try { theme = localStorage.getItem(THEME_KEY) || "system"; } catch (_) { /* private mode */ }
  applyTheme(theme);
  $("theme-toggle")?.addEventListener("click", () => {
    const dark = document.documentElement.classList.contains("dark");
    const next = dark ? "light" : "dark";
    try { localStorage.setItem(THEME_KEY, next); } catch (_) { /* private mode */ }
    applyTheme(next);
  });
  // "system" keeps following the OS; an explicit choice is left alone.
  window.matchMedia("(prefers-color-scheme: dark)").addEventListener?.("change", () => {
    let saved = "system";
    try { saved = localStorage.getItem(THEME_KEY) || "system"; } catch (_) { /* private mode */ }
    if (saved === "system") applyTheme("system");
  });
}

function closeSidebar() {
  document.querySelector(".app-shell")?.classList.remove("sidebar-open");
}

function initShell() {
  initTheme();
  $("menu-toggle")?.addEventListener("click", () => {
    document.querySelector(".app-shell")?.classList.add("sidebar-open");
  });
  $("sidebar-scrim")?.addEventListener("click", closeSidebar);
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeSidebar();
  });
}

/* ------------------------------------------------------------- helpers */

function fmtSize(b) {
  if (!b) return "none";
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
  if (!ts) return "none";
  const t = new Date(ts);
  return t.toLocaleTimeString([], { hour12: false }) + ":" +
    String(t.getMilliseconds()).padStart(3, "0");
}

// Audit timestamps are stored in UTC. Show them in the viewer's local zone so
// an entry written seconds ago does not look hours old on a demo screen.
function fmtDateTime(ts) {
  if (!ts) return "none";
  const t = new Date(ts);
  const p = (n) => String(n).padStart(2, "0");
  return `${t.getFullYear()}-${p(t.getMonth() + 1)}-${p(t.getDate())} ` +
    `${p(t.getHours())}:${p(t.getMinutes())}:${p(t.getSeconds())}`;
}

function fmtAgo(ts) {
  const t = new Date(ts).getTime();
  if (!t) return "none";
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
    showTokenModal("token rejected. try again");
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
  // Close the off-canvas rail before the early return: tapping the section
  // you are already on should still dismiss it on a phone.
  closeSidebar();
  if (tab === state.tab) return;
  state.tab = tab;
  if (!silent) history.replaceState({}, "", "#" + tab);
  for (const b of document.querySelectorAll("#tabs .tab")) {
    b.classList.toggle("on", b.dataset.tab === tab);
  }
  const activeTab = document.querySelector(`#tabs .tab[data-tab="${tab}"]`);
  const label = (activeTab && activeTab.dataset.label) || tab;
  if ($("page-crumb")) $("page-crumb").textContent = label;
  document.title = "outfall";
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
  if (tab === "chat") { renderChatModels(); renderChatLog(); }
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
  if (want.has("usage")) jobs.push(loadUsage(true));
  if (want.has("models")) jobs.push(loadModelsCatalog());
  await Promise.all(jobs);
}

/* ------------------------------------------------------------- providers */

const provDel = { id: null, at: 0 };
let provFilter = "all";
const provModal = { id: null, mode: "add", account: null, spec: null, pending: null };

async function loadProviders() {
  try {
    const [data, usage] = await Promise.all([
      api("/api/providers"),
      api("/api/usage?days=14&hours=24").catch(() => null),
    ]);
    if (!data) return;
    state.providers = data;
    if (usage) {
      state.usage = usage;
      state.usageSig = JSON.stringify(usage);
    }
    renderProviders();
  } catch (err) {
    toast(String(err.message || err));
  }
}

function provAccount(id) {
  return ((state.providers && state.providers.accounts) || []).find((a) => a.name === id) || null;
}

function provSpec(id) {
  return ((state.providers && state.providers.catalog) || []).find((c) => c.id === id) || null;
}

function provUsage(id) {
  return ((state.usage && state.usage.providers) || {})[id] || null;
}

function provHue(id) {
  let h = 0;
  for (const ch of String(id)) h = (h * 31 + ch.charCodeAt(0)) % 360;
  return h;
}

function provInitials(name) {
  const words = String(name || "?").replace(/[^\w\s]/g, " ").trim().split(/\s+/);
  if (words.length > 1) return (words[0][0] + words[1][0]).toUpperCase();
  return String(words[0] || "?").slice(0, 2).toUpperCase();
}

function provHealth(acc) {
  const first = (acc && acc.health && acc.health[0]) || {};
  const status = first.status || "unknown";
  const map = {
    ok: { label: "live", dot: "live", tone: "live" },
    unknown: { label: "untested", dot: "down", tone: "unknown" },
    degraded: { label: "degraded", dot: "up", tone: "warn" },
    dead: { label: "key dead", dot: "red", tone: "bad" },
    rate_limited: { label: "cooling down", dot: "up", tone: "warn" },
  };
  const h = map[status] || map.unknown;
  return {
    status,
    ...h,
    error: first.lastError || null,
    cooldown: first.cooldownRemainingSec || 0,
    calls: first.calls || 0,
    failures: first.failures || 0,
  };
}

function renderProviders() {
  const data = state.providers;
  const wrap = $("providers-grid");
  if (!data) {
    if (wrap) wrap.innerHTML = '<div class="empty">no registry. Check the gateway token.</div>';
    return;
  }
  const readOnly = !!data.readOnly;
  const accounts = data.accounts || [];
  const catalog = data.catalog || [];
  const routes = accounts.reduce((n, a) => n + (a.delegationTargets || []).length, 0);
  const live = accounts.filter((a) => provHealth(a).status === "ok").length;
  const enabled = accounts.filter((a) => a.enabled).length;
  const totalCost = Number((state.usage && state.usage.totals && state.usage.totals.remoteCost) || 0);

  $("prov-count").textContent = `${accounts.length} configured · ${catalog.length} in catalog`;
  $("prov-summary").innerHTML = `
    <div class="kpi"><span class="k">Configured</span><span class="v">${accounts.length}</span><span class="s">${enabled} enabled</span></div>
    <div class="kpi"><span class="k">Keys live</span><span class="v">${live}</span><span class="s">${live === accounts.length && accounts.length ? "all healthy" : accounts.length - live + " untested or cooling"}</span></div>
    <div class="kpi"><span class="k">Routing</span><span class="v">${routes}</span><span class="s">delegation target${routes === 1 ? "" : "s"}</span></div>
    <div class="kpi"><span class="k">Remote spend</span><span class="v">${esc(fmtMoney(totalCost))}</span><span class="s">from the request log</span></div>`;

  const list = $("prov-configured");
  list.innerHTML = accounts.map((a) => providerRowHtml(a, readOnly)).join("");
  $("prov-configured-empty").classList.toggle("hidden", accounts.length > 0);

  for (const b of document.querySelectorAll("#prov-filters .pf")) {
    b.classList.toggle("on", b.dataset.pf === provFilter);
  }
  const q = ($("prov-search").value || "").trim().toLowerCase();
  const tiles = catalog
    .filter((c) => {
      if (provFilter === "configured" && !provAccount(c.id)) return false;
      if (provFilter === "openai" && c.type !== "openai-compat") return false;
      if (provFilter === "anthropic" && c.type !== "anthropic") return false;
      if (!q) return true;
      return [c.id, c.name, c.defaultModel, ...(c.models || []), c.note].join(" ").toLowerCase().includes(q);
    })
    .map((c) => catalogTileHtml(c, readOnly))
    .join("");
  wrap.innerHTML =
    tiles ||
    `<div class="empty">nothing matches “${esc($("prov-search").value)}”${provFilter !== "all" ? " in this filter" : ""}</div>`;
}

function providerRowHtml(a, readOnly) {
  const health = provHealth(a);
  const usage = provUsage(a.name) || {};
  const models = (a.models || []).slice(0, 4);
  const extra = Math.max(0, (a.models || []).length - models.length);
  const tagList =
    models.map((m) => `<span class="provider-tag">${esc(m)}</span>`).join("") +
    (extra ? `<span class="provider-tag">+${extra}</span>` : "");
  const routes = (a.delegationTargets || [])
    .map((r) => `<span class="provider-tag route">→ ${esc(r)}</span>`)
    .join("");
  const quota = a.quota
    ? `<span>quota <b>${esc(String(a.quota.window))}</b> · ${fmtNum(a.quota.tokenLimit)}</span>`
    : "";
  const actions = readOnly
    ? `<button class="btn ghost sm" data-prov-test>test</button><span class="pv-ro">read only</span>`
    : `<button class="btn ghost sm" data-prov-test>test</button>
       <button class="btn ghost sm" data-prov-edit>edit</button>
       <button class="btn ghost sm" data-prov-toggle>${a.enabled ? "disable" : "enable"}</button>
       <button class="btn ghost sm prov-remove" data-prov-remove>remove</button>`;
  return `<div class="provider-row${a.enabled ? "" : " off"}" data-id="${esc(a.name)}">
    <span class="prov-logo" style="--hue:${provHue(a.name)}">${esc(provInitials(a.name))}</span>
    <div class="provider-main">
      <div class="provider-title">
        <b>${esc(a.name)}</b>
        <span class="badge">${esc(a.type)}</span>
        ${a.enabled ? "" : '<span class="badge">disabled</span>'}
        <span class="provider-state"><i class="dot ${health.dot}"></i>${esc(health.label)}</span>
      </div>
      <div class="provider-sub"><code>${esc(a.baseUrl || "none")}</code> · key ${esc(a.apiKeyMasked || "not set")}</div>
      <div class="provider-tags">${tagList}${routes}</div>
      <div class="provider-stats">
        <span>calls <b>${fmtNum(usage.calls || 0)}</b></span>
        <span>failed <b>${fmtNum(usage.failed || 0)}</b></span>
        <span>cost <b>${esc(fmtMoney(usage.cost || 0))}</b></span>
        ${quota}
        ${a.pricing ? `<span>pricing <b>${a.pricing.inputPerMtok}/${a.pricing.outputPerMtok}</b> $/Mtok</span>` : ""}
      </div>
      ${health.error ? `<div class="provider-health-error" title="${esc(health.error)}">${esc(health.error)}</div>` : ""}
    </div>
    <div class="provider-actions">${actions}<span class="prov-test" id="pt-${esc(a.name)}"></span></div>
  </div>`;
}

function catalogTileHtml(c, readOnly) {
  const acc = provAccount(c.id);
  const configured = !!acc;
  const right = readOnly
    ? `<span class="pv-ro">read only</span>`
    : configured
      ? `<span class="badge on-badge">configured</span>`
      : `<span class="prov-add-hint">add key →</span>`;
  return `<div class="prov-tile${configured ? " configured" : ""}" data-id="${esc(c.id)}">
    <span class="prov-logo" style="--hue:${provHue(c.id)}">${esc(provInitials(c.name))}</span>
    <div class="prov-tile-main">
      <b>${esc(c.name)}</b>
      <span>${esc(c.type === "anthropic" ? "Anthropic" : "OpenAI compatible")} · ${(c.models || []).length} models</span>
      ${c.note ? `<p>${esc(c.note)}</p>` : ""}
    </div>
    <div class="prov-tile-side">${right}</div>
  </div>`;
}

function openProvModal(id, mode) {
  const data = state.providers;
  if (!data || data.readOnly) {
    toast("read only gateway: provider keys are locked");
    return;
  }
  const spec = provSpec(id);
  const acc = provAccount(id);
  if (!spec && !acc) return;
  const editing = !!acc && mode !== "add";
  provModal.id = id;
  provModal.mode = editing ? "edit" : "add";
  provModal.account = acc;
  provModal.spec = spec;
  provModal.pending = null;
  const source = acc || spec;
  $("prov-modal-title").textContent = (spec && spec.name) || id;
  $("prov-modal-kicker").textContent = editing ? "edit provider" : "add provider";
  $("prov-modal-note").textContent =
    (spec && spec.note) || "Any OpenAI compatible or Anthropic endpoint can be used as a remote provider.";
  const logo = $("prov-modal-logo");
  logo.textContent = provInitials((spec && spec.name) || id);
  logo.style.setProperty("--hue", String(provHue(id)));
  $("prov-edit-type").value = (acc && acc.type) || (spec && spec.type) || "openai-compat";
  $("prov-edit-base").value = (acc && acc.baseUrl) || (spec && spec.baseUrl) || "";
  const models = (acc && acc.models) || (spec && spec.models) || [];
  $("prov-edit-models").value = models.join(", ");
  $("prov-edit-model").value = (acc && acc.defaultModel) || (spec && spec.defaultModel) || "";
  $("prov-edit-model-list").innerHTML = models.map((m) => `<option value="${esc(m)}"></option>`).join("");
  const key = $("prov-edit-key");
  key.value = "";
  key.placeholder = acc && acc.apiKeySet ? "set, leave blank to keep" : "sk-…";
  $("prov-edit-in").value = acc && acc.pricing ? acc.pricing.inputPerMtok : "";
  $("prov-edit-out").value = acc && acc.pricing ? acc.pricing.outputPerMtok : "";
  $("prov-edit-enabled").checked = acc ? !!acc.enabled : true;
  $("prov-modal-err").classList.add("hidden");
  $("prov-modal-danger").classList.add("hidden");
  $("prov-modal-test-result").textContent = "";
  $("prov-modal-test-result").className = "prov-test";
  $("prov-modal-test").classList.toggle("hidden", !editing);
  $("prov-modal").classList.remove("hidden");
  document.body.style.overflow = "hidden";
  // Editing an account with a stored key knows enough to ask for the model
  // list right away; adding one waits for the key to be entered.
  const hasStoredKey = editing && !!acc && !!acc.apiKeySet;
  resetProvDiscovery(hasStoredKey ? "using the saved key" : "");
  if (hasStoredKey) setTimeout(() => fetchProviderModels(true), 60);
  setTimeout(() => (editing ? $("prov-edit-model") : $("prov-edit-key")).focus(), 40);
}

function closeProvModal() {
  $("prov-modal").classList.add("hidden");
  document.body.style.overflow = "";
  provModal.pending = null;
}

function provModalBody() {
  const id = provModal.id;
  const key = $("prov-edit-key").value.trim();
  if (provModal.mode === "add" && !key) throw new Error("an API key is required for a new provider");
  const models = $("prov-edit-models")
    .value.split(",")
    .map((m) => m.trim())
    .filter(Boolean);
  const body = {
    providerId: id,
    type: $("prov-edit-type").value,
    baseUrl: $("prov-edit-base").value.trim(),
    models,
    defaultModel: $("prov-edit-model").value.trim(),
    enabled: $("prov-edit-enabled").checked,
  };
  // Blank price fields mean "no price table", not "free". Sending 0/0 would
  // switch the budget arithmetic and the cost columns from unpriced to zero.
  const priceIn = $("prov-edit-in").value.trim();
  const priceOut = $("prov-edit-out").value.trim();
  const hadPricing = !!(provModal.account && provModal.account.pricing);
  if (hadPricing || priceIn !== "" || priceOut !== "") {
    body.pricing = {
      inputPerMtok: Number(priceIn || 0),
      outputPerMtok: Number(priceOut || 0),
    };
  }
  if (key) body.apiKey = key;
  return body;
}

async function saveProvModal(force) {
  let body;
  try {
    body = provModal.pending || provModalBody();
  } catch (err) {
    $("prov-modal-err").textContent = err.message;
    $("prov-modal-err").classList.remove("hidden");
    return;
  }
  const headers = { "Content-Type": "application/json" };
  if (force) headers["X-Confirm-Danger"] = "true";
  try {
    const out = await api("/api/providers/key", { method: "POST", headers, body: JSON.stringify(body) });
    if (!out) return;
    closeProvModal();
    toast(`${provModal.id} saved`);
    refreshAll("providers");
  } catch (err) {
    if (err.status === 409 && err.body?.error?.dangerous_changes) {
      provModal.pending = body;
      $("prov-modal-danger-list").innerHTML = err.body.error.dangerous_changes
        .map((x) => `<li>${esc(x)}</li>`)
        .join("");
      $("prov-modal-danger").classList.remove("hidden");
      return;
    }
    $("prov-modal-err").textContent = String(err.message || err);
    $("prov-modal-err").classList.remove("hidden");
  }
}

async function testProvider(id, outEl, model) {
  const target = outEl || $("pt-" + id);
  if (!target) return;
  target.textContent = "testing…";
  target.className = "prov-test";
  try {
    const out = await api("/api/providers/test", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ providerId: id, model: model || undefined }),
    });
    if (!out) return;
    target.textContent = out.ok ? `✓ ${out.latencyMs}ms · ${out.reply}` : "✕ " + out.error;
    target.className = "prov-test " + (out.ok ? "ok" : "bad");
  } catch (err) {
    target.textContent = "✕ " + String(err.message || err);
    target.className = "prov-test bad";
  }
}

async function toggleProvider(id, enabled) {
  try {
    const out = await api("/api/providers/key", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ providerId: id, enabled }),
    });
    if (!out) return;
    toast(`${id} ${enabled ? "enabled" : "disabled"}`);
    refreshAll("providers");
  } catch (err) {
    toast(String(err.message || err));
  }
}

async function removeProvider(id, btn) {
  const now = Date.now();
  if (provDel.id === id && now - provDel.at < 4000) {
    try {
      const out = await api("/api/providers/key", {
        method: "DELETE",
        headers: { "Content-Type": "application/json", "x-confirm-danger": "true" },
        body: JSON.stringify({ providerId: id }),
      });
      if (!out) return;
      provDel.id = null;
      toast(id + " removed");
      refreshAll("providers");
    } catch (err) {
      toast(String(err.message || err));
    }
    return;
  }
  provDel.id = id;
  provDel.at = now;
  btn.textContent = "sure?";
  setTimeout(() => {
    if (btn.isConnected) btn.textContent = "remove";
  }, 4000);
}

$("providers-grid").addEventListener("click", (e) => {
  const add = e.target.closest("[data-prov-add]");
  const tile = e.target.closest(".prov-tile");
  if (add || tile) {
    const id = (tile && tile.dataset.id) || (add && add.closest(".prov-tile")?.dataset.id);
    if (id) openProvModal(id, provAccount(id) ? "edit" : "add");
  }
});

$("prov-configured").addEventListener("click", (e) => {
  const row = e.target.closest(".provider-row");
  if (!row) return;
  const id = row.dataset.id;
  const test = e.target.closest("[data-prov-test]");
  const edit = e.target.closest("[data-prov-edit]");
  const toggle = e.target.closest("[data-prov-toggle]");
  const remove = e.target.closest("[data-prov-remove]");
  if (test) return void testProvider(id, $("pt-" + id), provAccount(id)?.defaultModel);
  if (edit) return void openProvModal(id, "edit");
  if (toggle) return void toggleProvider(id, !provAccount(id)?.enabled);
  if (remove) return void removeProvider(id, remove);
});

$("prov-modal-close").addEventListener("click", closeProvModal);
$("prov-modal").addEventListener("click", (e) => {
  if (e.target === $("prov-modal")) closeProvModal();
});
$("prov-modal-save").addEventListener("click", () => saveProvModal(false));
$("prov-modal-confirm").addEventListener("click", () => saveProvModal(true));
$("prov-modal-test").addEventListener("click", () => {
  if (provModal.mode === "add") return;
  testProvider(provModal.id, $("prov-modal-test-result"), $("prov-edit-model").value.trim());
});

/* ------------------------------------------------------------- model discovery */

// The catalog lists models from the day it was curated; the provider knows
// today's. Pasting a key asks the provider, and the answer becomes chips you
// click instead of ids you recall. The text field stays the source of truth, so
// manual entry (and every existing config) keeps working unchanged.
const provDiscovery = { seq: 0, items: [] };

function provModelsList() {
  return $("prov-edit-models").value.split(",").map((m) => m.trim()).filter(Boolean);
}

function setProvModelsStatus(text) {
  $("prov-models-status").textContent = text || "";
}

function syncProvModelChips() {
  const selected = new Set(provModelsList());
  for (const chip of document.querySelectorAll("#prov-model-chips [data-model]")) {
    chip.classList.toggle("on", selected.has(chip.dataset.model));
  }
  $("prov-models-acts").classList.toggle("hidden", !provDiscovery.items.length);
  $("prov-edit-model-list").innerHTML = provDiscovery.items
    .map((m) => `<option value="${esc(m)}"></option>`)
    .join("");
}

function addProvModel(id) {
  const list = provModelsList();
  if (!list.includes(id)) list.push(id);
  $("prov-edit-models").value = list.join(", ");
  if (!$("prov-edit-model").value.trim()) $("prov-edit-model").value = id;
  syncProvModelChips();
}

function removeProvModel(id) {
  $("prov-edit-models").value = provModelsList().filter((m) => m !== id).join(", ");
  syncProvModelChips();
}

function renderProvModelChips() {
  const wrap = $("prov-model-chips");
  wrap.innerHTML = provDiscovery.items
    .map((m) => `<button type="button" class="prov-model-chip" data-model="${esc(m)}">${esc(m)}</button>`)
    .join("");
  wrap.classList.toggle("hidden", !provDiscovery.items.length);
  syncProvModelChips();
}

function resetProvDiscovery(status) {
  provDiscovery.seq += 1; // invalidate any in-flight answer
  provDiscovery.items = [];
  renderProvModelChips();
  setProvModelsStatus(status || "");
}

async function fetchProviderModels(auto) {
  const key = $("prov-edit-key").value.trim();
  const stored = provModal.mode === "edit" && provModal.account && provModal.account.apiKeySet;
  if (!key && !stored) {
    if (!auto) setProvModelsStatus("enter a key first");
    return;
  }
  const seq = ++provDiscovery.seq;
  setProvModelsStatus("asking the provider…");
  try {
    const out = await api("/api/providers/models", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        providerId: provModal.id,
        type: $("prov-edit-type").value,
        baseUrl: $("prov-edit-base").value.trim(),
        ...(key ? { apiKey: key } : {}),
      }),
    });
    if (seq !== provDiscovery.seq || !out) return;
    if (!out.ok) {
      provDiscovery.items = [];
      renderProvModelChips();
      setProvModelsStatus(out.error || "could not list models");
      return;
    }
    provDiscovery.items = out.models || [];
    if (!provDiscovery.items.length) {
      setProvModelsStatus("the provider returned no models");
      return;
    }
    renderProvModelChips();
    setProvModelsStatus(`${out.count} models · click to include`);
  } catch (err) {
    if (seq !== provDiscovery.seq) return;
    setProvModelsStatus(String(err.message || err));
  }
}

$("prov-models-fetch").addEventListener("click", () => fetchProviderModels(false));
$("prov-model-chips").addEventListener("click", (e) => {
  const chip = e.target.closest("[data-model]");
  if (!chip) return;
  if (chip.classList.contains("on")) removeProvModel(chip.dataset.model);
  else addProvModel(chip.dataset.model);
});
$("prov-models-all").addEventListener("click", () => {
  const list = provModelsList();
  for (const m of provDiscovery.items) if (!list.includes(m)) list.push(m);
  $("prov-edit-models").value = list.join(", ");
  syncProvModelChips();
});
$("prov-models-none").addEventListener("click", () => {
  $("prov-edit-models").value = "";
  syncProvModelChips();
});
$("prov-edit-models").addEventListener("input", syncProvModelChips);
$("prov-edit-key").addEventListener("change", () => {
  if (($("prov-edit-key").value || "").trim().length >= 8) fetchProviderModels(true);
});
$("prov-edit-base").addEventListener("change", () => {
  const key = $("prov-edit-key").value.trim();
  if (key || (provModal.mode === "edit" && provModal.account && provModal.account.apiKeySet)) {
    fetchProviderModels(true);
  }
});
$("prov-edit-type").addEventListener("change", () => resetProvDiscovery());
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape" && !$("prov-modal").classList.contains("hidden")) closeProvModal();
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
    // Polling exists to catch changes, not to repaint the page. Rebuilding the
    // document on identical data is what made a background refresh look like a
    // flicker; a signature makes an unchanged poll a no-op.
    const sig = JSON.stringify(snap);
    if (sig === state.snapSig) return;
    state.snapSig = sig;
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
    // `sessionDurationMs` advances on every poll, so it is neutralised before
    // comparing; otherwise every tick would look like a change.
    const sig = JSON.stringify({
      ...s,
      cost: s.cost ? { ...s.cost, sessionDurationMs: 0 } : s.cost,
    });
    if (sig === state.statusSig) return;
    state.statusSig = sig;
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

/* How a request moves — driven by the router's `request` events, not a timer.
   `phase: "start"` lights the hop into the gateway and worker and stays lit
   while the turn runs; the matching `end` (same taskId) settles the path that
   turn actually took: worker, tool relay, private, or a worker-authored brief
   that crossed the gate. With no traffic, nothing on this card moves. */

const flowView = {
  // Set once a `request` event arrives. Until then the legacy per-event pulse
  // keeps an older gateway's card alive instead of leaving it dead.
  native: false,
  inFlight: null,
  timers: [],
  tally: { local: 0, delegated: 0, failed: 0 },
};

const FLOW_PATHS = {
  worker: { nodes: ["harness", "gateway", "worker"], edges: ["gateway", "worker"], label: "worker answered · stayed local", kind: "local" },
  tool: { nodes: ["harness", "gateway", "worker"], edges: ["gateway", "worker"], label: "tool relay · stayed local", kind: "local" },
  private: { nodes: ["harness", "gateway", "worker"], edges: ["gateway", "worker"], label: "private · nothing left the machine", kind: "local" },
  helped: { nodes: ["harness", "gateway", "worker"], edges: ["gateway", "worker"], label: "borrowed instruction applied locally", kind: "local" },
  delegated: { nodes: ["harness", "gateway", "worker", "gate", "remote"], edges: ["gateway", "worker", "gate", "remote"], label: "brief written by the worker crossed", kind: "delegated" },
  error: { nodes: ["harness", "gateway"], edges: ["gateway"], label: "request failed", kind: "failed" },
  cancelled: { nodes: ["harness", "gateway"], edges: ["gateway"], label: "client disconnected", kind: "failed" },
};

// Only for a gateway that predates `request` events (an older wheel on the
// same machine). The current path never consults this table.
const LEGACY_FLOW = {
  text: "worker", ask_sent: "worker", ask_result: "worker", ask_rejected: "worker",
  knowledge_hit: "worker", privacy_sanitized: "gate", delegation_sent: "delegation",
  delegation_result: "remote", fallback: "worker", error: "gateway",
  quota_skip: "remote", budget_skip: "remote",
};
const LEGACY_PATHS = {
  worker: { nodes: ["harness", "gateway", "worker"], edges: ["gateway", "worker"], label: "local worker answered", kind: "local" },
  gate: { nodes: ["worker", "gate"], edges: ["gate"], label: "privacy gate checked the brief", kind: "delegated" },
  remote: { nodes: ["remote"], edges: ["remote"], label: "remote answered", kind: "delegated" },
  delegation: { nodes: ["gate", "remote"], edges: ["gate", "remote"], label: "a brief written by the worker crossed", kind: "delegated" },
  gateway: { nodes: ["harness", "gateway"], edges: ["gateway"], label: "request failed", kind: "failed" },
};

function flowEl() { return $("flow"); }

function flowClear() {
  const el = flowEl();
  if (!el) return;
  el.querySelectorAll(".flow-node.hot, .flow-edge.hot, .flow-node.lit, .flow-edge.lit")
    .forEach((node) => node.classList.remove("hot", "lit"));
}

function flowPaint(spec, cls) {
  const el = flowEl();
  if (!el) return;
  for (const name of spec.nodes) {
    const node = el.querySelector(`[data-flow="${name}"]`);
    if (node) node.classList.add(cls);
  }
  for (const edge of spec.edges) {
    const node = el.querySelector(`[data-edge="${edge}"]`);
    if (node) node.classList.add(cls);
  }
}

function flowLabel(text) {
  const el = $("flow-state");
  if (el) el.textContent = text;
}

function flowTally(key) {
  if (key && flowView.tally[key] !== undefined) flowView.tally[key] += 1;
  const el = $("flow-tally");
  if (!el) return;
  const t = flowView.tally;
  const total = t.local + t.delegated + t.failed;
  el.textContent = total === 0
    ? "no requests yet this session"
    : `${t.local} local · ${t.delegated} delegated · ${t.failed} failed`;
}

function flowStop() {
  flowView.timers.forEach(clearTimeout);
  flowView.timers = [];
}

function flowLater(fn, ms) {
  flowView.timers.push(setTimeout(fn, ms));
}

function fmtMs(ms) {
  const n = Number(ms);
  if (!Number.isFinite(n)) return "";
  return n < 1000 ? `${Math.round(n)} ms` : `${(n / 1000).toFixed(1)} s`;
}

// A real request arrived: it is in flight until its own end event lands.
function flowStart(d) {
  flowView.native = true;
  flowView.inFlight = d.taskId || null;
  flowStop();
  flowClear();
  flowPaint({ nodes: ["harness", "gateway"], edges: ["gateway"] }, "hot");
  const what = d.turn === "tool" ? "tool relay" : d.private ? "the private turn" : "one worker turn";
  flowLabel(`processing · ${what}`);
}

// The same request finished: show exactly where it went, then go quiet.
function flowEnd(d) {
  flowView.native = true;
  flowView.inFlight = null;
  const spec = FLOW_PATHS[d.path] || FLOW_PATHS.worker;
  flowStop();
  flowClear();
  flowPaint(spec, "hot");
  let text = spec.label;
  if (d.path === "delegated") {
    const who = [d.provider, d.model].filter(Boolean).join("/");
    text = `delegated → ${who || "remote"}${d.elapsedMs ? " · " + fmtMs(d.elapsedMs) : ""}`;
  } else if (d.path === "worker" || d.path === "tool") {
    const tok = d.tokensOut ? ` · ${d.tokensOut} tok out` : "";
    text = `${d.path === "tool" ? "tool relay" : "worker answered"} · ${fmtMs(d.elapsedMs) || "0 ms"}${tok}`;
  } else if (d.path === "error") {
    text = `failed${d.status ? " · HTTP " + d.status : ""}`;
  }
  flowLabel(text);
  flowTally(spec.kind);
  // Settle: motion stops, the path stays readable for a few seconds, then dims.
  flowLater(() => {
    const el = flowEl();
    if (!el) return;
    el.querySelectorAll(".flow-node.hot, .flow-edge.hot").forEach((node) => {
      node.classList.remove("hot");
      node.classList.add("lit");
    });
  }, 1400);
  flowLater(() => { flowClear(); flowLabel("idle · waiting for traffic"); }, 7000);
}

function flowLegacy(ev) {
  if (flowView.native) return;
  const spec = LEGACY_PATHS[LEGACY_FLOW[ev.type]];
  if (!spec) return;
  flowStop();
  flowClear();
  flowPaint(spec, "hot");
  flowLabel(spec.label);
  flowTally(spec.kind);
  flowLater(() => { flowClear(); flowLabel("idle · waiting for traffic"); }, 2400);
}

// Every SSE frame goes through here. Events are not just console decoration:
// cost summaries patch the KPIs immediately, privacy events mark the audit log
// dirty, and delegation traffic refreshes status without waiting for the poll.
function handleEvent(ev) {
  state.lastEvent = ev;
  if (chat.evWindow) chat.evWindow.push(ev);
  pushEvent(ev);
  if (ev.type === "request") {
    const d = ev.data || {};
    if (d.phase === "start") {
      flowStart(d);
    } else {
      flowEnd(d);
      // A turn that logged calls moved the durable totals.
      markDirty("usage");
    }
  } else {
    flowLegacy(ev);
  }
  const d = ev.data || {};
  switch (ev.type) {
    case "cost_update":
      // One entry per model call lands in the request log, so the durable
      // totals the Usage tab reads have moved too.
      markDirty("usage");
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
  const w = activeWorker();
  const loaded = w.status === "loaded";
  const worker = (st && st.worker) || {};
  // Two scopes, and they used to be shown as if they were one: the in-memory
  // tracker is this process only (every restart zeroed it), while the request
  // log is the durable record the Usage tab reads. The card now leads with the
  // log — the number a person expects "Calls" to mean — and names the session
  // beside it so a restart does not look like lost traffic.
  const session = (st && st.cost) || {};
  const sessionTotal = session.total || {};
  const log = (state.usage && state.usage.totals) || null;
  const calls = log ? (log.workerCalls || 0) + (log.remoteCalls || 0) : (sessionTotal.calls || 0);
  const tIn = log ? (log.workerTokensIn || 0) + (log.remoteTokensIn || 0) : sessionTotal.tokensIn || 0;
  const tOut = log ? (log.workerTokensOut || 0) + (log.remoteTokensOut || 0) : sessionTotal.tokensOut || 0;
  const spend = log ? log.remoteCost || 0 : sessionTotal.cost || 0;
  const since = log ? ` · session ${fmtNum(sessionTotal.calls)}` : "";
  const ws = wstate(w);
  const title = workerTitle(w);
  wrap.innerHTML = `
    <div class="kpi">
      <span class="k">Worker</span>
      <span class="v"><span class="dot ${ws.cls}" style="display:inline-block;vertical-align:middle;margin-right:8px"></span>${esc(shortModel(title))}<small>${loaded ? "" : " · " + ws.label}</small></span>
      <span class="s">${esc(w.provider || "local")} · ctx ${w.nCtx ?? w.contextMax ?? "none"}</span>
    </div>
    <div class="kpi">
      <span class="k">Requests</span>
      <span class="v">${fmtNum(log && Number.isFinite(log.requests) ? log.requests : calls)}</span>
      <span class="s">${fmtNum(calls)} model calls${since}</span>
    </div>
    <div class="kpi">
      <span class="k">Tokens</span>
      <span class="v">${fmtNum(tIn + tOut)}</span>
      <span class="s">${fmtNum(tIn)} in · ${fmtNum(tOut)} out</span>
    </div>
    <div class="kpi">
      <span class="k">Spend</span>
      <span class="v">${fmtMoney(spend)}</span>
      <span class="s">${fmtDur((worker.avgLatencyMs) || ((session.worker || {}).avgLatencyMs) || 0)} avg worker</span>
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

// The runner snapshot and the router status describe the same worker from two
// angles: the snapshot knows the configured model/baseUrl, the status knows
// whether the router can actually use it. Merge them, status winning — a
// stopping runner must not make the header say "down" over a ready worker.
function activeWorker() {
  const snap = (state.snap && state.snap.worker) || {};
  const status = (state.status && state.status.worker) || {};
  return { ...snap, ...status };
}

function wstate(w) {
  const raw = String((w && w.status) || "not-loaded");
  const map = {
    loaded: ["live", "live"],
    ready: ["live", "live"],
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
  return w.activeModel || w.modelPath || w.modelId || "no worker";
}

function kvHtml(rows) {
  return `<div class="kv-grid">${rows
    .map(([k, v]) => `<div class="kv"><span>${k}</span><b>${v}</b></div>`)
    .join("")}</div>`;
}

function renderNextAction() {
  const el = $("ov-next");
  if (!el) return;
  const st = state.status || {};
  const w = activeWorker();
  const loaded = w.status === "loaded" || w.status === "ready";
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
  const w = activeWorker();
  const ws = wstate(w);
  renderNextAction();
  $("ov-worker-sub").innerHTML = `<span class="dot ${ws.cls}" style="display:inline-block;vertical-align:middle;margin-right:6px"></span>${ws.label}`;
  $("ov-worker").innerHTML = kvHtml([
    ["state", esc(w.status || "not-loaded") + (!w.alive && !["ready", "loaded", "not-loaded"].includes(String(w.status)) ? " · endpoint unreachable" : "")],
    ["provider", esc(w.provider || "none")],
    ["configured model", esc(w.modelPath || "none")],
    ["active model", esc(w.activeModel || "none")],
    ["ctx", esc(w.nCtx ?? "none")],
    ["gpu layers", esc(w.nGpuLayers ?? "none")],
    ["base url", esc(w.baseUrl || "none")],
  ]);

  const hw = s.hardware || {};
  const hwRows = [
    ["cpu", `${hw.cpuCores || "?"} cores`],
    ["memory", `${hw.memGb || "?"} GB`],
  ];
  if (hw.gpu) hwRows.push(["gpu", `${esc(hw.gpuName || "?")} · ${hw.gpuMemoryGb}GB vram`]);
  hwRows.push(["models dir", esc(s.modelsDir || "none")]);
  $("ov-hw").innerHTML = kvHtml(hwRows);
}

function renderRemotes() {
  const st = state.status;
  const wrap = $("ov-remotes");
  if (!st || !st.providers || !st.providers.length) {
    wrap.innerHTML = `<div class="kv-grid"><div class="kv"><span>pool</span><b>none configured</b></div></div>`;
    return;
  }
  wrap.innerHTML = `<div class="kv-grid">` + st.providers.map((p) =>
    `<div class="kv"><span>${esc(p.name)} <span class="badge">${esc(p.type || "?")}</span></span>` +
    `<b>${p.models && p.models.length ? fmtNum(p.models.length) + " models · default " + esc((p.defaultModel || "none").split("/").pop()) : "no models"}</b></div>`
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
    rows.push(`<div class="kv"><span>targets</span><b>none, all local</b></div>`);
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
    ${rows || '<div class="note">No targets yet. Add one.</div>'}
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
    toastOnce("routing", targets.length ? "routing saved (" + targets.length + ")" : "routing saved, all local");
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
          <span>${fmtNum(q.used)} / ${fmtNum(q.limit)} · resets ${esc(q.resetsAt || "none")}</span>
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
  const worker = activeWorker();
  const ws = wstate(worker);
  // "loaded" means the host answered, not that it can serve: a reachable Ollama
  // with no model picked is idle, and saying "live" would overclaim.
  const hasModel = !!(worker.activeModel || worker.modelPath || worker.modelId);
  const workerLabel = hasModel ? shortModel(workerTitle(worker)) : "no model";
  const workerState = hasModel ? ws.label : "idle";
  const workerDot = hasModel ? ws.cls : "down";
  const hw = s.hardware || {};
  const st = state.status || {};
  const chips = [];
  chips.push(
    `<span class="hchip big"><span class="dot ${workerDot}"></span><b>${esc(workerLabel)}</b><i>${workerState}</i></span>`
  );
  const remotes = (st.providers || []).length;
  chips.push(
    `<span class="hchip" title="${remotes ? "remote providers configured" : "no remote providers, the worker handles everything"}">remotes <b>${remotes}</b></span>`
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
  // The rail's footer is the always-visible version of the worker state; the
  // header chips are the first thing to disappear on a narrow screen.
  const sideDot = $("side-dot");
  if (sideDot) sideDot.className = "dot " + workerDot;
  const sideText = $("side-status-text");
  if (sideText) sideText.textContent = "worker " + workerState;
}

function renderBottom() {
  const s = state.snap;
  if (!s) return;
  const hw = s.hardware || {};
  const parts = [];
  if (hw.gpu) parts.push(`gpu <b>${esc(hw.gpuName || "?")}</b> · ${hw.gpuMemoryGb}GB vram`);
  parts.push(`cpu <b>${hw.cpuCores || "?"}</b> · ${hw.memGb || "?"}GB ram`);
  parts.push(`models dir <b>${esc(s.modelsDir || "none")}</b>`);
  $("hw").innerHTML = `hw · ${parts.join(" · ")}`;
  $("ro").textContent = s.readOnly ? "read only gateway: config and model ops disabled" : "";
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
      <td>${esc(m.quant || "none")}</td>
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
    toast("that model is the loaded worker. Load a different one first.");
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
    wrap.innerHTML = `<span class="task" style="color:var(--faint)">Idle. No downloads in progress.</span>`;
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
      ["endpoint", r.endpoint ? `<code>${esc(r.endpoint)}</code>` : "none"],
      ["models", String(r.modelCount || 0) + " on disk"],
    ];
    if (r.target) rows.unshift(["for", r.target === "server" ? "servers / cloud GPU boxes" : r.target === "laptop" ? "laptops / local" : String(r.target)]);
    if (r.version) rows.push(["version", esc(r.version)]);
    if (r.latencyMs != null) rows.push(["probe", r.latencyMs + " ms round trip"]);
    if (r.probeError) rows.push(["probe error", `<span class="bad">${esc(r.probeError)}</span>`]);
    if (r.loadedModels && r.loadedModels.length) {
      rows.push(["loaded", r.loadedModels.map((m) => esc(typeof m === "string" ? m : m.name || m.id || "")).join(", ")]);
    }
    const acts = [];
    if (!readOnly) {
      if (r.id === "vllm" || r.id === "llama.cpp") {
        if (r.running) acts.push(`<button class="btn ghost sm" data-runner-stop="${esc(r.id)}">stop server</button>`);
        acts.push(`<button class="btn ghost sm" data-log="${esc(r.id)}">log</button>`);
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
      : out.note || "no log yet. It is written when a worker is launched from here";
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
    // Prefill the endpoint editor with what the gateway is using, so changing
    // a dead tunnel is an edit-and-connect, not typing a URL from memory.
    const urlEl = $("wc-url");
    const modelEl = $("wc-model");
    if (urlEl && !urlEl.value) urlEl.value = out.baseUrl || "";
    if (modelEl && !modelEl.value) modelEl.value = out.current || "";
    const hostNote = $("wc-current");
    if (hostNote) hostNote.textContent = out.baseUrl || "not set";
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
    // Host data arrives after the snapshot: repaint the hero so "Now" never
    // contradicts which host it is describing.
    renderWorker();
    renderWorkerStats();
  } catch (err) {
    toastOnce("worker-host", "worker host: " + String(err.message || err));
  }
}

$("worker-empty-setup").addEventListener("click", () => $("setup-btn").click());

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
    toastOnce("worker-host-pull", "pulling " + model + ". This can take a few minutes");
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
  // The host card only exists to switch models on a host that accepts it
  // (Ollama); on a fixed host it is dead controls, so it stays out of the way.
  const hostBlock = $("worker-host-block");
  if (hostBlock) hostBlock.classList.toggle("hidden", !host.switchable);
  const loadBlock = $("worker-load-block");
  if (loadBlock) loadBlock.classList.toggle("hidden", host.host !== "llama.cpp");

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

  // Who is answering, where, and whether it can answer at all. `status` can be
  // "loaded" while no model is selected (a reachable host with nothing to
  // serve), so model presence — not status — decides what the tab claims.
  const model = w.activeModel || w.modelPath || "";
  const ws = wstate(w);
  const hostName = host.host || w.provider || "local";
  $("worker-hero-model").textContent = model || "No model selected";
  $("worker-hero-meta").textContent = [
    hostName + " host",
    host.baseUrl || w.baseUrl || "",
    "ctx " + (w.nCtx ?? w.contextMax ?? "none"),
  ].filter(Boolean).join(" · ");
  $("worker-hero-host").textContent = hostName;
  $("worker-hero-dot").className = "dot " + (model ? ws.cls : "down");
  $("worker-hero-state").textContent = model ? ws.label : "no model";
  $("worker-live-chip").innerHTML =
    `<span class="dot ${model ? ws.cls : "down"}"></span>` +
    `<b>${esc(model ? ws.label : "no model")}</b>` +
    `<i>${esc(hostName)}</i>`;

  // Guidance replaces a grid of empty controls; it disappears the moment a
  // model is selected, because at that point the tab has something to say.
  const empty = $("worker-empty");
  if (empty) empty.classList.toggle("hidden", !!model);
}

function renderWorkerStats() {
  const st = state.status;
  const wrap = $("worker-stats");
  const sw = state.snap && state.snap.worker ? state.snap.worker : null;
  if (!st || !st.worker) {
    wrap.innerHTML = kvHtml([
      ["state", "no worker"],
      ["model", "none"],
      ["memory", "—"],
      ["context", "—"],
      ["tokens out", "—"],
      ["avg latency", "—"],
    ]);
    return;
  }
  const w = st.worker;
  const ws = wstate(sw);
  const noModel = !w.modelId && !(sw && (sw.activeModel || sw.modelPath));
  let stateRow = sw ? esc(sw.status) : esc(w.status || "none");
  if (w.error) stateRow = "unreachable: " + esc(String(w.error).slice(0, 80));
  else if (noModel) stateRow = "no model";
  else if (sw && !sw.alive && !["ready", "loaded"].includes(String(sw.status))) stateRow += " · endpoint unreachable";
  wrap.innerHTML = kvHtml([
    ["state", stateRow],
    ["memory", (w.memoryUsageMb || 0) + " MB"],
    ["context", `${w.contextUsed || 0} / ${w.contextMax || "none"}`],
    ["tokens out", fmtNum(w.totalTokensGenerated)],
    ["avg latency", fmtDur(w.avgLatencyMs)],
    ["model", esc(w.modelId || (sw && (sw.activeModel || sw.modelPath)) || "none")],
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
  const nCtx = Number($("worker-ctx").value || 0);
  if (nCtx > 0) payload.nCtx = nCtx;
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
  lastMdRender: 0,
  //: Follow the tail while tokens stream, until the reader scrolls away. A
  //: remote answer can be thousands of tokens; pinning the view to the bottom
  //: makes reading an earlier part impossible while it is still arriving.
  follow: true,
};

// The select is rebuilt from the catalog /v1/models serves to clients, so the
// dashboard can only offer ids the gateway would actually route — and it picks
// up new providers/workers without a page reload.
function renderChatModels() {
  const sel = $("chat-model");
  if (!sel) return;
  const prev = sel.value;
  const entries = [{ id: "router", label: "router (auto, worker first)" }];
  const w = (state.snap && state.snap.worker) || {};
  if (w.activeModel) entries.push({ id: "local", label: "local worker: " + w.activeModel });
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
  else if (r.route === "guide") bits.push(`<span class="rchip remote">guide · ${esc(r.provider || "?")}/${esc(modelName)}</span>`);
  else if (r.route === "worker") bits.push(`<span class="rchip worker">worker · ${esc(modelName)}</span>`);
  else if (r.route === "fallback") bits.push(`<span class="rchip fallback">stayed local${r.reason ? ": " + esc(r.reason) : ""}</span>`);
  else if (r.route === "error") bits.push(`<span class="rchip error">failed${r.reason ? ": " + esc(r.reason) : ""}</span>`);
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
    if (ev.type === "ask_sent" && d.provider) {
      out.route = "guide";
      out.provider = d.provider;
      out.model = d.model || "";
    } else if (ev.type === "delegation_sent" && d.provider) {
      out.route = "remote";
      out.provider = d.provider;
      out.model = d.model || "";
      // The brief is the question the worker wrote for the specialist. Shown
      // with the answer so a delegated turn reads as a conversation, not an
      // unexplained jump.
      if (d.reason) out.brief = d.reason;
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
  // A rebuild must not move the reader. If they are following the tail, land at
  // the newest message; otherwise keep the viewport where it was.
  const follow = chat.follow;
  const previousTop = box.scrollTop;
  box.innerHTML = "";
  if (!chat.msgs.length) {
    const empty = document.createElement("div");
    empty.className = "chat-empty";
    empty.textContent = "No messages yet. Send a request. Each answer shows the route it took.";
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
    const isUser = m.role === "user";
    body.className = "msg-body" + (isUser ? "" : " md");
    if (isUser) body.textContent = m.content;
    else body.innerHTML = renderMarkdown(m.content);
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
      if (m.route.brief) {
        const brief = document.createElement("details");
        brief.className = "msg-brief";
        const head = document.createElement("summary");
        head.textContent = "delegation query";
        const body = document.createElement("p");
        body.textContent = m.route.brief;
        brief.append(head, body);
        el.appendChild(brief);
      }
    }
    box.appendChild(el);
  }
  box.scrollTop = follow ? box.scrollHeight : previousTop;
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
  chat.lastMdRender = 0;
  chat.thread.push({ role: "user", content: text });
  // Sending a message means the reader wants the answer: re-arm the tail
  // follow, even if they had scrolled back into history.
  chat.follow = true;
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
      showTokenModal("token rejected. try again");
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
        if (bodyEl) {
          // Format while it streams, but not once per token: a remote answer
          // can be thousands of characters and re-parsing per chunk is waste.
          const nowRender = performance.now();
          if (nowRender - chat.lastMdRender > 120) {
            bodyEl.innerHTML = renderMarkdown(answer);
            chat.lastMdRender = nowRender;
          }
        }
        if (metaEl) metaEl.textContent = "streaming…";
        if (chat.follow) box.scrollTop = box.scrollHeight;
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
    // The final chunk's route summary is authoritative; the event window fills
    // in the brief if this gateway's summary did not carry it.
    const eventRoute = routeFromEvents(evWindow);
    const route = outfall ? { ...(eventRoute || {}), ...outfall } : eventRoute;
    if (route && !route.brief && eventRoute && eventRoute.brief) route.brief = eventRoute.brief;
    chat.msgs[chat.msgs.length - 1].route = route;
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
  chat.follow = true;
  renderChatLog();
  renderChatSendBtn();
});
// Follow the tail only while the reader is at the tail. Scrolling up during a
// long remote answer has to stay where the reader put it.
$("chat-log").addEventListener(
  "scroll",
  () => {
    const box = $("chat-log");
    chat.follow = box.scrollHeight - box.scrollTop - box.clientHeight < 48;
  },
  { passive: true }
);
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
  brief_incomplete: "brief", request: "request",
  context_compacted: "context",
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
    case "delegation_result": return `${esc(d.summary || "done")}${d.success ? "" : ": FAILED"}`;
    case "context_compacted": {
      const bits = [];
      if (d.droppedMessages) bits.push(`${d.droppedMessages} msg dropped`);
      if (d.compactedResults) bits.push(`${d.compactedResults} result${d.compactedResults === 1 ? "" : "s"} bounded`);
      if (d.compactedTools) bits.push("schemas shortened");
      if ((d.prunedTools || []).length) bits.push(`${d.prunedTools.length} tool(s) narrowed`);
      const what = bits.join(" · ") || "state prepared";
      return `worker context ${d.estimatedTokens}/${d.budgetTokens} tokens · ${esc(what)}`;
    }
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
        return `${what}: attached ${d.attachedChars || 0} chars of material${cut}`;
      }
      return `${what}: worker asked to rewrite it`;
    }
    case "request": {
      if (d.phase === "start") {
        const what = d.turn === "tool" ? "tool relay" : d.private ? "private turn" : "one worker turn";
        return `started · ${what}`;
      }
      const who = [d.provider, d.model].filter(Boolean).join("/");
      const ms = fmtMs(d.elapsedMs);
      return `${esc(d.path || "end")}${who ? " → " + esc(who) : ""}${ms ? " · " + esc(ms) : ""}`;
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
      ? `<div class="empty">Nothing matches this filter. <button class="btn ghost sm" id="ev-reset">show all ${state.events.length}</button></div>`
      : `<div class="empty">Waiting for traffic. Chat or hit the API. Events show up here.</div>`;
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
      showTokenModal("token rejected. try again");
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
      <td class="model-id">${esc(e.taskId || "none")}</td>
      <td>${esc(e.targetProvider || "none")}<span style="color:var(--faint)">/${esc(e.targetModel || "?")}</span></td>
      <td><span class="outcome ${outcomeClass(e.outcome)}">${esc(e.outcome || "none")}</span></td>
      <td>${hits ? `<span class="badge">${esc(hits)}</span>` : "none"}</td>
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
    " delegate · avg complexity " + (typeof s.avgComplexity === "number" ? s.avgComplexity.toFixed(2) : "none") +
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
      <td style="white-space:nowrap">${typeof inferred.score === "number" ? inferred.score.toFixed(2) : "none"}${declared ? " · declared" : ""}</td>
      <td class="model-id">${esc((inferred.signals || []).join(", ") || "none")}</td>
      <td><span class="badge">${esc(d.mode || "?")}</span></td>
      <td>${esc(d.reason || "none")}</td>
      <td>${esc(o.kind || "none")}${o.recovered ? " · after failure" : ""}${o.latencyMs != null ? " · " + o.latencyMs + " ms" : ""}</td>
      <td style="white-space:nowrap">${x.tier ? esc(x.tier) + " · " + (x.chars || 0) + " chars · " + pct(x.keptFraction) : "none"}</td>
      <td>${lesson.candidate ? '<span class="badge">' + esc(lesson.state || "candidate") + "</span>" : "none"}</td>`;
    rows.appendChild(tr);
  }
}

$("decisions-refresh").addEventListener("click", loadDecisions);

/* ------------------------------------------------------------- crossings */

/* ------------------------------------------------------------- usage tab */

async function loadUsage(quiet, force) {
  try {
    const out = await api("/api/usage?days=14&hours=24");
    if (!out) return;
    // Same rule as the other pollers: identical totals do not need a repaint.
    // `force` is for the refresh button, where a click must visibly do something.
    const sig = JSON.stringify(out);
    if (!force && sig === state.usageSig) return;
    state.usageSig = sig;
    state.usage = out;
    renderUsage();
    // The overview's Calls/Tokens/Spend read these durable totals, so a
    // refresh here has to repaint them too.
    renderKpis();
  } catch (err) {
    if (!quiet) toastOnce("usage", "usage: " + String(err.message || err));
  }
}

function fmtMoney(v) {
  if (typeof v !== "number") return "none";
  if (v && Math.abs(v) < 1) return "$" + v.toFixed(4);
  return "$" + v.toFixed(2);
}

function renderUsage() {
  const u = state.usage || {};
  const t = u.totals || {};
  const providers = Object.entries(u.providers || {});
  // KPIs read like the overview's: one row, the four numbers a person asks first.
  // Requests first: that is the number a person means when they ask how much
  // they used it. Model calls are the second row, because one delegated turn
  // can make several.
  const callCount = (t.workerCalls ?? 0) + (t.remoteCalls ?? 0);
  const turnCount = Number.isFinite(t.requests) ? t.requests : callCount;
  $("usage-kpis").innerHTML = `
    <div class="kpi"><span class="k">Requests</span><span class="v">${fmtNum(turnCount)}</span><span class="s">turns served · ${fmtNum(t.errors ?? 0)} failed</span></div>
    <div class="kpi"><span class="k">Model calls</span><span class="v">${fmtNum(callCount)}</span><span class="s">${fmtNum(t.workerCalls ?? 0)} local · ${fmtNum(t.remoteCalls ?? 0)} remote</span></div>
    <div class="kpi"><span class="k">Tokens</span><span class="v">${fmtNum((t.workerTokensIn ?? 0) + (t.workerTokensOut ?? 0) + (t.remoteTokensIn ?? 0) + (t.remoteTokensOut ?? 0))}</span><span class="s">in/out across both tiers</span></div>
    <div class="kpi"><span class="k">Remote cost</span><span class="v">${esc(fmtMoney(t.remoteCost ?? 0))}</span><span class="s">local turns are free by design</span></div>`;
  // The ratios describe now: 24h by default (the API's window), not the log's
  // whole history. The trend table still lists the daily buckets it has.
  $("usage-range").textContent = u.hours ? "last " + u.hours + "h" : "all time";
  renderUsageChart(u);
  renderUsageDonut(u);
  renderUsageProviderBars(u);
  // Name the scope: the tab's totals span the log's window, the overview's
  // session number is this process. Saying both stops them reading as a
  // contradiction after a restart.
  const sessionCalls = (((state.status || {}).cost || {}).total || {}).calls || 0;
  const scope = sessionCalls ? ` · this session: ${fmtNum(sessionCalls)} calls` : "";
  $("usage-summary").textContent =
    (u.path && u.path !== "null.requests.jsonl" ? "log: " + u.path : "no request log configured") + scope;
  $("usage-count").textContent = providers.length + " provider" + (providers.length === 1 ? "" : "s");
  $("usage-empty").classList.toggle("hidden", providers.length > 0);
  const rows = $("usage-rows");
  rows.innerHTML = "";
  for (const [name, p] of providers) {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td class="model-id">${esc(name)}</td>
      <td>${fmtNum(p.calls ?? 0)}</td>
      <td>${(p.failed ?? 0) > 0 ? `<span class="badge">${fmtNum(p.failed)}</span>` : "none"}</td>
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
      <td class="model-id" style="white-space:nowrap">${esc(point.day || "none")}</td>
      <td>${fmtNum(point.calls ?? 0)}</td>
      <td style="white-space:nowrap">${fmtNum(point.tokens ?? 0)}</td>
      <td style="width:42%">
        <span class="trend-bar" style="width:${width.toFixed(1)}%"></span>
      </td>`;
    tbody.appendChild(tr);
  }
}

function renderUsageChart(u) {
  const el = $("usage-chart");
  if (!el) return;
  const trend = u.trend || [];
  if (!trend.length) {
    el.innerHTML = '<div class="chart-empty">No requests logged yet.<br>A turn appears here as soon as one finishes.</div>';
    return;
  }
  const W = 760, H = 226, ml = 44, mr = 16, mt = 14, mb = 30;
  const plotW = W - ml - mr, plotH = H - mt - mb;
  const maxTokens = Math.max(1, ...trend.map((p) => p.tokens || 0));
  const maxCalls = Math.max(1, ...trend.map((p) => p.calls || 0));
  const step = trend.length > 1 ? plotW / (trend.length - 1) : plotW;
  const barW = Math.max(5, Math.min(30, (plotW / Math.max(1, trend.length)) * 0.52));
  const xAt = (i) => ml + (trend.length > 1 ? step * i : plotW / 2);
  const yTokens = (v) => mt + plotH - ((v || 0) / maxTokens) * plotH;
  const yCalls = (v) => mt + plotH - ((v || 0) / maxCalls) * plotH;
  const parts = [];
  for (let i = 0; i <= 4; i++) {
    const y = mt + (plotH * i) / 4;
    const val = Math.round(maxTokens * (1 - i / 4));
    parts.push(`<line class="grid-line" x1="${ml}" y1="${y}" x2="${W - mr}" y2="${y}" stroke="rgba(128,128,128,.22)" stroke-width="1"/>`);
    parts.push(`<text class="axis" x="${ml - 7}" y="${y + 3}" text-anchor="end" fill="#9ca3af">${fmtNum(val)}</text>`);
  }
  trend.forEach((p, i) => {
    const x = xAt(i) - barW / 2;
    const h = Math.max(0, mt + plotH - yTokens(p.tokens));
    parts.push(
      `<rect class="chart-bar" x="${x.toFixed(1)}" y="${(mt + plotH - h).toFixed(1)}" width="${barW.toFixed(1)}" height="${h.toFixed(1)}" rx="3" fill="#e56a4a" style="animation-delay:${i * 28}ms"><title>${esc(p.day)} · ${fmtNum(p.tokens)} tokens · ${fmtNum(p.calls)} calls</title></rect>`
    );
  });
  const points = trend.map((p, i) => `${xAt(i).toFixed(1)},${yCalls(p.calls).toFixed(1)}`).join(" ");
  parts.push(`<polyline class="chart-line" points="${points}" fill="none" stroke="#3b82f6" stroke-width="2"/>`);
  trend.forEach((p, i) => {
    parts.push(
      `<circle class="chart-dot" cx="${xAt(i).toFixed(1)}" cy="${yCalls(p.calls).toFixed(1)}" r="3" fill="#3b82f6"><title>${esc(p.day)} · ${fmtNum(p.calls)} calls</title></circle>`
    );
    const show = trend.length <= 8 || i % 2 === 0 || i === trend.length - 1;
    if (show) {
      const day = String(p.day || "").slice(5);
      parts.push(`<text class="axis" x="${xAt(i).toFixed(1)}" y="${H - 8}" text-anchor="middle" fill="#9ca3af">${esc(day)}</text>`);
    }
  });
  el.innerHTML =
    `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="Daily tokens and calls">${parts.join("")}</svg>` +
    '<div class="chart-legend"><span><i class="legend-bar"></i>tokens / day</span><span><i class="legend-line"></i>calls / day</span></div>';
}

function renderUsageDonut(u) {
  const el = $("usage-donut");
  if (!el) return;
  const t = u.totals || {};
  const local = Number(t.workerCalls || 0);
  const remote = Number(t.remoteCalls || 0);
  const total = local + remote;
  if (!total) {
    el.innerHTML = '<div class="chart-empty">No turns recorded yet.<br>The split appears after the first request.</div>';
    return;
  }
  const r = 62, c = 2 * Math.PI * r;
  const localLen = (local / total) * c;
  const remoteLen = (remote / total) * c;
  const pctLocal = Math.round((local / total) * 100);
  el.innerHTML = `
    <svg class="donut" viewBox="0 0 160 160" role="img" aria-label="Local versus remote calls">
      <circle class="donut-track" cx="80" cy="80" r="${r}" fill="none" stroke="rgba(128,128,128,.22)" stroke-width="14"/>
      <circle class="donut-local" cx="80" cy="80" r="${r}" fill="none" stroke="#e56a4a" stroke-width="14" stroke-linecap="round" stroke-dasharray="${localLen.toFixed(2)} ${(c - localLen).toFixed(2)}" transform="rotate(-90 80 80)"/>
      <circle class="donut-remote" cx="80" cy="80" r="${r}" fill="none" stroke="#3b82f6" stroke-width="14" stroke-linecap="round" stroke-dasharray="${remoteLen.toFixed(2)} ${(c - remoteLen).toFixed(2)}" stroke-dashoffset="${(-localLen).toFixed(2)}" transform="rotate(-90 80 80)"/>
      <text class="donut-center" x="80" y="78" text-anchor="middle" font-size="24" fill="#0a0a0a">${fmtNum(total)}</text>
      <text class="donut-sub" x="80" y="94" text-anchor="middle" fill="#6b7280">calls</text>
    </svg>
    <div class="donut-legend">
      <div class="donut-row"><i class="donut-swatch local"></i>local calls <b>${fmtNum(local)} · ${pctLocal}%</b></div>
      <div class="donut-row"><i class="donut-swatch remote"></i>remote calls <b>${fmtNum(remote)} · ${100 - pctLocal}%</b></div>
      <div class="donut-row" style="color:var(--subtle)">remote cost <b>${esc(fmtMoney(t.remoteCost ?? 0))}</b></div>
    </div>`;
}

function renderUsageProviderBars(u) {
  const el = $("usage-provider-bars");
  if (!el) return;
  const t = u.totals || {};
  // The local worker is a tier, not an absence of one. Leaving it out made this
  // panel empty on the one machine that had done the most work.
  const rows = [];
  const workerCalls = Number(t.workerCalls || 0);
  if (workerCalls) {
    rows.push({
      name: "local worker",
      calls: workerCalls,
      tokensIn: Number(t.workerTokensIn || 0),
      tokensOut: Number(t.workerTokensOut || 0),
      cost: 0,
      failed: 0,
      local: true,
    });
  }
  for (const [name, p] of Object.entries(u.providers || {})) {
    rows.push({
      name,
      calls: Number(p.calls || 0),
      tokensIn: Number(p.tokensIn || 0),
      tokensOut: Number(p.tokensOut || 0),
      cost: Number(p.cost || 0),
      failed: Number(p.failed || 0),
      local: false,
    });
  }
  if (!rows.length) {
    el.innerHTML = '<div class="chart-empty" style="min-height:90px">No calls recorded yet. The first request appears here as it finishes.</div>';
    return;
  }
  const totalCalls = Math.max(1, rows.reduce((n, r) => n + r.calls, 0));
  el.innerHTML = rows
    .map((r) => {
      const share = r.calls / totalCalls;
      const width = Math.max(2, share * 100);
      return `<div class="pbar-row">
        <div class="pbar-head"><b>${esc(r.name)}</b><span>${fmtNum(r.tokensIn)} in · ${fmtNum(r.tokensOut)} out</span>
          <span class="pbar-num">${fmtNum(r.calls)} calls · ${(share * 100).toFixed(0)}%${r.failed ? " · " + r.failed + " failed" : ""} · ${r.local ? "free" : esc(fmtMoney(r.cost))}</span></div>
        <div class="pbar-track"><div class="pbar-fill${r.failed ? " bad" : ""}" style="width:${width.toFixed(1)}%"></div></div>
      </div>`;
    })
    .join("");
}

$("usage-refresh").addEventListener("click", () => loadUsage(false, true));

// Clearing the history is destructive, so it takes two clicks within five
// seconds. The endpoint behind it also requires x-confirm-danger, which means a
// stray form post cannot wipe the numbers even if this button is bypassed.
const usageClear = { armed: false, timer: null };
function armUsageClear(on) {
  const btn = $("usage-clear");
  if (!btn) return;
  usageClear.armed = on;
  btn.textContent = on ? "click again to clear" : "clear stats";
  btn.classList.toggle("danger", on);
  if (usageClear.timer) clearTimeout(usageClear.timer);
  if (on) usageClear.timer = setTimeout(() => armUsageClear(false), 5000);
}

$("usage-clear").addEventListener("click", async () => {
  if (state.snap && state.snap.readOnly) {
    toast("read only gateway: usage is view only");
    return;
  }
  if (!usageClear.armed) {
    armUsageClear(true);
    return;
  }
  armUsageClear(false);
  try {
    const out = await api("/api/usage/reset", {
      method: "POST",
      headers: { "x-confirm-danger": "true" },
    });
    state.usage = null;
    state.usageSig = null;
    await loadUsage(false, true);
    toast(out && out.archived ? "usage cleared. Previous log archived." : "usage cleared.");
  } catch (err) {
    toast("clear failed: " + String(err.message || err));
  }
});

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
  return typeof v === "number" ? (v * 100).toFixed(1) + "%" : "none";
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
      : "none";
    tr.innerHTML = `
      <td class="model-id" style="white-space:nowrap">${esc(fmtDateTime(r.timestamp))}</td>
      <td><span class="badge">${esc(r.event || "?")}</span></td>
      <td class="model-id">${esc(r.taskId || "none")}</td>
      <td>${esc(r.provider || "none")}<span style="color:var(--faint)">/${esc(r.model || "?")}</span></td>
      <td>${esc(pct(r.keptFraction))}</td>
      <td style="white-space:nowrap">${r.crossedChars || 0} / ${r.payloadChars || 0}</td>
      <td style="white-space:nowrap">${r.tokensCrossed || 0} vs ${r.tokensFull || 0}</td>
      <td style="white-space:nowrap">${esc(cost)}</td>
      <td>${r.ok === true ? "ok" : r.ok === false ? "failed" : "none"}${r.latencyMs != null ? " · " + r.latencyMs + " ms" : ""}</td>`;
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

/* ------------------------------------------------------------- settings form */

const SET_DEFAULTS = {
  knowledge: { dir: "~/.outfall/knowledge", topK: 3, maxNotes: 500, stalenessDays: 30 },
  teacher: { targets: [], maxAsksPerTask: 2, maxOutputTokens: 800, autoAsk: "off" },
  requestLog: { enabled: false, path: "" },
  decisionLog: { enabled: true, path: "" },
};

function setVal(id) {
  const el = $(id);
  return el ? el.value.trim() : "";
}
function setRaw(id) {
  const el = $(id);
  return el ? el.value : "";
}
function setNum(id, fallback) {
  const n = Number(setVal(id));
  return Number.isFinite(n) ? n : (fallback ?? 0);
}
function setInt(id, fallback) {
  const n = Math.trunc(setNum(id, fallback));
  return Number.isFinite(n) ? n : (fallback ?? 0);
}
function setBool(id) {
  const el = $(id);
  return !!(el && el.checked);
}
function setLines(id) {
  return setRaw(id).split(/[\n,]/).map((x) => x.trim()).filter(Boolean);
}
function setOptions(pairs, value) {
  return pairs
    .map(([v, label]) => `<option value="${esc(v)}"${String(v) === String(value ?? "") ? " selected" : ""}>${esc(label)}</option>`)
    .join("");
}
function setField(label, control, hint, cls) {
  return `<div class="set-field ${cls || ""}"><span>${esc(label)}</span>${control}${hint ? `<small class="set-hint">${hint}</small>` : ""}</div>`;
}
function setInput(id, value, type, placeholder) {
  return `<input id="${id}" type="${type || "text"}" value="${esc(value ?? "")}" placeholder="${esc(placeholder || "")}" spellcheck="false">`;
}
function setSwitch(id, checked, title, hint) {
  return `<label class="set-check"><input id="${id}" type="checkbox"${checked ? " checked" : ""}><span><b>${esc(title)}</b><small>${esc(hint)}</small></span></label>`;
}
function setSection(title, sub, body) {
  return `<section class="set-card"><div class="set-card-head"><h3>${esc(title)}</h3><p>${esc(sub)}</p></div><div class="set-card-body">${body}</div></section>`;
}

function targetRow(kind, target) {
  const t = target || {};
  const fallback = kind === "fallback";
  const pattern = fallback ? "" : `<input class="tgt-pattern" value="${esc(t.taskPattern || "")}" placeholder="task regex (optional)">`;
  const cost = fallback ? "" : `<input class="tgt-cost" type="number" min="0" step="0.01" value="${t.maxCost ?? ""}" placeholder="$/call">`;
  const iters = fallback ? "" : `<input class="tgt-iters" type="number" min="1" value="${t.maxIterations ?? ""}" placeholder="iters">`;
  return `<div class="tgt-row${fallback ? " fallback" : ""}">${pattern}
    <input class="tgt-provider" value="${esc(t.provider || "")}" placeholder="provider">
    <input class="tgt-model" value="${esc(t.model || "")}" placeholder="model">
    ${cost}${iters}
    <button type="button" class="tgt-del" data-del-target title="remove">×</button>
  </div>`;
}
function targetList(kind, rows) {
  return `<div class="tgt-block">
    <div class="tgt-list" id="set-targets-${kind}">${(rows || []).map((t) => targetRow(kind, t)).join("")}</div>
    <button type="button" class="tgt-add" data-add-target="${kind}">+ add ${kind === "fallback" ? "fallback" : "target"}</button>
  </div>`;
}

function applyReadOnly(readOnly) {
  const form = $("cfg-form");
  if (form) {
    form.setAttribute("aria-disabled", readOnly ? "true" : "false");
    form.querySelectorAll("input,select,textarea,button").forEach((el) => {
      el.disabled = readOnly;
    });
  }
  for (const id of ["cfg-save", "cfg-apply", "cfg-json-apply"]) {
    const el = $(id);
    if (el) el.disabled = readOnly;
  }
}

function renderSettings(cfg) {
  const wrap = $("cfg-form-fields");
  if (!wrap) return;
  state.cfgSettings = cfg;
  const local = cfg.local || {};
  const privacy = cfg.privacy || {};
  const delegation = cfg.delegation || {};
  const teacher = cfg.teacher || SET_DEFAULTS.teacher;
  const knowledge = cfg.knowledge || SET_DEFAULTS.knowledge;
  const style = cfg.style || {};
  const requestLog = cfg.requestLog || SET_DEFAULTS.requestLog;
  const decisionLog = cfg.decisionLog || SET_DEFAULTS.decisionLog;
  const providers = cfg.providers || [];

  const worker = setSection(
    "Worker",
    "The model that answers first. It takes one turn; the harness owns the loop.",
    `<div class="set-grid">
      ${setField("Provider", `<select id="set-local-provider">${setOptions([["completions", "llama.cpp — completion host"], ["openai", "OpenAI-compatible chat (vLLM / Ollama)"]], local.provider)}</select>`, "A templating host cannot relay tool calls.")}
      ${setField("Model path", setInput("set-local-model", local.modelPath, "text", "phi4-mini-instruct-q4_k_m.gguf"))}
      ${setField("Base URL", setInput("set-local-base", local.baseUrl, "text", "http://127.0.0.1:8899/v1"))}
      ${setField("Context size", setInput("set-local-ctx", local.nCtx, "number"))}
      ${setField("GPU layers", setInput("set-local-gpu", local.nGpuLayers ?? -1, "number"), "-1 offloads every layer the runtime can.")}
      ${setField("Grammar", setSwitch("set-local-grammar", local.grammar !== false, "Constrain a tools turn", "A malformed call cannot be sampled. Turn off only if the host rejects the grammar field."), "", "span2")}
    </div>`
  );

  const providerCards = providers.length
    ? providers
        .map(
          (p, i) => `<div class="set-provider">
        <div class="set-provider-head"><b>${esc(p.name)}</b><span class="badge">${esc(p.type)}</span>${p.enabled ? '<span class="badge">enabled</span>' : ""}</div>
        <div class="set-grid">
          ${setField("Type", `<select id="set-prov-${i}-type">${setOptions([["openai-compat", "OpenAI compatible"], ["anthropic", "Anthropic"]], p.type)}</select>`)}
          ${setField("Base URL", setInput(`set-prov-${i}-base`, p.baseUrl, "text", "https://api.example.com/v1"))}
          ${setField("Models (comma separated)", setInput(`set-prov-${i}-models`, (p.models || []).join(", ")))}
          ${setField("Default model", setInput(`set-prov-${i}-default`, p.defaultModel))}
          ${setField("Input $ / Mtok", setInput(`set-prov-${i}-in`, p.pricing?.inputPerMtok ?? 0, "number"))}
          ${setField("Output $ / Mtok", setInput(`set-prov-${i}-out`, p.pricing?.outputPerMtok ?? 0, "number"))}
          ${setField("API key", setInput(`set-prov-${i}-key`, "", "password", p.apiKeySet ? "set, leave blank to keep" : "not set"))}
          ${setField("State", setSwitch(`set-prov-${i}-enabled`, p.enabled, "Enabled", "Off keeps the row but routes nothing to it."))}
        </div>
      </div>`
        )
        .join("")
    : '<div class="set-hint">No remote providers yet. Add one from the Provider keys tab.</div>';

  const delegationSection = setSection(
    "Delegation",
    "Where a brief written by the worker goes, and the bounds on one call.",
    `<div class="set-grid">
      ${setField("Max cost ($/call)", setInput("set-delegation-cost", delegation.defaults?.maxCost ?? 0.1, "number", "0.10"))}
      ${setField("Max iterations", setInput("set-delegation-iters", delegation.defaults?.maxIterations ?? 3, "number"))}
      ${setField("Timeout (seconds)", setInput("set-delegation-timeout", delegation.defaults?.timeoutSec ?? 120, "number"))}
    </div>
    <div style="margin-top:12px"><div class="set-field"><span>Targets: task pattern → provider / model</span>${targetList("delegation", delegation.targets || [])}</div></div>
    <div style="margin-top:12px"><div class="set-field"><span>Fallbacks</span>${targetList("fallback", delegation.fallback || [])}</div></div>`
  );

  const privacySection = setSection(
    "Privacy",
    "The gate runs on every outbound delegation. Off, and nothing is redacted.",
    `<div class="set-checks">
      ${setSwitch("set-privacy-enabled", privacy.enabled !== false, "Privacy gate enabled", "Deterministic generalise → redact → rescan → block.")}
      ${setSwitch("set-privacy-block", privacy.blockOnCritical !== false, "Block on critical", "Refuse the crossing if critical information survives redaction.")}
      ${setSwitch("set-privacy-private", !!privacy.defaultPrivate, "Default private", "Every request stays local unless it says otherwise.")}
      ${setSwitch("set-privacy-raw", !!privacy.auditRawMatches, "Store raw matches", "Owner only audit values; the API still masks them when read.")}
    </div>
    <div class="set-grid" style="margin-top:12px">
      ${setField("Rehydrate tool args", `<select id="set-privacy-rehydrate">${setOptions([["always", "always"], ["never", "never"], ["safe-tools", "safe tools only"]], privacy.rehydrateToolArgs || "always")}</select>`)}
      ${setField("Mode", `<select id="set-privacy-mode">${setOptions([["redact", "redact (only mode)"], ["rewrite", "rewrite (legacy alias)"]], privacy.mode || "redact")}</select>`)}
      ${setField("Audit log path", setInput("set-privacy-audit", privacy.auditLogPath, "text", "~/.outfall/audit.jsonl"))}
      ${setField("Crossing ledger path", setInput("set-privacy-crossing", privacy.crossingLogPath, "text", "beside the config by default"))}
      ${setField("Deny list (one per line)", `<textarea id="set-privacy-deny" spellcheck="false" placeholder="Acme Internal&#10;Dana Whitfield">${esc((privacy.denyList || []).join("\n"))}</textarea>`, "Exact identifiers the shape rules cannot know.", "span2")}
    </div>`
  );

  const teacherSection = setSection(
    "Teacher (ASK / guide)",
    "Mode 1: the worker borrows instruction instead of sending the work away.",
    `<div class="set-grid">
      ${setField("Auto ask", `<select id="set-teacher-auto">${setOptions([["off", "off, user triggered only"], ["on-tool-error", "on a failed tool"]], teacher.autoAsk || "off")}</select>`)}
      ${setField("Max asks per task", setInput("set-teacher-asks", teacher.maxAsksPerTask ?? 2, "number"))}
      ${setField("Max instruction tokens", setInput("set-teacher-tokens", teacher.maxOutputTokens ?? 800, "number"))}
    </div>
    <div style="margin-top:12px"><div class="set-field"><span>Teacher targets</span>${targetList("teacher", teacher.targets || [])}</div></div>`
  );

  const knowledgeSection = setSection(
    "Knowledge notes",
    "Cached instructions for repeated asks. Stale notes are ignored.",
    `<div class="set-grid">
      ${setField("Directory", setInput("set-knowledge-dir", knowledge.dir))}
      ${setField("Top K notes", setInput("set-knowledge-top", knowledge.topK, "number"))}
      ${setField("Max notes", setInput("set-knowledge-max", knowledge.maxNotes, "number"))}
      ${setField("Staleness (days)", setInput("set-knowledge-stale", knowledge.stalenessDays, "number"))}
    </div>`
  );

  const logsSection = setSection(
    "Logs",
    "Local JSONL files. The request log is what the Usage tab and `outfall usage` read.",
    `<div class="set-grid">
      ${setField("Request log", setSwitch("set-request-enabled", requestLog.enabled, "Enabled", "Calls, tokens and cost, one line per turn."))}
      ${setField("Decision log", setSwitch("set-decision-enabled", decisionLog.enabled, "Enabled", "Shadow records; never read back to route."))}
      ${setField("Request log path", setInput("set-request-path", requestLog.path, "text", "beside the config by default"), requestLog.effectivePath ? `effective: ${esc(requestLog.effectivePath)}` : "", "span2")}
      ${setField("Decision log path", setInput("set-decision-path", decisionLog.path, "text", "beside the config by default"), "", "span2")}
    </div>`
  );

  const styleSection = setSection(
    "Response style",
    "Optional compression of the worker's or the remote's prose.",
    `<div class="set-grid">
      ${setField("Worker style", `<select id="set-style-worker">${setOptions([["", "default"], ["none", "none"], ["terse", "terse"], ["caveman", "caveman"]], style.worker || "")}</select>`)}
      ${setField("Remote style", `<select id="set-style-remote">${setOptions([["", "default"], ["none", "none"], ["terse", "terse"], ["caveman", "caveman"]], style.remote || "")}</select>`)}
    </div>`
  );

  const promptSection = setSection(
    "Worker system prompt",
    "Prepended to the built in worker instructions. Leave empty to use the product prompt.",
    `<div class="set-field"><textarea id="set-system-prompt" spellcheck="false" placeholder="You are the local worker inside Outfall…">${esc(cfg.systemPrompt || "")}</textarea></div>`
  );

  wrap.innerHTML =
    worker +
    setSection("Remote providers", "Route to these only when the worker delegates.", providerCards + '<div class="set-hint" style="margin-top:9px">Keys are set on the Provider keys tab; leaving the key field blank keeps the stored one.</div>') +
    delegationSection +
    privacySection +
    teacherSection +
    knowledgeSection +
    logsSection +
    styleSection +
    promptSection;
  applyReadOnly(!!(state.snap && state.snap.readOnly));
}

function collectTargets(kind) {
  const list = $("set-targets-" + kind);
  if (!list) return [];
  return [...list.querySelectorAll(".tgt-row")]
    .map((row) => {
      const out = {};
      const pattern = row.querySelector(".tgt-pattern");
      const cost = row.querySelector(".tgt-cost");
      const iters = row.querySelector(".tgt-iters");
      if (pattern) out.taskPattern = pattern.value.trim() || null;
      out.provider = row.querySelector(".tgt-provider").value.trim();
      out.model = row.querySelector(".tgt-model").value.trim();
      if (cost) out.maxCost = cost.value.trim() === "" ? null : Number(cost.value);
      if (iters) out.maxIterations = iters.value.trim() === "" ? null : Number(iters.value);
      return out;
    })
    .filter((t) => t.provider || t.model || t.taskPattern);
}

function collectProviders() {
  return (state.cfgSettings?.providers || []).map((p, i) => {
    const row = {
      name: p.name,
      type: setVal(`set-prov-${i}-type`),
      baseUrl: setVal(`set-prov-${i}-base`),
      models: setVal(`set-prov-${i}-models`).split(",").map((x) => x.trim()).filter(Boolean),
      defaultModel: setVal(`set-prov-${i}-default`),
      enabled: setBool(`set-prov-${i}-enabled`),
    };
    // The price fields render a configured price or 0. A provider with no
    // price table must stay that way: sending 0/0 would turn "unpriced" into
    // "free", which changes the budget arithmetic and the cost columns.
    const priceIn = setVal(`set-prov-${i}-in`);
    const priceOut = setVal(`set-prov-${i}-out`);
    if (p.pricing || Number(priceIn) > 0 || Number(priceOut) > 0) {
      row.pricing = {
        inputPerMtok: Number(priceIn || 0),
        outputPerMtok: Number(priceOut || 0),
      };
    }
    const key = setRaw(`set-prov-${i}-key`).trim();
    if (key) row.apiKey = key;
    return row;
  });
}

function normalizedLocal(l) {
  return {
    provider: l.provider,
    modelPath: l.modelPath,
    nCtx: l.nCtx,
    nGpuLayers: l.nGpuLayers ?? -1,
    baseUrl: l.baseUrl || "",
    grammar: l.grammar !== false,
  };
}
function formLocal() {
  return {
    provider: setVal("set-local-provider"),
    modelPath: setVal("set-local-model"),
    nCtx: setNum("set-local-ctx"),
    nGpuLayers: setNum("set-local-gpu", -1),
    baseUrl: setVal("set-local-base"),
    grammar: setBool("set-local-grammar"),
  };
}
function normalizedPrivacy(p) {
  return {
    enabled: p.enabled !== false,
    mode: p.mode || "redact",
    blockOnCritical: p.blockOnCritical !== false,
    defaultPrivate: !!p.defaultPrivate,
    auditRawMatches: !!p.auditRawMatches,
    auditLogPath: p.auditLogPath || "",
    crossingLogPath: p.crossingLogPath || "",
    denyList: p.denyList || [],
    rehydrateToolArgs: p.rehydrateToolArgs || "always",
  };
}
function formPrivacy() {
  return {
    enabled: setBool("set-privacy-enabled"),
    mode: setVal("set-privacy-mode") || "redact",
    blockOnCritical: setBool("set-privacy-block"),
    defaultPrivate: setBool("set-privacy-private"),
    auditRawMatches: setBool("set-privacy-raw"),
    auditLogPath: setVal("set-privacy-audit"),
    crossingLogPath: setVal("set-privacy-crossing"),
    denyList: setLines("set-privacy-deny"),
    rehydrateToolArgs: setVal("set-privacy-rehydrate") || "always",
  };
}
function normalizedProviders(list) {
  return (list || []).map((p) => {
    const row = {
      name: p.name,
      type: p.type,
      baseUrl: p.baseUrl || "",
      models: p.models || [],
      defaultModel: p.defaultModel || "",
      enabled: !!p.enabled,
    };
    if (p.pricing) {
      row.pricing = {
        inputPerMtok: p.pricing.inputPerMtok ?? 0,
        outputPerMtok: p.pricing.outputPerMtok ?? 0,
      };
    }
    return row;
  });
}
function normalizedTarget(t) {
  return {
    taskPattern: t.taskPattern ?? null,
    provider: t.provider || "",
    model: t.model || "",
    maxCost: t.maxCost ?? null,
    maxIterations: t.maxIterations ?? null,
  };
}
function normalizedDefaults(d) {
  return {
    maxCost: d?.maxCost ?? 0.1,
    maxIterations: d?.maxIterations ?? 3,
    timeoutSec: d?.timeoutSec ?? 120,
  };
}
function preserveFallbacks(targets, original) {
  return targets.map((t, i) => {
    const old = (original || [])[i];
    if (old && old.provider === t.provider && old.model === t.model && (old.fallback || []).length) {
      t.fallback = old.fallback;
    }
    return t;
  });
}

function buildSettingsPatch() {
  const cfg = state.cfgSettings || {};
  const patch = {};

  const local = formLocal();
  if (JSON.stringify(local) !== JSON.stringify(normalizedLocal(cfg.local || {}))) patch.local = local;

  const providers = collectProviders();
  if (JSON.stringify(providers.map(({ apiKey, ...rest }) => rest)) !== JSON.stringify(normalizedProviders(cfg.providers))) {
    patch.providers = providers;
  }

  const d = cfg.delegation || {};
  const del = {};
  const targets = preserveFallbacks(collectTargets("delegation"), d.targets || []);
  const fallback = collectTargets("fallback");
  const defaults = {
    maxCost: setNum("set-delegation-cost", 0.1),
    maxIterations: setInt("set-delegation-iters", 3),
    timeoutSec: setInt("set-delegation-timeout", 120),
  };
  if (JSON.stringify(targets.map(normalizedTarget)) !== JSON.stringify((d.targets || []).map(normalizedTarget))) del.targets = targets;
  if (JSON.stringify(fallback.map(normalizedTarget)) !== JSON.stringify((d.fallback || []).map(normalizedTarget))) {
    del.fallback = fallback;
  }
  if (JSON.stringify(defaults) !== JSON.stringify(normalizedDefaults(d.defaults))) del.defaults = defaults;
  if (Object.keys(del).length) patch.delegation = del;

  const privacy = formPrivacy();
  if (JSON.stringify(privacy) !== JSON.stringify(normalizedPrivacy(cfg.privacy || {}))) patch.privacy = privacy;

  const teacherCurrent = cfg.teacher || SET_DEFAULTS.teacher;
  const teacher = {
    targets: preserveFallbacks(collectTargets("teacher"), teacherCurrent.targets || []),
    maxAsksPerTask: setInt("set-teacher-asks", 2),
    maxOutputTokens: setInt("set-teacher-tokens", 800),
    autoAsk: setVal("set-teacher-auto") || "off",
  };
  const teacherNorm = {
    targets: (teacherCurrent.targets || []).map(normalizedTarget),
    maxAsksPerTask: teacherCurrent.maxAsksPerTask ?? 2,
    maxOutputTokens: teacherCurrent.maxOutputTokens ?? 800,
    autoAsk: teacherCurrent.autoAsk || "off",
  };
  const teacherPatch = {};
  if (JSON.stringify(teacher.targets.map(normalizedTarget)) !== JSON.stringify(teacherNorm.targets)) {
    teacherPatch.targets = teacher.targets;
  }
  for (const key of ["maxAsksPerTask", "maxOutputTokens", "autoAsk"]) {
    if (teacher[key] !== teacherNorm[key]) teacherPatch[key] = teacher[key];
  }
  if (Object.keys(teacherPatch).length) patch.teacher = teacherPatch;

  const knowledgeCurrent = cfg.knowledge || SET_DEFAULTS.knowledge;
  const knowledge = {
    dir: setVal("set-knowledge-dir"),
    topK: setInt("set-knowledge-top", 3),
    maxNotes: setInt("set-knowledge-max", 500),
    stalenessDays: setInt("set-knowledge-stale", 30),
  };
  if (JSON.stringify(knowledge) !== JSON.stringify({
    dir: knowledgeCurrent.dir,
    topK: knowledgeCurrent.topK,
    maxNotes: knowledgeCurrent.maxNotes,
    stalenessDays: knowledgeCurrent.stalenessDays,
  })) patch.knowledge = knowledge;

  const requestLogCurrent = cfg.requestLog || SET_DEFAULTS.requestLog;
  const requestLog = { enabled: setBool("set-request-enabled"), path: setVal("set-request-path") || null };
  if (requestLog.enabled !== !!requestLogCurrent.enabled || (requestLog.path || "") !== (requestLogCurrent.path || "")) {
    patch.requestLog = requestLog;
  }
  const decisionLogCurrent = cfg.decisionLog || SET_DEFAULTS.decisionLog;
  const decisionLog = { enabled: setBool("set-decision-enabled"), path: setVal("set-decision-path") || null };
  if (decisionLog.enabled !== !!decisionLogCurrent.enabled || (decisionLog.path || "") !== (decisionLogCurrent.path || "")) {
    patch.decisionLog = decisionLog;
  }

  const styleCurrent = cfg.style || {};
  const style = { worker: setVal("set-style-worker") || null, remote: setVal("set-style-remote") || null };
  if (style.worker !== (styleCurrent.worker ?? null) || style.remote !== (styleCurrent.remote ?? null)) patch.style = style;

  const prompt = setRaw("set-system-prompt");
  if (prompt !== (cfg.systemPrompt || "")) patch.systemPrompt = prompt.trim() ? prompt : null;

  return patch;
}

function showSettingsDanger(patch, changes) {
  state.cfgPending = patch;
  const list = $("cfg-danger-list");
  if (list) list.innerHTML = (changes || []).map((x) => `<li>${esc(x)}</li>`).join("");
  $("cfg-danger")?.classList.remove("hidden");
}

async function applySettingsPatch(patch, force, errorId) {
  if (!patch || !Object.keys(patch).length) {
    toast("no changes to save");
    return;
  }
  const headers = { "Content-Type": "application/json" };
  if (force) headers["X-Confirm-Danger"] = "true";
  const errEl = $(errorId || "cfg-err");
  try {
    const out = await api("/api/config", { method: "POST", headers, body: JSON.stringify(patch) });
    if (!out) return;
    state.cfg = out;
    state.cfgSettings = out;
    state.cfgPending = null;
    state.cfgEditDirty = false;
    if ($("cfg-edit")) $("cfg-edit").value = JSON.stringify(out, null, 2);
    $("cfg-danger")?.classList.add("hidden");
    $("cfg-err")?.classList.add("hidden");
    $("cfg-json-err")?.classList.add("hidden");
    renderSettings(out);
    renderPolicy(out);
    const ro = state.snap ? state.snap.readOnly : false;
    $("cfg-status").textContent = ro ? "read only gateway, settings are view only" : "saved · provider keys are masked";
    toast("settings saved");
    refreshAll("providers");
  } catch (err) {
    if (err.status === 409 && err.body?.error?.dangerous_changes) {
      showSettingsDanger(patch, err.body.error.dangerous_changes);
      return;
    }
    if (errEl) {
      errEl.textContent = String(err.message || err);
      errEl.classList.remove("hidden");
    }
  }
}

async function loadConfig() {
  try {
    const cfg = await api("/api/config");
    if (!cfg) return;
    state.cfg = cfg;
    state.cfgPending = null;
    $("cfg-err")?.classList.add("hidden");
    $("cfg-danger")?.classList.add("hidden");
    $("cfg-json-err")?.classList.add("hidden");
    if (!state.cfgEditDirty && $("cfg-edit")) $("cfg-edit").value = JSON.stringify(cfg, null, 2);
    renderSettings(cfg);
    renderPolicy(cfg);
    const ro = state.snap ? state.snap.readOnly : false;
    $("cfg-status").textContent = ro ? "read only gateway, settings are view only" : "loaded from disk · provider keys are masked";
  } catch (err) {
    toast(String(err.message || err));
  }
}

function renderPolicy(cfg) {
  const wrap = $("cfg-policy");
  if (!wrap) return;
  const items = [];
  const p = cfg.privacy || {};
  items.push(["privacy", p.enabled !== false ? `<span class="plug">on · ${esc(p.mode || "redact")}</span>${p.blockOnCritical !== false ? " · hard-block critical" : ""}` : '<span class="plug">off</span>']);
  const d = cfg.delegation || {};
  items.push(["delegation", `${(d.targets || []).length} targets · ${(d.fallback || []).length} fallbacks`]);
  const l = cfg.local || {};
  items.push(["worker", `${esc(l.provider || "none")} · ${esc(l.modelPath || "none")}${l.apiKeySet ? " · key set" : ""}`]);
  items.push(["remotes", `${(cfg.providers || []).filter((x) => x.enabled).length} enabled / ${(cfg.providers || []).length}`]);
  const teacher = cfg.teacher || {};
  items.push(["teacher", `${(teacher.targets || []).length} targets · ${esc(teacher.autoAsk || "off")}`]);
  items.push(["knowledge", cfg.knowledge ? `${cfg.knowledge.maxNotes} notes · ${esc(cfg.knowledge.dir)}` : "off"]);
  items.push(["request log", cfg.requestLog?.enabled ? `<span class="plug">on</span>` : "off"]);
  items.push(["decision log", cfg.decisionLog?.enabled ? `<span class="plug">on</span>` : "off"]);
  items.push(["audit log", p.auditLogPath ? `<code style="font-size:10px">${esc(p.auditLogPath)}</code>` : "off"]);
  wrap.innerHTML = `<div class="policy-list">${items.map(([k, v]) => `<div class="row"><span class="lbl">${k}</span><span class="val">${v}</span></div>`).join("")}</div>`;
}

for (const id of ["cfg-apply", "cfg-save"]) {
  $(id)?.addEventListener("click", (e) => {
    if (id === "cfg-save") e.preventDefault();
    applySettingsPatch(buildSettingsPatch(), false);
  });
}
$("cfg-confirm")?.addEventListener("click", () => {
  if (state.cfgPending) applySettingsPatch(state.cfgPending, true);
});
$("cfg-reload")?.addEventListener("click", () => {
  state.cfgEditDirty = false;
  loadConfig();
});
$("cfg-json-toggle")?.addEventListener("click", () => {
  const adv = $("cfg-advanced");
  if (!adv) return;
  adv.classList.toggle("hidden");
  $("cfg-json-toggle").classList.toggle("on", !adv.classList.contains("hidden"));
});
$("cfg-json-apply")?.addEventListener("click", () => {
  let patch;
  try {
    patch = JSON.parse($("cfg-edit").value);
  } catch (err) {
    $("cfg-json-err").textContent = "invalid JSON: " + err.message;
    $("cfg-json-err").classList.remove("hidden");
    return;
  }
  applySettingsPatch(patch, false, "cfg-json-err");
});
$("cfg-edit")?.addEventListener("input", () => {
  state.cfgEditDirty = true;
  $("cfg-danger")?.classList.add("hidden");
  $("cfg-err")?.classList.add("hidden");
  $("cfg-json-err")?.classList.add("hidden");
  state.cfgPending = null;
});

// Target editors and the "go to Provider keys" link are rendered after this
// block loads, so one delegated listener beats binding every row by hand.
document.addEventListener("click", (e) => {
  const add = e.target.closest("[data-add-target]");
  if (add) {
    const kind = add.dataset.addTarget;
    const list = $("set-targets-" + kind);
    if (list) list.insertAdjacentHTML("beforeend", targetRow(kind));
    return;
  }
  const del = e.target.closest("[data-del-target]");
  if (del) {
    del.closest(".tgt-row")?.remove();
    return;
  }
  const go = e.target.closest("[data-goto]");
  if (go) switchTab(go.dataset.goto);
});

$("lib-refresh").addEventListener("click", () => refreshAll());
$("task-pill").addEventListener("click", () => switchTab("models"));

/* ------------------------------------------------------------- first-run setup wizard */

const wiz = {
  open: false,
  step: 1,
  provider: null, // "vllm" | "llama.cpp" | "unsloth"
  model: null, // catalog entry ({id,size,..}) or {local:true, id, runner}
  busy: false,
  pollTimer: null,
};

function wizCatalogKey(p) {
  if (p === "vllm") return "vllm";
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
    toast("setup skipped. The command center is fully unlocked.");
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
    $("sw-step-label").textContent = "Step 1 of 3: pick a local runner";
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
    $("sw-step-label").textContent = "Step 2 of 3: pick a model";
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
  $("sw-step-label").textContent = "Step 3 of 3: start the worker";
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
    return `<div class="empty">no runner information. Check the gateway token.</div>`;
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
        if (p.installable !== false) {
          btns.push(`<button class="btn sm" data-install="${esc(p.id)}">install ${esc(p.name)}</button>`);
        }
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
  return `<div class="sw-hint">everything the router needs to run local is one of these. Already installed? Just pick it. Installing from here is optional.</div>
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
  const existing = wiz.provider === "vllm" ? [] : wizExistingModels();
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
  return `<div class="sw-hint">these run on <b>${esc(wiz.provider)}</b> . All open source. Pick one and the wizard will fetch + launch it.</div>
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
  } else if (wiz.provider === "vllm") {
    plan.push(["runner", "vllm"], ["model", m.id], ["action", m.nCtx ? `serve with vLLM (nCtx ${m.nCtx})` : "serve with vLLM"]);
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
    } else if (wiz.provider === "vllm") {
      setStatus("starting vLLM with " + m.id + "…");
      target = m.id;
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
      body: JSON.stringify({ model: target, runner, ...(m.nCtx ? { nCtx: m.nCtx } : {}) }),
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
      toast("this gateway is read only, setup is disabled");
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
  const build = $("ui-build");
  if (build) build.textContent = UI_BUILD;
  // Live traffic arrives over SSE and marks what it invalidated. These slow
  // polls only catch state that emits no event (worker health, a runner
  // finishing), and both no-op when the payload is unchanged, so a background
  // refresh no longer repaints the page under the cursor.
  setInterval(() => loadSnapshot(true), 20000);
  setInterval(() => loadStatus(true), 30000);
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

initShell();
init();