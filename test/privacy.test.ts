import { describe, it, expect } from "vitest"
import { readFileSync, rmSync } from "node:fs"
import { detectCriticalInfo, redactText } from "../src/privacy/detector.js"
import { PrivacySanitizer } from "../src/privacy/sanitizer.js"
import { FakeLocal } from "./helpers.js"

describe("detectCriticalInfo", () => {
  it("detects emails, keys, phones and IPs", () => {
    const hits = detectCriticalInfo(
      "contact alice@corp.com or 555-123-4567, server at 10.0.0.5, key sk-abc123def456ghi789",
    )
    const labels = hits.map(h => h.label).sort()
    expect(labels).toContain("email")
    expect(labels).toContain("phone")
    expect(labels).toContain("ip-address")
    expect(labels).toContain("api-key")
  })

  it("flags AWS keys as critical", () => {
    const hits = detectCriticalInfo("AKIAIOSFODNN7EXAMPLE")
    const aws = hits.find(h => h.label === "aws-access-key")
    expect(aws?.severity).toBe("critical")
  })

  it("detects private keys and JWTs", () => {
    const hits = detectCriticalInfo("-----BEGIN PRIVATE KEY----- abc -----END PRIVATE KEY-----")
    expect(hits.some(h => h.label === "private-key")).toBe(true)
    const jwt = detectCriticalInfo("eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c")
    expect(jwt.some(h => h.label === "jwt")).toBe(true)
  })

  it("honors custom enterprise patterns", () => {
    const hits = detectCriticalInfo("project codename: blackrock", {
      custom: [{ label: "codename", regex: "blackrock", severity: "critical" }],
    })
    expect(hits).toEqual([{ severity: "critical", label: "codename", matches: ["blackrock"] }])
  })

  it("redacts matches with placeholder labels", () => {
    const hits = detectCriticalInfo("mail alice@corp.com now")
    expect(redactText("mail alice@corp.com now", hits)).toBe("mail [REDACTED:email] now")
  })
})

describe("PrivacySanitizer", () => {
  it("passes through clean conversations untouched", async () => {
    const s = new PrivacySanitizer({ enabled: true, mode: "rewrite", blockOnCritical: true }, null)
    const messages = [{ role: "user", content: "what is the capital of france?" }]
    const res = await s.sanitize(messages, { taskId: "t1", targetProvider: "p", targetModel: "m" })
    expect(res.outcome).toBe("pass")
    expect(res.messages).toEqual(messages)
  })

  it("rewrites sensitive messages via the worker when available", async () => {
    const local = new FakeLocal(["MSG 0: user: contact [EMAIL] or [PHONE], server at [IP]"])
    const s = new PrivacySanitizer({ enabled: true, mode: "rewrite", blockOnCritical: true }, local)
    const res = await s.sanitize(
      [{ role: "user", content: "contact alice@corp.com or 555-123-4567, server at 10.0.0.5" }],
      { taskId: "t1", targetProvider: "p", targetModel: "m" },
    )
    expect(res.outcome).toBe("rewritten")
    expect(res.messages[0].content).toContain("[EMAIL]")
    expect(res.messages[0].content).not.toContain("alice@corp.com")
    expect(res.audit.outcome).toBe("rewritten")
  })

  it("falls back to deterministic redaction when the rewrite fails", async () => {
    const local = new FakeLocal(["i refuse to rewrite anything"])
    const s = new PrivacySanitizer({ enabled: true, mode: "rewrite", blockOnCritical: true }, local)
    const res = await s.sanitize(
      [{ role: "user", content: "my email is alice@corp.com, call 555-123-4567" }],
      { taskId: "t1", targetProvider: "p", targetModel: "m" },
    )
    expect(res.outcome).toBe("redacted")
    expect(res.messages[0].content).toContain("[REDACTED:email]")
    expect(res.messages[0].content).not.toContain("alice@corp.com")
  })

  it("redacts directly in redact mode", async () => {
    const s = new PrivacySanitizer({ enabled: true, mode: "redact", blockOnCritical: true }, null)
    const res = await s.sanitize(
      [{ role: "user", content: "server ip 192.168.1.10 and key sk-abcdefghijklmnop123" }],
      { taskId: "t1", targetProvider: "p", targetModel: "m" },
    )
    expect(res.outcome).toBe("redacted")
    expect(res.messages[0].content).toContain("[REDACTED:ip-address]")
    expect(res.messages[0].content).toContain("[REDACTED:api-key]")
  })

  it("blocks when the rewrite fails and critical info is present", async () => {
    const local = new FakeLocal(["i cannot rewrite this"])
    const s = new PrivacySanitizer({ enabled: true, mode: "rewrite", blockOnCritical: true }, local)
    const res = await s.sanitize(
      [{ role: "user", content: "aws key AKIAIOSFODNN7EXAMPLE is active" }],
      { taskId: "t1", targetProvider: "p", targetModel: "m" },
    )
    expect(res.outcome).toBe("blocked")
    expect(res.messages).toHaveLength(0)
    expect(res.audit.outcome).toBe("blocked")
  })

  it("passes when the rewrite fails but blockOnCritical is off", async () => {
    const local = new FakeLocal(["i cannot rewrite this"])
    const s = new PrivacySanitizer({ enabled: true, mode: "rewrite", blockOnCritical: false }, local)
    const res = await s.sanitize(
      [{ role: "user", content: "aws key AKIAIOSFODNN7EXAMPLE" }],
      { taskId: "t1", targetProvider: "p", targetModel: "m" },
    )
    expect(res.outcome).toBe("redacted")
    expect(res.messages[0].content).toContain("[REDACTED:aws-access-key]")
  })

  it("writes JSONL audit entries when a log path is configured", async () => {
    const path = `/tmp/alone-router-audit-${Date.now()}.jsonl`
    const s = new PrivacySanitizer({ enabled: true, mode: "redact", auditLogPath: path }, null)
    await s.sanitize(
      [{ role: "user", content: "mail alice@corp.com" }],
      { taskId: "audit-1", targetProvider: "p", targetModel: "m" },
    )
    const lines = readFileSync(path, "utf-8").trim().split("\n")
    expect(lines).toHaveLength(1)
    const entry = JSON.parse(lines[0]) as { taskId: string; outcome: string; hits: { label: string }[] }
    expect(entry.taskId).toBe("audit-1")
    expect(entry.outcome).toBe("redacted")
    expect(entry.hits[0].label).toBe("email")
    rmSync(path, { force: true })
  })
})
