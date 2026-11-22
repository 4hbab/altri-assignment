/**
 * Runtime check of WebSocket frames (contracts.md section 4, "Server → client"). Anything that
 * is not a known message shape is ignored rather than trusted.
 */
import { INVALIDATABLE } from "@/lib/api/query-keys";
import type { InvalidatableResource, ServerMessage } from "@/lib/api/types";

const RESOURCES = new Set<InvalidatableResource>(INVALIDATABLE);

const isObject = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null;
const isMeeting = (v: unknown): boolean =>
  isObject(v) && typeof v.id === "string" && typeof v.section === "string" && typeof v.server_now === "string";

export function parseServerMessage(raw: string): ServerMessage | null {
  let data: unknown;
  try {
    data = JSON.parse(raw);
  } catch {
    return null;
  }
  if (!isObject(data) || typeof data.type !== "string") return null;
  switch (data.type) {
    case "hello":
      if (typeof data.server_now !== "string") return null;
      if (data.meeting !== null && !isMeeting(data.meeting)) return null;
      return data as ServerMessage;
    case "meeting":
      return isMeeting(data.meeting) ? (data as ServerMessage) : null;
    case "invalidate":
      if (!Array.isArray(data.resources)) return null;
      return {
        type: "invalidate",
        resources: data.resources.filter((r): r is InvalidatableResource => RESOURCES.has(r as InvalidatableResource)),
      };
    case "time_sync":
      return typeof data.server_now === "string" ? (data as ServerMessage) : null;
    case "pong":
      return { type: "pong" };
    case "error":
      return { type: "error", code: typeof data.code === "string" ? data.code : "unknown" };
    default:
      return null;
  }
}
