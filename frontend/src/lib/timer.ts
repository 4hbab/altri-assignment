/**
 * Meeting timer helpers (MT-5, docs/contracts.md section 5).
 *
 * The server owns the meeting state and the timer. The client only renders server timestamps:
 * it learns its clock offset from the server's `server_now`, then computes elapsed time from the
 * server's `section_started_at`. All arithmetic is on absolute UTC instants (milliseconds since
 * the epoch), so a DST change never moves the timer, and all rounding is floor-based.
 */

const ZONED_ISO_INSTANT =
  /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d{1,9})?)?(?:Z|[+-]\d{2}:\d{2})$/;

/**
 * Parse an ISO-8601 instant that carries an explicit zone (`Z` or `±hh:mm`).
 * A zone-less string would be read in the browser's local time zone, so it is rejected.
 */
export function parseIsoInstant(iso: string): number {
  if (!ZONED_ISO_INSTANT.test(iso)) {
    throw new RangeError(`Expected an ISO-8601 instant with a zone designator, got ${JSON.stringify(iso)}`);
  }
  const ms = Date.parse(iso);
  if (Number.isNaN(ms)) {
    throw new RangeError(`Invalid ISO-8601 instant ${JSON.stringify(iso)}`);
  }
  return ms;
}

function pad2(n: number): string {
  return n < 10 ? `0${n}` : String(n);
}

/** Whole seconds as "mm:ss"; minutes are not wrapped into hours ("61:05", "100:07"). */
function minutesSeconds(totalSeconds: number): string {
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds - minutes * 60;
  return `${pad2(minutes)}:${pad2(seconds)}`;
}

/**
 * Render a section timer.
 *   elapsed <= limit -> "mm:ss" counting up, overTime false (exactly the limit is not over time)
 *   elapsed >  limit -> "+mm:ss" of the overrun, overTime true
 * A negative or non-finite elapsed value (clock skew) is treated as 0.
 */
export function formatSectionTimer(
  elapsedSeconds: number,
  limitSeconds: number,
): { text: string; overTime: boolean } {
  const elapsed = Number.isFinite(elapsedSeconds) ? Math.max(0, Math.floor(elapsedSeconds)) : 0;
  const limit = Number.isFinite(limitSeconds) ? Math.max(0, Math.floor(limitSeconds)) : 0;
  if (elapsed > limit) {
    return { text: `+${minutesSeconds(elapsed - limit)}`, overTime: true };
  }
  return { text: minutesSeconds(elapsed), overTime: false };
}

/** Server clock minus client clock, in milliseconds, at the moment a server snapshot arrived. */
export function clockOffsetMs(serverNowIso: string, clientReceivedAtMs: number): number {
  return parseIsoInstant(serverNowIso) - clientReceivedAtMs;
}

/**
 * Whole seconds since the section started, on the server's clock:
 * floor((clientNowMs + offsetMs - start) / 1000), never negative.
 */
export function sectionElapsedSeconds(
  sectionStartedAtIso: string,
  offsetMs: number,
  clientNowMs: number,
): number {
  const elapsedMs = clientNowMs + offsetMs - parseIsoInstant(sectionStartedAtIso);
  return Math.max(0, Math.floor(elapsedMs / 1000));
}

/**
 * Milliseconds since the section started, on the server's clock:
 * clientNowMs + offsetMs - start, never negative. Rendered as the timer's `data-elapsed-ms`
 * so two browsers can be compared numerically (E2E-21, E2E-30). Whole milliseconds only.
 */
export function sectionElapsedMs(sectionStartedAtIso: string, offsetMs: number, clientNowMs: number): number {
  const elapsedMs = Math.floor(clientNowMs + offsetMs - parseIsoInstant(sectionStartedAtIso));
  return Math.max(0, elapsedMs);
}
