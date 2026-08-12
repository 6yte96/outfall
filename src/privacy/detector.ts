import type { DetectorHit, Severity } from "./types.js"

const BUILTIN_PATTERNS: { label: string; re: RegExp; severity: Severity }[] = [
  {
    label: "aws-access-key",
    re: /\b(AKIA|ASIA)[0-9A-Z]{16}\b/g,
    severity: "critical",
  },
  {
    label: "private-key",
    re: /-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----[\s\S]{0,400}?-----END (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----/g,
    severity: "critical",
  },
  {
    label: "api-key",
    re: /\b(?:sk|pk|rk|gk)-[A-Za-z0-9_\-]{16,}\b/g,
    severity: "critical",
  },
  {
    label: "jwt",
    re: /\beyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}\b/g,
    severity: "critical",
  },
  {
    label: "database-url",
    re: /\b(?:postgres|mysql|mongodb|redis)(?:\+\w+)?:\/\/[^\s"'`]+/g,
    severity: "critical",
  },
  {
    label: "bearer-token",
    re: /\bBearer\s+[A-Za-z0-9._\-]{16,}\b/g,
    severity: "high",
  },
  {
    label: "email",
    re: /\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b/g,
    severity: "high",
  },
  {
    label: "phone",
    re: /\b(?:\+?\d{1,3}[\s.-]?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}\b/g,
    severity: "high",
  },
  {
    label: "ssn",
    re: /\b\d{3}-\d{2}-\d{4}\b/g,
    severity: "critical",
  },
  {
    label: "credit-card",
    re: /\b(?:\d{4}[\s-]?){3}\d{4}\b/g,
    severity: "critical",
  },
  {
    label: "ip-address",
    re: /\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b/g,
    severity: "high",
  },
  {
    label: "url-credentials",
    re: /\bhttps?:\/\/[^\s"'`]*:[^\s"'`@]*@[^\s"'`]+\b/g,
    severity: "critical",
  },
]

export interface DetectOptions {
  custom?: { label: string; regex: string; severity: Severity }[]
}

export function detectCriticalInfo(text: string, opts?: DetectOptions): DetectorHit[] {
  const hits: DetectorHit[] = []
  for (const p of BUILTIN_PATTERNS) {
    const matches = text.match(p.re)
    if (matches?.length) hits.push({ severity: p.severity, label: p.label, matches: matches.slice(0, 10) })
  }
  for (const c of opts?.custom ?? []) {
    try {
      const re = new RegExp(c.regex, "g")
      const matches = text.match(re)
      if (matches?.length) hits.push({ severity: c.severity, label: c.label, matches: matches.slice(0, 10) })
    } catch {
      /* skip invalid custom pattern */
    }
  }
  return hits
}

export function redactText(text: string, hits: DetectorHit[]): string {
  let out = text
  for (const hit of hits) {
    for (const m of hit.matches) {
      out = out.split(m).join(`[REDACTED:${hit.label}]`)
    }
  }
  return out
}
