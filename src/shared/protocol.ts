import type { RouterEvent, EventType } from "./types.js"

export function createEvent(type: EventType, data: unknown): RouterEvent {
  return { type, timestamp: new Date().toISOString(), data }
}
