#!/usr/bin/env bun
import { $ } from "bun"
import { existsSync, rmSync, symlinkSync } from "node:fs"
import { fileURLToPath } from "node:url"

const BIN_DIR = new URL("../bin/", import.meta.url)
const BINARY = new URL("alone-router-bin", BIN_DIR)
const DEV_LINK = new URL("alone-router", BIN_DIR)

console.log("[build] building dashboard (vite)...")
await $`bun --cwd dashboard run build`
await $`bun scripts/build-dashboard-assets.ts`

console.log("[build] typecheck + library build (tsc)...")
await $`bun run build`

console.log("[build] compiling CLI into a single binary...")
const args = ["build", "src/cli/index.ts", "--compile", "--outfile", fileURLToPath(BINARY)]
const target = process.env.BUILD_TARGET
if (target) args.push(`--target=${target}`)
const proc = Bun.spawn(["bun", ...args], { stdio: ["ignore", "inherit", "inherit"] })
const code = await proc.exited
if (code !== 0) process.exit(code ?? 1)

console.log("[build] linking local dev binary -> bin/alone-router ...")
if (existsSync(DEV_LINK)) rmSync(DEV_LINK)
symlinkSync(fileURLToPath(BINARY), fileURLToPath(DEV_LINK))

const bytes = (await Bun.file(fileURLToPath(BINARY)).stat()).size
console.log(`[build] done: bin/alone-router-bin (${(bytes / 1024 / 1024).toFixed(1)} MB) -> bin/alone-router`)
console.log(`[build] try it: ./bin/alone-router status`)
