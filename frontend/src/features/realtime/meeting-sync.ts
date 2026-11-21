/**
 * Keeps the cached meeting state and the server clock offset coherent across the three ways a
 * MeetingState arrives: the WebSocket snapshot (`hello`), WebSocket `meeting` pushes, and REST
 * responses to this browser's own actions.
 *
 * Ordering: one floor per team (the active-meeting key holds one meeting at a time). A state
 * whose `server_now` is older than the newest one already applied is dropped, whatever its id:
 * a REST response that arrives after a newer push, or an old meeting's late "ended" state after
 * a new meeting started. Guards on top of the floor:
 * - an ended meeting never becomes active again (same id), even with a later `server_now`;
 * - another meeting's "ended" state never replaces the active meeting on screen;
 * - the "ended" state of the meeting on screen is always taken, since ending is terminal.
 * `time_sync` (a test clock jump) lowers the floor when the clock moved back.
 *
 * Clock: the offset (server minus client) is unknown (`null`) until the first `server_now`
 * arrives; the section timer renders a placeholder until then. It is updated by `hello`,
 * `time_sync`, and by states that pass the floor (a stale state's `server_now` was read long
 * before it arrived, so it would skew the offset). The server owns the timer; the client only
 * renders from its timestamps.
 */
import type { QueryClient } from "@tanstack/react-query";

import { api } from "@/lib/api/endpoints";
import { queryKeys } from "@/lib/api/query-keys";
import type { Id, Instant, MeetingState } from "@/lib/api/types";
import { clockOffsetMs, parseIsoInstant } from "@/lib/timer";

export type ActiveMeeting = MeetingState | null;

function instantOrNull(iso: string): number | null {
  try {
    return parseIsoInstant(iso);
  } catch {
    return null;
  }
}

export class MeetingSync {
  private offsetMs: number | null = null;
  private floor = -Infinity;

  constructor(
    private readonly queryClient: QueryClient,
    private readonly teamId: Id,
    /** The client's wall clock, used only to measure the offset; injectable for tests. */
    private readonly clientNowMs: () => number = () => Date.now(),
  ) {}

  /** Server clock minus client clock, or `null` before the first `server_now` arrived. */
  getOffsetMs(): number | null {
    return this.offsetMs;
  }

  noteServerNow(serverNow: Instant, receivedAtMs: number = this.clientNowMs()): void {
    try {
      this.offsetMs = clockOffsetMs(serverNow, receivedAtMs);
    } catch {
      // A malformed timestamp must not break the page; keep the previous offset.
    }
  }

  /** `time_sync`: recompute the offset and let states after a backwards jump through. */
  timeSync(serverNow: Instant): void {
    this.noteServerNow(serverNow);
    const now = instantOrNull(serverNow);
    if (now !== null && this.floor > now) this.floor = now;
  }

  private get key() {
    return queryKeys.activeMeeting(this.teamId);
  }

  private current(): ActiveMeeting | undefined {
    return this.queryClient.getQueryData<ActiveMeeting>(this.key);
  }

  /**
   * The state to show when `next` arrives: `next` if it is accepted, otherwise the state already
   * cached (`undefined` when nothing is cached yet). Updates the floor and the offset on accept.
   */
  reconcile(next: MeetingState): ActiveMeeting | undefined {
    const prev = this.current();
    const at = instantOrNull(next.server_now);
    if (at === null) return prev;
    const sameMeeting = prev != null && prev.id === next.id;
    // An ended meeting never becomes active again.
    if (sameMeeting && prev.status === "ended" && next.status === "active") return prev;
    // Another meeting's end says nothing about the active one on screen (one active per team).
    if (prev != null && !sameMeeting && prev.status === "active" && next.status === "ended") return prev;
    const fresh = at >= this.floor;
    const endsShown = sameMeeting && prev.status === "active" && next.status === "ended";
    if (!fresh && !endsShown) return prev;
    if (fresh) {
      this.floor = at;
      this.noteServerNow(next.server_now);
    }
    return next;
  }

  /** Apply a MeetingState from a push or a REST response. */
  apply(next: MeetingState): void {
    const value = this.reconcile(next);
    if (value !== undefined && value !== this.current()) {
      this.queryClient.setQueryData<ActiveMeeting>(this.key, value);
    }
  }

  /**
   * Reconcile a snapshot (`hello` or GET /meetings/active). `null` means no meeting is active:
   * - if this tab was showing an active meeting, it ended meanwhile (e.g. while offline), so the
   *   ended state is fetched and its summary shown;
   * - an ended meeting already on screen is kept only when `keepEnded` (a live socket resnapshot
   *   on the same page); a fresh page load or remount starts from "no meeting in progress".
   */
  async reconcileSnapshot(next: ActiveMeeting, keepEnded: boolean): Promise<ActiveMeeting> {
    if (next) return this.reconcile(next) ?? null;
    const prev = this.current();
    if (!prev) return null;
    if (prev.status === "ended") return keepEnded ? prev : null;
    try {
      return this.reconcile(await api.meeting(this.teamId, prev.id)) ?? null;
    } catch {
      return null;
    }
  }

  /** Apply a WebSocket `hello` snapshot. */
  async applySnapshot(next: ActiveMeeting): Promise<void> {
    const value = await this.reconcileSnapshot(next, true);
    this.queryClient.setQueryData<ActiveMeeting>(this.key, value);
  }

  /** After a refused meeting command: refetch, unless the meeting on screen has already ended. */
  refetchIfActive(): void {
    if (this.current()?.status === "active") void this.queryClient.invalidateQueries({ queryKey: this.key });
  }
}
