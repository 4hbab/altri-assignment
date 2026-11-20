/**
 * Unit tests for frontend/src/lib/timer.ts (docs/contracts.md section 5, "Unit-tested helpers").
 *
 *   formatSectionTimer(elapsedSeconds, limitSeconds) -> { text, overTime }
 *     elapsed <= limit -> "mm:ss" counting up (minutes may exceed 59: "61:05"), overTime false
 *     elapsed >  limit -> "+mm:ss" of (elapsed - limit), overTime true
 *   clockOffsetMs(serverNowIso, clientReceivedAtMs) -> server - client
 *   sectionElapsedSeconds(sectionStartedAtIso, offsetMs, clientNowMs)
 *     floor((clientNowMs + offsetMs - start) / 1000), never negative
 *
 * The server owns the timer (MT-5); these helpers only render server timestamps.
 */
import { describe, expect, it } from 'vitest';
import { clockOffsetMs, formatSectionTimer, sectionElapsedSeconds } from '../timer';

const SCORECARD = 5 * 60; // 300 s
const IDS = 60 * 60; // 3600 s
const CONCLUDE = 10 * 60; // 600 s

describe('formatSectionTimer', () => {
  it('FE-01 0 s shows 00:00 and is not over time', () => {
    expect(formatSectionTimer(0, SCORECARD)).toEqual({ text: '00:00', overTime: false });
  });

  it('FE-02 pads minutes and seconds to two digits while counting up', () => {
    expect(formatSectionTimer(5, SCORECARD)).toEqual({ text: '00:05', overTime: false });
    expect(formatSectionTimer(65, SCORECARD)).toEqual({ text: '01:05', overTime: false });
    expect(formatSectionTimer(130, SCORECARD)).toEqual({ text: '02:10', overTime: false });
  });

  it('FE-03 limit - 1 s is still counting up, not over time', () => {
    expect(formatSectionTimer(SCORECARD - 1, SCORECARD)).toEqual({ text: '04:59', overTime: false });
  });

  it('FE-04 exactly the limit is not over time', () => {
    expect(formatSectionTimer(SCORECARD, SCORECARD)).toEqual({ text: '05:00', overTime: false });
    expect(formatSectionTimer(CONCLUDE, CONCLUDE)).toEqual({ text: '10:00', overTime: false });
    expect(formatSectionTimer(IDS, IDS)).toEqual({ text: '60:00', overTime: false });
  });

  it('FE-05 limit + 1 s is over time and shows the overrun as +mm:ss', () => {
    expect(formatSectionTimer(SCORECARD + 1, SCORECARD)).toEqual({ text: '+00:01', overTime: true });
    expect(formatSectionTimer(IDS + 1, IDS)).toEqual({ text: '+00:01', overTime: true });
  });

  it('FE-06 a 360 s Scorecard shows +01:00 (E2E-27)', () => {
    expect(formatSectionTimer(360, SCORECARD)).toEqual({ text: '+01:00', overTime: true });
    expect(formatSectionTimer(365, SCORECARD)).toEqual({ text: '+01:05', overTime: true });
  });

  it('FE-07 minutes are not wrapped at 60 when counting up', () => {
    // 61:05 counting up needs a limit above it; minutes never roll into hours.
    expect(formatSectionTimer(3665, 4000)).toEqual({ text: '61:05', overTime: false });
    expect(formatSectionTimer(IDS - 1, IDS)).toEqual({ text: '59:59', overTime: false });
    expect(formatSectionTimer(100 * 60 + 7, 7200)).toEqual({ text: '100:07', overTime: false });
  });

  it('FE-08 minutes are not wrapped at 60 when over time', () => {
    expect(formatSectionTimer(SCORECARD + 3665, SCORECARD)).toEqual({ text: '+61:05', overTime: true });
    expect(formatSectionTimer(IDS + IDS, IDS)).toEqual({ text: '+60:00', overTime: true });
  });

  it('FE-09 a negative elapsed value (clock skew) is clamped to 00:00, not over time', () => {
    // Not stated for formatSectionTimer in the contract; sectionElapsedSeconds never returns a
    // negative, and this keeps a stray negative from rendering "-1:-5" or "+…".
    expect(formatSectionTimer(-1, SCORECARD)).toEqual({ text: '00:00', overTime: false });
    expect(formatSectionTimer(-65, SCORECARD)).toEqual({ text: '00:00', overTime: false });
  });
});

describe('clockOffsetMs', () => {
  const SERVER_NOW_ISO = '2026-11-11T15:00:00Z';
  const SERVER_NOW_MS = Date.UTC(2026, 10, 11, 15, 0, 0);

  it('FE-10 is zero when the client clock agrees with the server', () => {
    expect(clockOffsetMs(SERVER_NOW_ISO, SERVER_NOW_MS)).toBe(0);
  });

  it('FE-11 is positive when the client clock is behind the server', () => {
    expect(clockOffsetMs(SERVER_NOW_ISO, SERVER_NOW_MS - 2_500)).toBe(2_500);
  });

  it('FE-12 is negative when the client clock is ahead of the server', () => {
    expect(clockOffsetMs(SERVER_NOW_ISO, SERVER_NOW_MS + 4_000)).toBe(-4_000);
  });

  it('FE-13 handles large offsets (a client clock that is years off)', () => {
    const clientMs = Date.UTC(2024, 0, 1, 0, 0, 0);
    expect(clockOffsetMs(SERVER_NOW_ISO, clientMs)).toBe(SERVER_NOW_MS - clientMs);
  });

  it('FE-14 reads the ISO timestamp as UTC regardless of the local time zone', () => {
    // A test clock pinned on the DST night (2026-11-01, America/Chicago) must not shift by an hour.
    expect(clockOffsetMs('2026-11-01T06:30:00Z', Date.UTC(2026, 10, 1, 6, 30, 0))).toBe(0);
    expect(clockOffsetMs('2026-11-01T07:30:00Z', Date.UTC(2026, 10, 1, 6, 30, 0))).toBe(3_600_000);
  });
});

describe('sectionElapsedSeconds', () => {
  const START_ISO = '2026-11-11T15:00:00Z';
  const START_MS = Date.UTC(2026, 10, 11, 15, 0, 0);

  it('FE-15 is 0 at the instant the section started', () => {
    expect(sectionElapsedSeconds(START_ISO, 0, START_MS)).toBe(0);
  });

  it('FE-16 floors to whole seconds (never rounds up)', () => {
    expect(sectionElapsedSeconds(START_ISO, 0, START_MS + 999)).toBe(0);
    expect(sectionElapsedSeconds(START_ISO, 0, START_MS + 1_000)).toBe(1);
    expect(sectionElapsedSeconds(START_ISO, 0, START_MS + 1_500)).toBe(1);
    expect(sectionElapsedSeconds(START_ISO, 0, START_MS + 1_999)).toBe(1);
    expect(sectionElapsedSeconds(START_ISO, 0, START_MS + 299_999)).toBe(299);
  });

  it('FE-17 applies a positive offset (client clock behind the server)', () => {
    // Client reads 25 s before the start, but the server is 30 s ahead: 5 s have elapsed.
    expect(sectionElapsedSeconds(START_ISO, 30_000, START_MS - 25_000)).toBe(5);
  });

  it('FE-18 applies a negative offset (client clock ahead of the server)', () => {
    // Client reads 70.5 s after the start, but runs 10 s fast: 60 s have elapsed.
    expect(sectionElapsedSeconds(START_ISO, -10_000, START_MS + 70_500)).toBe(60);
  });

  it('FE-19 is never negative (clamped to 0)', () => {
    expect(sectionElapsedSeconds(START_ISO, 0, START_MS - 5_000)).toBe(0);
    expect(sectionElapsedSeconds(START_ISO, 0, START_MS - 1)).toBe(0);
    // An offset can also push "server now" before the start.
    expect(sectionElapsedSeconds(START_ISO, -5_000, START_MS + 2_000)).toBe(0);
  });

  it('FE-20 counts past an hour without wrapping', () => {
    expect(sectionElapsedSeconds(START_ISO, 0, START_MS + 3_725_000)).toBe(3_725);
  });

  it('FE-21 uses absolute instants, so a section spanning the DST change is not off by an hour', () => {
    // 2026-11-01 07:00Z is 02:00 CDT -> 01:00 CST in Chicago. One real minute is one minute.
    expect(sectionElapsedSeconds('2026-11-01T06:59:30Z', 0, Date.UTC(2026, 10, 1, 7, 0, 30))).toBe(60);
  });

  it('FE-22 composes with clockOffsetMs and formatSectionTimer like the meeting page', () => {
    // Server says now = start + 361 s; the client clock is 2 s fast.
    const serverNowIso = '2026-11-11T15:06:01Z';
    const receivedAt = Date.UTC(2026, 10, 11, 15, 6, 3);
    const offset = clockOffsetMs(serverNowIso, receivedAt);
    expect(offset).toBe(-2_000);
    const elapsed = sectionElapsedSeconds(START_ISO, offset, receivedAt + 500);
    expect(elapsed).toBe(361);
    expect(formatSectionTimer(elapsed, SCORECARD)).toEqual({ text: '+01:01', overTime: true });
  });
});
