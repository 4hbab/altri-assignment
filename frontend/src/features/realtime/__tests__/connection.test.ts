/**
 * Pure parts of the team WebSocket client (src/features/realtime/connection.ts): message routing
 * (the `hello` resync), jittered backoff and the liveness decision (contracts.md section 4).
 */
import { QueryClient } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { ServerMessage } from "@/lib/api/types";

import {
  BACKOFF_MS,
  PING_INTERVAL_MS,
  backoffDelayMs,
  handleServerMessage,
  isConnectionSilent,
  type MessageContext,
} from "../connection";
import { T, meetingState } from "./fixtures";

vi.mock("@/lib/api/endpoints", () => ({ api: { meeting: vi.fn() } }));

function makeContext() {
  const queryClient = new QueryClient();
  const invalidate = vi.spyOn(queryClient, "invalidateQueries");
  const sync = {
    noteServerNow: vi.fn<MessageContext["sync"]["noteServerNow"]>(),
    applySnapshot: vi.fn<MessageContext["sync"]["applySnapshot"]>(async () => undefined),
    apply: vi.fn<MessageContext["sync"]["apply"]>(),
    timeSync: vi.fn<MessageContext["sync"]["timeSync"]>(),
  };
  const onConnected = vi.fn<() => void>();
  const ctx = { queryClient, teamId: "t1", sync, onConnected } satisfies MessageContext;
  return { invalidate, ctx };
}

let invalidate: ReturnType<typeof makeContext>["invalidate"];
let ctx: ReturnType<typeof makeContext>["ctx"];

const invalidatedKeys = () => invalidate.mock.calls.map((call) => call[0]?.queryKey);

beforeEach(() => {
  ({ invalidate, ctx } = makeContext());
});

describe("handleServerMessage", () => {
  it("hello: invalidates every team resource, resnapshots and reports connected (first connect too)", () => {
    const meeting = meetingState({ id: "mt1", server_now: T(1) });
    handleServerMessage({ type: "hello", server_now: T(1), meeting }, ctx);
    expect(invalidatedKeys()).toEqual([
      ["team", "t1", "scorecard"],
      ["team", "t1", "issues"],
      ["team", "t1", "todos"],
      ["team", "t1", "rocks"],
    ]);
    expect(ctx.sync.noteServerNow).toHaveBeenCalledWith(T(1));
    expect(ctx.sync.applySnapshot).toHaveBeenCalledWith(meeting);
    expect(ctx.onConnected).toHaveBeenCalledTimes(1);
  });

  it("hello: resyncs again on every reconnect", () => {
    const hello: ServerMessage = { type: "hello", server_now: T(1), meeting: null };
    handleServerMessage(hello, ctx);
    handleServerMessage(hello, ctx);
    expect(invalidate).toHaveBeenCalledTimes(8);
    expect(ctx.onConnected).toHaveBeenCalledTimes(2);
  });

  it("an invalidate prefix-matches the listed resources only (issues covers open and solved)", () => {
    handleServerMessage({ type: "invalidate", resources: ["issues"] }, ctx);
    expect(invalidatedKeys()).toEqual([["team", "t1", "issues"]]);
    expect(ctx.onConnected).not.toHaveBeenCalled();
  });

  it("meeting, time_sync, pong and error never report connected or invalidate", () => {
    const meeting = meetingState({ id: "mt1", server_now: T(2) });
    handleServerMessage({ type: "meeting", meeting }, ctx);
    handleServerMessage({ type: "time_sync", server_now: T(3) }, ctx);
    handleServerMessage({ type: "pong" }, ctx);
    handleServerMessage({ type: "error", code: "unsupported" }, ctx);
    expect(ctx.sync.apply).toHaveBeenCalledWith(meeting);
    expect(ctx.sync.timeSync).toHaveBeenCalledWith(T(3));
    expect(invalidate).not.toHaveBeenCalled();
    expect(ctx.onConnected).not.toHaveBeenCalled();
  });
});

describe("backoffDelayMs", () => {
  it("stays within [base/2, base] for each attempt and caps at the last base", () => {
    BACKOFF_MS.forEach((base, attempt) => {
      expect(backoffDelayMs(attempt, () => 0)).toBe(base / 2);
      expect(backoffDelayMs(attempt, () => 1)).toBe(base);
    });
    const last = BACKOFF_MS[BACKOFF_MS.length - 1] ?? 0;
    expect(backoffDelayMs(50, () => 0.5)).toBe(Math.floor(last * 0.75));
  });

  it("grows with consecutive failures (an accept-then-close loop backs off)", () => {
    const delays = [0, 1, 2, 3, 4].map((a) => backoffDelayMs(a, () => 0.5));
    for (let i = 1; i < delays.length; i++) expect(delays[i]).toBeGreaterThan(delays[i - 1] ?? 0);
  });

  it("jitters: different random draws give different delays", () => {
    expect(backoffDelayMs(3, () => 0.1)).not.toBe(backoffDelayMs(3, () => 0.9));
  });

  it("clamps a negative attempt and an out-of-range random value", () => {
    expect(backoffDelayMs(-2, () => 2)).toBe(BACKOFF_MS[0]);
  });
});

describe("isConnectionSilent", () => {
  const I = PING_INTERVAL_MS;

  it("is false while frames keep arriving", () => {
    expect(isConnectionSilent({ nowMs: 1_000 + I, lastFrameAtMs: 1_000, lastPingAtMs: 1_000 + I - 5 })).toBe(false);
  });

  it("is true after more than two intervals with the last ping unanswered", () => {
    expect(isConnectionSilent({ nowMs: 2 * I + 1, lastFrameAtMs: 0, lastPingAtMs: I })).toBe(true);
  });

  it("is false at exactly two intervals", () => {
    expect(isConnectionSilent({ nowMs: 2 * I, lastFrameAtMs: 0, lastPingAtMs: I })).toBe(false);
  });

  it("is true when nothing at all arrived after open (no ping sent yet)", () => {
    expect(isConnectionSilent({ nowMs: 2 * I + 1, lastFrameAtMs: 0, lastPingAtMs: null })).toBe(true);
  });

  it("is false in a throttled background tab whose last ping was answered", () => {
    // One timer tick a minute: the gap is long, but the pong came right after the last ping.
    expect(isConnectionSilent({ nowMs: 60_000, lastFrameAtMs: 120, lastPingAtMs: 100 })).toBe(false);
  });

  it("honours a custom interval", () => {
    expect(isConnectionSilent({ nowMs: 2_001, lastFrameAtMs: 0, lastPingAtMs: 500, pingIntervalMs: 1_000 })).toBe(true);
  });
});
