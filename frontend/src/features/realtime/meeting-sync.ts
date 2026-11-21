/**
 * Keeps the cached meeting state and the server clock offset coherent across the three ways a
 * MeetingState arrives: the WebSocket snapshot (`hello`), WebSocket `meeting` pushes, and REST
 * responses to this browser's own actions.
 *
 * Ordering: a REST response can arrive after a newer push (another person acted in between), so a
 * state for the same meeting is applied only if its `server_now` is not older than the last one
 * applied. `time_sync` (a test clock jump) lowers that floor if the clock moved back.
 *
 * Clock: every `server_now` received updates the offset (server minus client); the section timer
 * reads it on each tick. The server owns the timer; the client only renders from its timestamps.
 */
import type { QueryClient } from "@tanstack/react-query";

import { api } from "@/lib/api/endpoints";
import { queryKeys } from "@/lib/api/query-keys";
import type { Id, Instant, MeetingState } from "@/lib/api/types";
import { clockOffsetMs, parseIsoInstant } from "@/lib/timer";

export type ActiveMeeting = MeetingState | null;

export class MeetingSync {
  private offsetMs = 0;
  private readonly floors = new Map<Id, number>();

  constructor(
    private readonly queryClient: QueryClient,
    private readonly teamId: Id,
  ) {}

  /** Server clock minus client clock, from the most recent `server_now`. */
  getOffsetMs(): number {
    return this.offsetMs;
  }

  noteServerNow(serverNow: Instant, receivedAtMs: number = Date.now()): void {
    try {
      this.offsetMs = clockOffsetMs(serverNow, receivedAtMs);
    } catch {
      // A malformed timestamp must not break the page; keep the previous offset.
    }
  }

  /** `time_sync`: recompute the offset and let states after a backwards jump through. */
  timeSync(serverNow: Instant): void {
    this.noteServerNow(serverNow);
    const now = parseIsoInstant(serverNow);
    for (const [id, floor] of this.floors) if (floor > now) this.floors.set(id, now);
  }

  private get key() {
    return queryKeys.activeMeeting(this.teamId);
  }

  private current(): ActiveMeeting | undefined {
    return this.queryClient.getQueryData<ActiveMeeting>(this.key);
  }

  /** The state to keep when `next` arrives for display. Pure apart from the floor bookkeeping. */
  reconcile(next: MeetingState): MeetingState {
    this.noteServerNow(next.server_now);
    const prev = this.current();
    if (prev && prev.id === next.id) {
      // An ended meeting never becomes active again.
      if (prev.status === "ended" && next.status === "active") return prev;
      const endsNow = prev.status === "active" && next.status === "ended";
      const at = parseIsoInstant(next.server_now);
      if (!endsNow && at < (this.floors.get(next.id) ?? -Infinity)) return prev;
      this.floors.set(next.id, at);
    } else {
      this.floors.set(next.id, parseIsoInstant(next.server_now));
    }
    return next;
  }

  /** Apply a MeetingState from a push or a REST response. */
  apply(next: MeetingState): void {
    this.queryClient.setQueryData<ActiveMeeting>(this.key, this.reconcile(next));
  }

  /**
   * Reconcile a snapshot (`hello` or GET /meetings/active). `null` means no meeting is active:
   * - if this tab was showing an active meeting, it ended meanwhile (e.g. while offline), so the
   *   ended state is fetched and its summary shown;
   * - an ended meeting already on screen is kept only when `keepEnded` (a live socket resnapshot
   *   on the same page); a fresh page load or remount starts from "no meeting in progress".
   */
  async reconcileSnapshot(next: ActiveMeeting, keepEnded: boolean): Promise<ActiveMeeting> {
    if (next) return this.reconcile(next);
    const prev = this.current();
    if (!prev) return null;
    if (prev.status === "ended") return keepEnded ? prev : null;
    try {
      return this.reconcile(await api.meeting(this.teamId, prev.id));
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
