/**
 * Display formatting helpers (docs/contracts.md section 5).
 *
 * Week starts and due dates are plain company-time dates ("YYYY-MM-DD", America/Chicago).
 * They are never parsed with `new Date("YYYY-MM-DD")`: that reads them as UTC midnight, which
 * is the previous day in every zone west of UTC. Instead the parts are read directly and the
 * month name comes from a fixed table, so the label is the same in every time zone and locale.
 */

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
