/**
 * MeetingSync (src/features/realtime/meeting-sync.ts) against a real TanStack QueryClient:
 * ordering of meeting states from pushes, REST responses and snapshots, the team-level floor,
 * and the server clock offset (MT-5, MT-6, MT-7; contracts.md section 4 "Real-time").
 */
import { QueryClient } from "@tanstack/react-query";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "@/lib/api/endpoints";
import { queryKeys } from "@/lib/api/query-keys";
import type { MeetingState } from "@/lib/api/types";

import { MeetingSync } from "../meeting-sync";
import { T, meetingState } from "./fixtures";

vi.mock("@/lib/api/endpoints", () => ({ api: { meeting: vi.fn() } }));

const TEAM = "team_lead";
const KEY = queryKeys.activeMeeting(TEAM);
const CLIENT_NOW = Date.UTC(2026, 10, 11, 14, 0, 0); // the client's clock runs one hour behind the server

let queryClient: QueryClient;
let sync: MeetingSync;
const shown = () => queryClient.getQueryData<MeetingState | null>(KEY);

beforeEach(() => {
  vi.mocked(api.meeting).mockReset();
  queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  sync = new MeetingSync(queryClient, TEAM, () => CLIENT_NOW);
});

describe("ordering within one meeting", () => {
  it("keeps a push at T2 when a REST response from T1 arrives after it", () => {
    sync.apply(meetingState({ id: "mt1", server_now: T(20), section: "ids" }));
    sync.apply(meetingState({ id: "mt1", server_now: T(10), section: "scorecard" }));
    expect(shown()?.section).toBe("ids");
    expect(shown()?.server_now).toBe(T(20));
  });

  it("accepts a state with the same server_now (a push and the REST response of one commit)", () => {
    sync.apply(meetingState({ id: "mt1", server_now: T(20), attendees: [] }));
    sync.apply(meetingState({ id: "mt1", server_now: T(20), attendees: [{ id: "u2", name: "Blake Brooks", role: "team_member" }] }));
    expect(shown()?.attendees).toHaveLength(1);
  });

  it("never turns an ended meeting active again, even with a later server_now", () => {
    sync.apply(meetingState({ id: "mt1", server_now: T(30), status: "ended", ended_at: T(30) }));
    sync.apply(meetingState({ id: "mt1", server_now: T(40), status: "active" }));
    expect(shown()?.status).toBe("ended");
  });

  it("always takes the end of the meeting on screen, even with an older server_now", () => {
    sync.apply(meetingState({ id: "mt1", server_now: T(30), section: "conclude" }));
    sync.apply(meetingState({ id: "mt1", server_now: T(25), status: "ended", ended_at: T(25) }));
    expect(shown()?.status).toBe("ended");
  });
});

describe("one team-level floor", () => {
  it("keeps M2 (T2) when M1's ended state from T1 arrives late", () => {
    sync.apply(meetingState({ id: "mt2", server_now: T(20) }));
    sync.apply(meetingState({ id: "mt1", server_now: T(10), status: "ended", ended_at: T(10) }));
    expect(shown()?.id).toBe("mt2");
    expect(shown()?.status).toBe("active");
  });

  it("drops an older active state of another meeting", () => {
    sync.apply(meetingState({ id: "mt2", server_now: T(20) }));
    sync.apply(meetingState({ id: "mt1", server_now: T(10) }));
    expect(shown()?.id).toBe("mt2");
  });

  it("takes a newer meeting after the previous one ended", () => {
    sync.apply(meetingState({ id: "mt1", server_now: T(10), status: "ended", ended_at: T(10) }));
    sync.apply(meetingState({ id: "mt2", server_now: T(20) }));
    expect(shown()?.id).toBe("mt2");
  });

  it("time_sync to an earlier instant lets a later push through", () => {
    sync.apply(meetingState({ id: "mt1", server_now: T(50), section: "ids" }));
    sync.timeSync(T(0)); // the test clock was moved back
    sync.apply(meetingState({ id: "mt1", server_now: T(5), section: "conclude" }));
    expect(shown()?.section).toBe("conclude");
  });

  it("does not set data when a stale state arrives before anything is cached", () => {
    sync.apply(meetingState({ id: "mt1", server_now: T(20) }));
    queryClient.removeQueries({ queryKey: KEY });
    sync.apply(meetingState({ id: "mt0", server_now: T(10) }));
    expect(shown()).toBeUndefined();
  });
});

describe("snapshots", () => {
  it("fetches the ended state when the snapshot says no meeting but an active one is shown", async () => {
    sync.apply(meetingState({ id: "mt1", server_now: T(10), section: "conclude" }));
    vi.mocked(api.meeting).mockResolvedValue(
      meetingState({ id: "mt1", server_now: T(60), status: "ended", ended_at: T(55) }),
    );
    await sync.applySnapshot(null);
    expect(api.meeting).toHaveBeenCalledWith(TEAM, "mt1");
    expect(shown()?.status).toBe("ended");
  });

  it("keeps an ended meeting on a live resnapshot, but not on a fresh load", async () => {
    sync.apply(meetingState({ id: "mt1", server_now: T(10), status: "ended", ended_at: T(10) }));
    await sync.applySnapshot(null);
    expect(shown()?.status).toBe("ended");
    expect(await sync.reconcileSnapshot(null, false)).toBeNull();
    expect(api.meeting).not.toHaveBeenCalled();
  });

  it("shows no meeting when there is none and nothing was shown", async () => {
    await sync.applySnapshot(null);
    expect(shown()).toBeNull();
  });
});

describe("clock offset", () => {
  it("is unknown (null) before the first server_now", () => {
    expect(sync.getOffsetMs()).toBeNull();
  });

  it("is server minus client once a server_now arrives", () => {
    sync.noteServerNow(T(0));
    expect(sync.getOffsetMs()).toBe(Date.parse(T(0)) - CLIENT_NOW);
  });

  it("is set by an accepted state", () => {
    sync.apply(meetingState({ id: "mt1", server_now: T(10) }));
    expect(sync.getOffsetMs()).toBe(Date.parse(T(10)) - CLIENT_NOW);
  });

  it("is unchanged by a rejected stale state", () => {
    sync.apply(meetingState({ id: "mt1", server_now: T(20) }));
    const before = sync.getOffsetMs();
    sync.apply(meetingState({ id: "mt1", server_now: T(10) }));
    expect(sync.getOffsetMs()).toBe(before);
  });

  it("ignores a malformed server_now and keeps the previous offset", () => {
    sync.noteServerNow(T(0));
    const before = sync.getOffsetMs();
    sync.noteServerNow("2026-11-11T15:00:00"); // no zone designator
    sync.apply(meetingState({ id: "mt1", server_now: "not a time" }));
    expect(sync.getOffsetMs()).toBe(before);
    expect(shown()).toBeUndefined();
  });
});
