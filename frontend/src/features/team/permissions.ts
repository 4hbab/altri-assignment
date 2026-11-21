/**
 * What the UI offers to whom (AUTH-4). These only decide which controls are rendered; the server
 * enforces every rule again (Observers get 403, other teams 404), so hiding is never the control.
 */
import type { MeetingState, Role, UserRef } from "@/lib/api/types";

/** Admins and Team Members write Scorecard, Issues and To-Dos; Observers read only. */
export const canWrite = (role: Role): boolean => role !== "observer";

/** Admins and Team Members can start (and so facilitate) a meeting. */
export const canStartMeeting = (role: Role): boolean => role !== "observer";

export const isFacilitator = (meeting: MeetingState, me: UserRef): boolean => meeting.facilitator.id === me.id;

export const isAttendee = (meeting: MeetingState, me: UserRef): boolean =>
  meeting.attendees.some((a) => a.id === me.id);

/** Attending Admins and Team Members rate in Conclude while the meeting is active (MT-8). */
export const canRate = (meeting: MeetingState, me: UserRef & { role: Role }): boolean =>
  meeting.status === "active" && meeting.section === "conclude" && me.role !== "observer" && isAttendee(meeting, me);
