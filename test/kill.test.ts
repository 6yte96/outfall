import { afterEach, beforeEach, describe, expect, test } from "vitest"
import { mkdtempSync, rmSync, writeFileSync, chmodSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { spawn, spawnSync } from "node:child_process"
import { findServePids, killServePids, waitExited } from "../src/cli/kill.js"

let dir: string
const pids: number[] = []

beforeEach(() => {
  dir = mkdtempSync(join(tmpdir(), "ar-kill-"))
})

afterEach(() => {
  for (const pid of pids) {
    try {
      process.kill(pid, "SIGKILL")
    } catch {
      /* gone */
    }
  }
  pids.length = 0
  rmSync(dir, { recursive: true, force: true })
})

/**
 * A fake `alone-router` executable: a node script (shebang) whose cmdline
 * shape matches the real binary — [node, <path>/alone-router, <subcommand>]
 * — and that stays alive until signalled.
 */
function fakeInstance(argv1: string, ignoreTerm = false): number {
  const bin = join(dir, "alone-router")
  const body = ignoreTerm
    ? "#!/usr/bin/env node\nprocess.on('SIGTERM', () => {}); process.on('SIGINT', () => {}); setInterval(() => {}, 1000)\n"
    : "#!/usr/bin/env node\nsetInterval(() => {}, 1000)\n"
  writeFileSync(bin, body)
  chmodSync(bin, 0o755)
  const child = spawn(bin, [argv1], { stdio: "ignore" })
  const pid = child.pid as number
  pids.push(pid)
  return pid
}

describe("kill command", () => {
  test("detects only serve instances, not other subcommands", () => {
    const servePid = fakeInstance("serve")
    const statusPid = fakeInstance("status")
    const chatPid = fakeInstance("chat")
    const found = findServePids()
    expect(found).toContain(servePid)
    expect(found).not.toContain(statusPid)
    expect(found).not.toContain(chatPid)
    expect(found.length).toBeGreaterThanOrEqual(1)
  })

  test("SIGTERM stops a serve instance", () => {
    const servePid = fakeInstance("serve")
    killServePids([servePid])
    const stuck = waitExited([servePid], 2_000)
    expect(stuck).toEqual([])
    expect(findServePids()).not.toContain(servePid)
  }, 10_000)

  test("escalates to SIGKILL when SIGTERM is ignored", () => {
    const servePid = fakeInstance("serve", true)
    killServePids([servePid])
    waitExited([servePid], 400)
    let alive = findServePids().includes(servePid)
    if (alive) {
      killServePids([servePid], true)
      waitExited([servePid], 2_000)
      alive = findServePids().includes(servePid)
    }
    expect(alive).toBe(false)
  }, 10_000)

  test("serve exits 0 on SIGTERM and closes the gateway", async () => {
    const bun = spawnSync("bun", ["--version"], { encoding: "utf8" })
    if (bun.error) throw new Error("bun not available for child spawn: " + bun.error.message)
    const child = spawn("bun", ["src/cli/index.ts", "serve", "--port", "0"], {
      stdio: ["ignore", "pipe", "pipe"],
    })
    const out: string[] = []
    const err: string[] = []
    child.stdout!.on("data", (d) => out.push(String(d)))
    child.stderr!.on("data", (d) => err.push(String(d)))
    let spawnErr: Error | null = null
    child.on("error", (e) => (spawnErr = e))
    const exited = new Promise<number | null>((resolve) => child.on("exit", (code) => resolve(code)))

    const started = new Promise<void>((resolve, reject) => {
      const watch = setInterval(() => {
        if (out.join("").includes("started on port")) {
          clearInterval(watch)
          resolve()
        }
      }, 50)
      setTimeout(() => {
        clearInterval(watch)
        reject(new Error(`serve did not start — stdout: ${out.join("").slice(0, 300)} stderr: ${err.join("").slice(0, 300)} spawn: ${spawnErr}`))
      }, 10_000)
    })
    await started

    child.kill("SIGTERM")
    const code = await Promise.race([exited, new Promise<never>((_, rej) => setTimeout(() => rej(new Error("did not exit")), 8_000))])

    expect(code).toBe(0)
    expect(out.join("")).toContain("SIGTERM received")
    expect(out.join("")).toContain("bye")
    expect(err.join("")).not.toContain("shutdown error")
  }, 25_000)
})