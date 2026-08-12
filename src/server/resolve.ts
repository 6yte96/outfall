import type { AloneRouter } from "../core/router.js"
import type { TargetHint } from "../core/router.js"

export type TargetResolution =
  | { kind: "auto" }
  | { kind: "worker" }
  | { kind: "remote"; provider: string; model: string }

/**
 * Map an incoming `model` field to a routing target.
 *
 * - empty / "router" → full worker→delegate flow using config targets + fallback
 * - "local" or the worker's own model id → worker answers directly, never delegates
 * - "deepseek" / "deepseek/deepseek-chat" / "deepseek-chat" → worker-first, but the
 *   delegation target is pinned to that provider/model
 */
export function resolveModel(model: string | undefined, router: AloneRouter): TargetResolution {
  const m = (model ?? "").trim()
  const lower = m.toLowerCase()

  if (!m || lower === "router") return { kind: "auto" }
  if (lower === "local" && router.local) return { kind: "worker" }
  if (router.local?.modelId && lower === router.local.modelId.toLowerCase()) return { kind: "worker" }

  for (const p of router.config.providers) {
    if (!p.enabled) continue
    if (lower === p.name.toLowerCase()) {
      const mdl = p.defaultModel ?? p.models[0]
      return mdl ? { kind: "remote", provider: p.name, model: mdl } : { kind: "auto" }
    }
    if (lower.startsWith(`${p.name.toLowerCase()}/`)) {
      const requested = m.slice(m.indexOf("/") + 1)
      const found = p.models.find(x => x.toLowerCase() === requested.toLowerCase())
      return { kind: "remote", provider: p.name, model: found ?? requested }
    }
    const found = p.models.find(x => x.toLowerCase() === lower)
    if (found) return { kind: "remote", provider: p.name, model: found }
  }

  return { kind: "auto" }
}

export function toTarget(r: TargetResolution): TargetHint {
  switch (r.kind) {
    case "remote":
      return { mode: "remote", provider: r.provider, model: r.model }
    case "worker":
      return { mode: "worker-only" }
    default:
      return { mode: "auto" }
  }
}
