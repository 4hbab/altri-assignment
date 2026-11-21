"use client";

/**
 * One WebSocket per team page (`WS /api/teams/{t}/ws`, same origin through the reverse proxy).
 *
 * - `hello` is the snapshot: it sets the meeting state and the server clock offset. After a
 *   reconnect every team resource is also refetched, because invalidations may have been missed.
 * - `meeting` replaces the meeting state; `invalidate` refetches the listed resources; `time_sync`
 *   recomputes the clock offset.
 * - Any close (network drop, server restart) moves to `reconnecting` and retries with capped
 *   backoff, immediately when the browser reports it is back online. 4401/4404/4403 are final.
 * - Test builds (NEXT_PUBLIC_APP_ENV=test only) expose `window.__l10Test.dropRealtime()`, which
 *   drops the socket exactly like a network failure (E2E-30).
 */
import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useMemo, useState, type ReactNode } from "react";

import { INVALIDATABLE, queryKeys } from "@/lib/api/query-keys";
import type { Id, ServerMessage } from "@/lib/api/types";

import { MeetingSync } from "./meeting-sync";
import { parseServerMessage } from "./messages";

export type ConnectionState = "connected" | "reconnecting" | "disconnected";

interface RealtimeContextValue {
  state: ConnectionState;
  /** True until the first successful connection, so the indicator can say "Connecting". */
  neverConnected: boolean;
  sync: MeetingSync;
}

const RealtimeContext = createContext<RealtimeContextValue | null>(null);

const PING_INTERVAL_MS = 20_000;
const BACKOFF_MS = [250, 500, 1_000, 2_000, 4_000] as const;
/** Close codes after which retrying cannot help (contracts.md section 4, handshake). */
const FINAL_CLOSE_CODES = new Set([4401, 4403, 4404]);

declare global {
  interface Window {
    __l10Test?: { dropRealtime(): void };
  }
}

function socketUrl(teamId: Id): string {
  const scheme = window.location.protocol === "https:" ? "wss" : "ws";
  return `${scheme}://${window.location.host}/api/teams/${encodeURIComponent(teamId)}/ws`;
}

export function TeamRealtimeProvider({ teamId, children }: { teamId: Id; children: ReactNode }) {
  const queryClient = useQueryClient();
  const router = useRouter();
  const sync = useMemo(() => new MeetingSync(queryClient, teamId), [queryClient, teamId]);
  const [state, setState] = useState<ConnectionState>("disconnected");
  const [neverConnected, setNeverConnected] = useState(true);

  useEffect(() => {
    let socket: WebSocket | null = null;
    let retryTimer: ReturnType<typeof setTimeout> | undefined;
    let pingTimer: ReturnType<typeof setInterval> | undefined;
    let attempt = 0;
    let hasConnected = false;
    let stopped = false;

    const handleMessage = (message: ServerMessage) => {
      switch (message.type) {
        case "hello":
          sync.noteServerNow(message.server_now);
          void sync.applySnapshot(message.meeting);
          break;
        case "meeting":
          sync.apply(message.meeting);
          break;
        case "invalidate":
          for (const resource of message.resources) {
            void queryClient.invalidateQueries({ queryKey: queryKeys.resource(teamId, resource) });
          }
          break;
        case "time_sync":
          sync.timeSync(message.server_now);
          break;
        case "pong":
        case "error":
          break;
      }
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
      const delay = delayMs ?? BACKOFF_MS[Math.min(attempt, BACKOFF_MS.length - 1)] ?? 4_000;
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
        attempt = 0;
        setState("connected");
        setNeverConnected(false);
        if (hasConnected) {
          // Missed invalidations while away: refetch every team resource. `hello` resnapshots the meeting.
          for (const resource of INVALIDATABLE) {
            void queryClient.invalidateQueries({ queryKey: queryKeys.resource(teamId, resource) });
          }
        }
        hasConnected = true;
        pingTimer = setInterval(() => {
          if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: "ping" }));
        }, PING_INTERVAL_MS);
      };
      ws.onmessage = (event: MessageEvent) => {
        const message = typeof event.data === "string" ? parseServerMessage(event.data) : null;
        if (message) handleMessage(message);
      };
      ws.onclose = (event: CloseEvent) => {
        if (socket !== ws) return;
        socket = null;
        detach(ws);
        if (FINAL_CLOSE_CODES.has(event.code)) {
          clearTimers();
          setState("disconnected");
          if (event.code === 4401) router.replace("/");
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
        attempt = 0;
        scheduleReconnect(0);
      }
    };

    connect();
    window.addEventListener("online", onOnline);
    const testBuild = process.env.NEXT_PUBLIC_APP_ENV === "test";
    if (testBuild) window.__l10Test = { dropRealtime: drop };

    return () => {
      stopped = true;
      clearTimers();
      window.removeEventListener("online", onOnline);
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
