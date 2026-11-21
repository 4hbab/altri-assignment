"use client";

/**
 * One WebSocket per team page (`WS /api/teams/{t}/ws`, same origin through the reverse proxy).
 *
 * - The server accepts the socket before it checks the Origin, the session and the team, so an
 *   open socket proves nothing. `hello` does: it is sent only after the socket is authorized and
 *   registered. So `hello` (never `onopen`) marks the channel `connected`, resets the backoff,
 *   resnapshots the meeting and refetches every team resource (see connection.ts).
 * - `meeting` replaces the meeting state; `invalidate` refetches the listed resources; `time_sync`
 *   recomputes the clock offset.
 * - Any close (network drop, server restart), a silent socket (no frame for two ping intervals,
 *   last ping unanswered) or the browser going offline moves to `reconnecting` and retries with
 *   capped, jittered backoff; immediately when the browser reports it is back online. A socket
 *   that is accepted and then closed before `hello` keeps backing off. 4401/4404/4403 are final;
 *   4401 also clears every cached team resource before going back to sign-in.
 * - Test builds (NEXT_PUBLIC_APP_ENV=test only) expose `window.__l10Test.dropRealtime()`, which
 *   drops the socket exactly like a network failure (E2E-30).
 */
import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

import type { Id } from "@/lib/api/types";

import { backoffDelayMs, handleServerMessage, isConnectionSilent, PING_INTERVAL_MS } from "./connection";
import { MeetingSync } from "./meeting-sync";
import { parseServerMessage } from "./messages";

export type ConnectionState = "connected" | "reconnecting" | "disconnected";

interface RealtimeContextValue {
  state: ConnectionState;
  /** True until the first `hello`, so the indicator can say "Connecting". */
  neverConnected: boolean;
  sync: MeetingSync;
}

const RealtimeContext = createContext<RealtimeContextValue | null>(null);

/** Close codes after which retrying cannot help (contracts.md section 4, handshake). */
const FINAL_CLOSE_CODES = new Set([4401, 4403, 4404]);
const PING = JSON.stringify({ type: "ping" });

declare global {
  interface Window {
    __l10Test?: { dropRealtime(): void };
  }
}

function socketUrl(teamId: Id): string {
  const scheme = window.location.protocol === "https:" ? "wss" : "ws";
  return `${scheme}://${window.location.host}/api/teams/${encodeURIComponent(teamId)}/ws`;
}

/** Mounted once per team (the team layout keys its subtree by team id). */
export function TeamRealtimeProvider({ teamId, children }: { teamId: Id; children: ReactNode }) {
  const queryClient = useQueryClient();
  const router = useRouter();
  const [sync] = useState(() => new MeetingSync(queryClient, teamId));
  const [state, setState] = useState<ConnectionState>("disconnected");
  const [neverConnected, setNeverConnected] = useState(true);

  useEffect(() => {
    let socket: WebSocket | null = null;
    let retryTimer: ReturnType<typeof setTimeout> | undefined;
    let pingTimer: ReturnType<typeof setInterval> | undefined;
    let attempt = 0;
    let stopped = false;
    // Liveness of the current socket. Wall-clock reads here measure the transport, not business time.
    let lastFrameAt = 0;
    let lastPingAt: number | null = null;

    const onConnected = () => {
      attempt = 0;
      setState("connected");
      setNeverConnected(false);
    };

    const detach = (ws: WebSocket) => {
      ws.onopen = null;
      ws.onmessage = null;
      ws.onclose = null;
      ws.onerror = null;
    };

    const clearTimers = () => {
      if (retryTimer) clearTimeout(retryTimer);
      if (pingTimer) clearInterval(pingTimer);
      retryTimer = undefined;
      pingTimer = undefined;
    };

    const scheduleReconnect = (delayMs?: number) => {
      if (stopped) return;
      clearTimers();
      setState("reconnecting");
      const delay = delayMs ?? backoffDelayMs(attempt);
      attempt += 1;
      retryTimer = setTimeout(connect, delay);
    };

    /** Drop the current socket as if the network failed, then reconnect. */
    const drop = () => {
      if (socket) {
        const ws = socket;
        socket = null;
        detach(ws);
        try {
          ws.close();
        } catch {
          // already closed
        }
      }
      scheduleReconnect();
    };

    function connect() {
      if (stopped) return;
      clearTimers();
      let ws: WebSocket;
      try {
        ws = new WebSocket(socketUrl(teamId));
      } catch {
        scheduleReconnect();
        return;
      }
      socket = ws;
      ws.onopen = () => {
        // Not "connected" yet: the server has not authorized this socket until it sends `hello`.
        lastFrameAt = Date.now();
        lastPingAt = null;
        pingTimer = setInterval(() => {
          if (socket !== ws) return;
          const now = Date.now();
          if (isConnectionSilent({ nowMs: now, lastFrameAtMs: lastFrameAt, lastPingAtMs: lastPingAt })) {
            drop();
            return;
          }
          if (ws.readyState === WebSocket.OPEN) {
            ws.send(PING);
            lastPingAt = now;
          }
        }, PING_INTERVAL_MS);
      };
      ws.onmessage = (event: MessageEvent) => {
        lastFrameAt = Date.now();
        const message = typeof event.data === "string" ? parseServerMessage(event.data) : null;
        if (message) handleServerMessage(message, { queryClient, teamId, sync, onConnected });
      };
      ws.onclose = (event: CloseEvent) => {
        if (socket !== ws) return;
        socket = null;
        detach(ws);
        if (FINAL_CLOSE_CODES.has(event.code)) {
          clearTimers();
          setState("disconnected");
          if (event.code === 4401) {
            // The session is gone: no team data may outlive it in this tab.
            queryClient.clear();
            router.replace("/");
          }
          return;
        }
        scheduleReconnect();
      };
      ws.onerror = () => {
        // The close event that follows decides what happens next.
      };
    }

    const onOnline = () => {
      if (!socket || socket.readyState !== WebSocket.OPEN) {
        if (socket) {
          detach(socket);
          socket.close();
          socket = null;
        }
        scheduleReconnect(0);
      }
    };

    connect();
    window.addEventListener("online", onOnline);
    window.addEventListener("offline", drop);
    const testBuild = process.env.NEXT_PUBLIC_APP_ENV === "test";
    if (testBuild) window.__l10Test = { dropRealtime: drop };

    return () => {
      stopped = true;
      clearTimers();
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", drop);
      if (testBuild && window.__l10Test?.dropRealtime === drop) delete window.__l10Test;
      if (socket) {
        detach(socket);
        socket.close();
        socket = null;
      }
    };
  }, [queryClient, router, sync, teamId]);

  const value = useMemo(() => ({ state, neverConnected, sync }), [state, neverConnected, sync]);
  return <RealtimeContext.Provider value={value}>{children}</RealtimeContext.Provider>;
}

export function useTeamRealtime(): RealtimeContextValue {
  const value = useContext(RealtimeContext);
  if (!value) throw new Error("useTeamRealtime must be used inside <TeamRealtimeProvider>");
  return value;
}
