import { describe, it, expect } from "vitest"
import { compressToolOutput } from "../src/tools/compress.js"

describe("compressToolOutput", () => {
  it("leaves short outputs untouched", () => {
    const text = "package.json\nsrc/index.ts\ntest/main.test.ts"
    const r = compressToolOutput(text, { maxInputChars: 4000 })
    expect(r.filter).toBe("none")
    expect(r.text).toBe(text)
    expect(r.savedChars).toBe(0)
  })

  it("compresses git diffs and keeps hunks and +/- lines", () => {
    const body = Array.from({ length: 600 }, (_, i) => `+added line number ${i}`).join("\n")
    const text = `diff --git a/src/a.ts b/src/a.ts\nindex 111..222 100644\n--- a/src/a.ts\n+++ b/src/a.ts\n@@ -1,3 +1,5 @@\n context\n-removed\n+added\n${body}`
    const r = compressToolOutput(text, { maxInputChars: 10 })
    expect(r.filter).toBe("git-diff")
    expect(r.savedChars).toBeGreaterThan(0)
    expect(r.text).toContain("diff --git a/src/a.ts")
    expect(r.text).toContain("-removed")
    expect(r.text).toContain("+added")
    expect(r.text).toContain("omitted (compressed)")
  })

  it("crops grep results and truncates long result lines", () => {
    const lines = Array.from({ length: 300 }, (_, i) => `src/index.ts:${i}:export const fn${i} = ${"x".repeat(500)}`).join("\n")
    const r = compressToolOutput(lines, { maxInputChars: 10 })
    expect(r.filter).toBe("grep")
    expect(r.savedChars).toBeGreaterThan(0)
    expect(r.text).toContain("…")
    expect(r.text.length).toBeLessThan(lines.length)
  })

  it("keeps head and tail of find listings", () => {
    const text = Array.from({ length: 500 }, (_, i) => `./node_modules/pkg${i}/index.js`).join("\n")
    const r = compressToolOutput(text, { maxInputChars: 10 })
    expect(r.filter).toBe("listing")
    expect(r.text).toContain("./node_modules/pkg0/index.js")
    expect(r.text).toContain("./node_modules/pkg499/index.js")
    expect(r.text).toContain("omitted (compressed)")
  })

  it("collapses repeated log lines", () => {
    const lines = Array.from({ length: 300 }, () => "Dec 05 12:00:00 host worker[123]: retry in 5s").join("\n")
    const r = compressToolOutput(lines, { maxInputChars: 10 })
    expect(r.filter).toBe("dedup")
    expect(r.savedChars).toBeGreaterThan(0)
    expect(r.text).toContain("[")
  })

  it("never grows the output and survives garbage input", () => {
    const text = "x\n".repeat(2000)
    const r = compressToolOutput(text, { maxInputChars: 100 })
    expect(r.text.length).toBeLessThanOrEqual(text.length)
    expect(r.savedChars).toBeGreaterThanOrEqual(0)
    expect(() => compressToolOutput("\u0000\u0001 garbage ", { maxInputChars: 1 })).not.toThrow()
  })
})