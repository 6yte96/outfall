import { readFileSync, readdirSync } from "node:fs"
import { basename } from "node:path"

/**
 * PIDs of running `alone-router serve` instances (any binary name that starts
 * with "alone-router", invoked with "serve" as its first argument).
 */
export function findServePids(): number[] {
  const out: number[] = []
  let entries: string[]
  try {
    entries = readdirSync("/proc")
  } catch {
    return out
  }
  for (const e of entries) {
    if (!/^\d+$/.test(e)) continue
    const pid = Number(e)
    if (pid === process.pid) continue
    let cmdline: string
    try {
      cmdline = readFileSync(`/proc/${pid}/cmdline`, "utf8")
    } catch {
      continue
    }
    const argv = cmdline.split("\0").filter(Boolean)
    if (argv.length < 2) continue
    // binary: {bin, serve, …}   ·   shebang: {node, bin, serve, …}
    const idx = argv.findIndex((a) => basename(a).startsWith("alone-router"))
    if (idx === -1) continue
    if (argv[idx + 1] !== "serve") continue
    out.push(pid)
  }
  return out.sort((a, b) => a - b)
}

export function killServePids(pids: number[], force = false): { term: number[]; kill: number[] } {
  const term: number[] = []
  const kill: number[] = []
  for (const pid of pids) {
    try {
      process.kill(pid, force ? "SIGKILL" : "SIGTERM")
      ;(force ? kill : term).push(pid)
    } catch {
      /* already gone */
    }
  }
  return { term, kill }
}

/** Wait until none of pids is alive; returns pids still alive afterwards. */
export function waitExited(pids: number[], timeoutMs = 2_000): number[] {
  const deadline = Date.now() + timeoutMs
  const alive = new Set(pids)
  while (alive.size > 0 && Date.now() < deadline) {
    for (const pid of [...alive]) {
      if (!isAlive(pid)) alive.delete(pid)
    }
    if (alive.size > 0) Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, 50)
  }
  return [...alive]
}

function isAlive(pid: number): boolean {
  try {
    process.kill(pid, 0)
  } catch {
    return false
  }
  // A zombie ("Z") is dead but not yet reaped by its parent — count as gone.
  try {
    const stat = readFileSync(`/proc/${pid}/stat`, "utf8")
    const state = stat.slice(stat.lastIndexOf(")") + 1).trimStart().charAt(0)
    return state !== "Z"
  } catch {
    return true
  }
}

export async function main(args: string[]): Promise<void> {
  const force = args.includes("--force") || args.includes("-9")
  const pids = findServePids()

  if (pids.length === 0) {
    console.log("[alone-router] no serve instance is running")
    return
  }

  const shown = pids.map((pid) => {
    try {
      const cmd = readFileSync(`/proc/${pid}/cmdline`, "utf8").split("\0")[0]
      return `${pid} (${cmd})`
    } catch {
      return String(pid)
    }
  })

  if (force) {
    const { kill } = killServePids(pids, true)
    console.log(`[alone-router] force-killed ${kill.length} instance(s):`)
    for (const line of shown) console.log(`  ${line}`)
    return
  }

  const { term, kill } = killServePids(pids)
  const stuck = waitExited(term)
  for (const pid of stuck) {
    try {
      process.kill(pid, "SIGKILL")
      kill.push(pid)
    } catch {
      /* already gone */
    }
  }

  console.log(`[alone-router] stopped ${term.length - stuck.length + kill.length} of ${pids.length} instance(s):`)
  for (const line of shown) console.log(`  ${line}`)
  if (stuck.length > 0) console.log(`[alone-router]   (${stuck.length} did not exit on SIGTERM — escalated to SIGKILL)`)
}