/**
 * Display formatting helpers (docs/contracts.md section 5).
 *
 * Week starts and due dates are plain company-time dates ("YYYY-MM-DD", America/Chicago).
 * They are never parsed with `new Date("YYYY-MM-DD")`: that reads them as UTC midnight, which
 * is the previous day in every zone west of UTC. Instead the parts are read directly and the
 * month name comes from a fixed table, so the label is the same in every time zone and locale.
 */

import { parseIsoInstant } from "./timer";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"] as const;

const PLAIN_DATE = /^(\d{4})-(\d{2})-(\d{2})$/;

function daysInMonth(year: number, month: number): number {
  if (month === 2) {
    const leap = (year % 4 === 0 && year % 100 !== 0) || year % 400 === 0;
    return leap ? 29 : 28;
  }
  return [4, 6, 9, 11].includes(month) ? 30 : 31;
}

/** Split a plain "YYYY-MM-DD" date into numbers, rejecting anything that is not a real date. */
export function parsePlainDate(value: string): { year: number; month: number; day: number } {
  const match = PLAIN_DATE.exec(value);
  if (!match) {
    throw new RangeError(`Expected a YYYY-MM-DD date, got ${JSON.stringify(value)}`);
  }
  const year = Number(match[1]);
  const month = Number(match[2]);
  const day = Number(match[3]);
  if (month < 1 || month > 12 || day < 1 || day > daysInMonth(year, month)) {
    throw new RangeError(`Not a calendar date: ${JSON.stringify(value)}`);
  }
  return { year, month, day };
}

/** Calendar arithmetic on a plain "YYYY-MM-DD" date ("2026-11-02" + 7 -> "2026-11-09"). No time zones. */
export function addDays(value: string, days: number): string {
  const { year, month, day } = parsePlainDate(value);
  return new Date(Date.UTC(year, month - 1, day + days)).toISOString().slice(0, 10);
}

/** "2026-11-02" -> "Nov 2". Also used for due dates ("Nov 18"). No time-zone shift. */
export function weekLabel(weekStart: string): string {
  const { month, day } = parsePlainDate(weekStart);
  return `${MONTHS[month - 1]} ${day}`;
}

/** "New deals closed · week of Nov 2" (U+00B7 middle dot). The name is kept verbatim. */
export function issueSourceLabel(source: { measurable_name: string; week_start: string }): string {
  return `${source.measurable_name} · week of ${weekLabel(source.week_start)}`;
}

/**
 * The server's To-Do completion rate as shown: 90 -> "90%", null -> "No To-Dos due".
 * The value is already rounded half up by the server; it is shown as-is, never re-rounded.
 */
export function formatPercent(rate: number | null): string {
  if (rate === null) return "No To-Dos due";
  return `${rate}%`;
}

/** The company time zone, used only to display server instants (created, solved, done times). */
export const COMPANY_TIME_ZONE = "America/Chicago";

const instantDateFormat = new Intl.DateTimeFormat("en-US", {
  timeZone: COMPANY_TIME_ZONE,
  month: "short",
  day: "numeric",
});

const instantDateTimeFormat = new Intl.DateTimeFormat("en-US", {
  timeZone: COMPANY_TIME_ZONE,
  month: "short",
  day: "numeric",
  hour: "numeric",
  minute: "2-digit",
});

/** A server instant as its company-time day, "Nov 11" (2026-11-12T05:30Z is still Nov 11 in Chicago). */
export function instantDateLabel(iso: string): string {
  return instantDateFormat.format(parseIsoInstant(iso));
}

/** A server instant as company-time day and time, "Nov 11, 9:00 AM". */
export function instantDateTimeLabel(iso: string): string {
  return instantDateTimeFormat.format(parseIsoInstant(iso));
}

/** A number as JSON delivered it, in JavaScript's default formatting (3.0 -> "3", 4.5 -> "4.5"). */
export function numberLabel(value: number): string {
  return String(value);
}

/**
 * A Measurable's goal (contracts.md section 5): "≥ 10", "≤ 3", "2–4" (en dash) or "= 1".
 * Missing bounds render as "?" rather than throwing, so a malformed row still displays.
 */
export function goalLabel(goal: { type: "at_least" | "at_most" | "between" | "exactly"; value?: number; min?: number; max?: number }): string {
  const n = (v: number | undefined) => (v === undefined || v === null ? "?" : numberLabel(v));
  switch (goal.type) {
    case "at_least":
      return `≥ ${n(goal.value)}`;
    case "at_most":
      return `≤ ${n(goal.value)}`;
    case "between":
      return `${n(goal.min)}–${n(goal.max)}`;
    case "exactly":
      return `= ${n(goal.value)}`;
  }
}

/**
 * A meeting rating average as the server computed it (already one decimal, half up, RULE-7),
 * shown with exactly one decimal place: 9 -> "9.0", 8.5 -> "8.5". The value is never re-rounded:
 * only a missing ".0" is added back (JSON drops it). null -> "No ratings yet".
 */
export function ratingLabel(rating: number | null): string {
  if (rating === null) return "No ratings yet";
  const text = String(rating);
  return /[.e]/.test(text) ? text : `${text}.0`;
}
