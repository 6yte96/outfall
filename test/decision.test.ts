import { describe, it, expect } from "vitest"
import {
  hasDelegateSignal,
  extractDelegateReason,
  isRefusalOrInstruction,
  shouldDelegate,
  stripControlTokens,
} from "../src/core/decision.js"

describe("decision", () => {
  it("detects DELEGATE signal", () => {
    expect(hasDelegateSignal("DELEGATE complex architecture task")).toBe(true)
    expect(hasDelegateSignal("Some text\nDELEGATE needs a full refactor\nmore text")).toBe(true)
  })

  it("extracts the reason", () => {
    expect(extractDelegateReason("DELEGATE design a microservice architecture")).toBe("design a microservice architecture")
  })

  it("does not false-positive on normal answers", () => {
    expect(hasDelegateSignal("2 + 2 is 4")).toBe(false)
    expect(hasDelegateSignal("The delegation protocol is a contract")).toBe(false)
  })

  it("flags refusals and instruction-style answers", () => {
    expect(isRefusalOrInstruction("I can't access your machine.")).toBe(true)
    expect(isRefusalOrInstruction("Here's how you can do it yourself:")).toBe(true)
    expect(isRefusalOrInstruction("Step 1: install npm")).toBe(true)
    expect(isRefusalOrInstruction("```bash\nnpm install\n```")).toBe(true)
  })

  it("does not flag plain answers as refusals", () => {
    expect(isRefusalOrInstruction("The capital of France is Paris.")).toBe(false)
    expect(isRefusalOrInstruction("I can see why you'd ask.")).toBe(false)
  })

  it("shouldDelegate combines both signals", () => {
    expect(shouldDelegate("DELEGATE big task")).toBe(true)
    expect(shouldDelegate("I'm just an AI, I can't do that.")).toBe(true)
    expect(shouldDelegate("Answer: 42")).toBe(false)
  })

  it("strips delegate control tokens", () => {
    expect(stripControlTokens("DELEGATE big task\n\nHere is the rest")).toBe("Here is the rest")
  })
})
