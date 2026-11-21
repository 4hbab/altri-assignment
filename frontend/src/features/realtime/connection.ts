/**
 * The pure parts of the team WebSocket client (contracts.md section 4, "Real-time"), kept out of
 * the React provider so they can be unit-tested:
 *
 * - `handleServerMessage` routes one parsed frame to the cache and the MeetingSync. The server
 *   accepts the socket before it authorizes and registers it, so `hello` (not `onopen`) is the
 *   moment the channel is live: only then is the connection reported as connected, the backoff
 *   reset, and every team resource refetched (invalidations may have been missed while away, and
 *   on the first connect between the page's first fetch and the socket's registration).
 * - `backoffDelayMs` is the capped, jittered reconnect delay.
 * - `isConnectionSilent` decides when a socket that looks open is in fact dead.
 */
import type { QueryClient } from "@tanstack/react-query";

import { INVALIDATABLE, queryKeys } from "@/lib/api/query-keys";
import type { Id, ServerMessage } from "@/lib/api/types";

import type { MeetingSync } from "./meeting-sync";

/** How often the client pings. A healthy server answers each ping with a pong frame. */
export const PING_INTERVAL_MS = 10_000;

/** Base reconnect delays by attempt; the last one repeats. */
export const BACKOFF_MS: readonly number[] = [250, 500, 1_000, 2_000, 4_000];

export interface MessageContext {
  queryClient: QueryClient;
  teamId: Id;
  sync: Pick<MeetingSync, "noteServerNow" | "applySnapshot" | "apply" | "timeSync">;
  /** Called on every `hello`: the server has authorized and registered this socket. */
  onConnected: () => void;
}

function invalidateAll(queryClient: QueryClient, teamId: Id): void {
  for (const resource of INVALIDATABLE) {
    void queryClient.invalidateQueries({ queryKey: queryKeys.resource(teamId, resource) });
  }
}

export function handleServerMessage(message: ServerMessage, ctx: MessageContext): void {
  switch (message.type) {
    case "hello":
      // `hello.server_now` is a fresh clock reading (sent the moment the socket is registered).
      ctx.sync.noteServerNow(message.server_now);
      void ctx.sync.applySnapshot(message.meeting);
      invalidateAll(ctx.queryClient, ctx.teamId);
      ctx.onConnected();
      break;
    case "meeting":
      ctx.sync.apply(message.meeting);
      break;
    case "invalidate":
      for (const resource of message.resources) {
        void ctx.queryClient.invalidateQueries({ queryKey: queryKeys.resource(ctx.teamId, resource) });
      }
      break;
    case "time_sync":
      ctx.sync.timeSync(message.server_now);
      break;
    case "pong":
    case "error":
      break;
  }
}

/**
 * Reconnect delay for `attempt` (0-based): "equal jitter", a uniformly random value in
 * [base/2, base], so many tabs dropped by one server restart do not reconnect in lockstep.
 * `random` is injectable for tests.
 */
export function backoffDelayMs(attempt: number, random: () => number = Math.random): number {
  const index = Math.min(Math.max(0, Math.floor(attempt)), BACKOFF_MS.length - 1);
  const base = BACKOFF_MS[index] ?? BACKOFF_MS[BACKOFF_MS.length - 1] ?? 4_000;
  const r = Math.min(Math.max(random(), 0), 1);
  return Math.floor(base / 2 + (base / 2) * r);
}

/**
 * True when the socket should be treated as dead: no frame for more than two ping intervals,
 * and the last ping (if any was sent) has not been answered by a later frame.
 *
 * The second condition keeps a background tab alive: browsers throttle its timers to as little
 * as one tick a minute, so the gap since the last frame can be long even though every ping was
 * answered promptly.
 */
export function isConnectionSilent({
  nowMs,
  lastFrameAtMs,
  lastPingAtMs,
  pingIntervalMs = PING_INTERVAL_MS,
}: {
  nowMs: number;
  lastFrameAtMs: number;
  lastPingAtMs: number | null;
  pingIntervalMs?: number;
}): boolean {
  const pingAnswered = lastPingAtMs !== null && lastFrameAtMs >= lastPingAtMs;
  return !pingAnswered && nowMs - lastFrameAtMs > 2 * pingIntervalMs;
}
