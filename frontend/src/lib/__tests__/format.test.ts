/**
 * Unit tests for frontend/src/lib/format.ts (docs/contracts.md section 5, "Unit-tested helpers").
 *
 *   weekLabel(weekStart)          "2026-11-02" -> "Nov 2" (no time-zone shift)
 *   issueSourceLabel(source)      -> "New deals closed · week of Nov 2"
 *   formatPercent(rate)           90 -> "90%", null -> "No To-Dos due"
 *
 * `weekStart` is a plain company-time date (YYYY-MM-DD). Parsing it with `new Date(s)` reads it
 * as UTC midnight, which is the previous day in every time zone west of UTC (e.g. Chicago).
 * FE-27 re-runs the labels under several process time zones; also run this file with
 * TZ=America/Los_Angeles and TZ=Asia/Tokyo.
 */
import { afterEach, describe, expect, it } from 'vitest';
import { formatPercent, issueSourceLabel, weekLabel } from '../format';

const ORIGINAL_TZ = process.env.TZ;

afterEach(() => {
  if (ORIGINAL_TZ === undefined) delete process.env.TZ;
  else process.env.TZ = ORIGINAL_TZ;
});

/** UTC offset (minutes, as getTimezoneOffset reports it) on 2027-01-15 local noon, per zone. */
const JANUARY_OFFSET: Record<string, number> = {
  UTC: 0,
  'America/Chicago': 360,
  'America/Los_Angeles': 480,
  'Pacific/Pago_Pago': 660,
  'Asia/Tokyo': -540,
  'Pacific/Kiritimati': -840,
};

/**
 * Switch the process time zone and prove the switch took effect. Node applies a runtime
 * change of process.env.TZ in Vitest's default `forks` pool but not in `threads`/`vmThreads`;
 * without this guard FE-27 and FE-30 would pass there without testing anything.
 */
function setProcessTimeZone(zone: keyof typeof JANUARY_OFFSET): void {
  process.env.TZ = zone;
  expect(
    new Date(2027, 0, 15, 12).getTimezoneOffset(),
    `process.env.TZ=${zone} did not take effect; run Vitest with pool "forks" (the default)`,
  ).toBe(JANUARY_OFFSET[zone]);
}

/** Weeks the app shows at the seed's now (Aug 17 .. Nov 9) plus year, month and DST edges. */
const WEEK_LABELS: Array<[string, string]> = [
  ['2026-11-02', 'Nov 2'],
  ['2026-11-09', 'Nov 9'],
  ['2026-08-17', 'Aug 17'],
  ['2026-10-26', 'Oct 26'], // week containing the DST change (Sun Nov 1)
  ['2026-03-09', 'Mar 9'], // week after spring-forward (Sun Mar 8)
  ['2026-06-01', 'Jun 1'], // first day of a month
  ['2026-08-31', 'Aug 31'], // last day of a month
  ['2026-12-28', 'Dec 28'], // week that runs into the next year
  ['2027-01-04', 'Jan 4'], // first Monday of a year
  ['2026-01-05', 'Jan 5'],
];

describe('weekLabel', () => {
  it('FE-23 formats the contract example "2026-11-02" as "Nov 2"', () => {
    expect(weekLabel('2026-11-02')).toBe('Nov 2');
  });

  it('FE-24 uses a short month and an unpadded day ("Nov 2", not "Nov 02" or "11/2")', () => {
    for (const [input, label] of WEEK_LABELS) {
      expect(weekLabel(input), input).toBe(label);
    }
  });

  it('FE-25 does not include the year or a weekday', () => {
    expect(weekLabel('2026-12-28')).toBe('Dec 28');
    expect(weekLabel('2026-12-28')).not.toMatch(/2026|Mon/);
  });

  it('FE-26 is stable for the first and last day of the year', () => {
    expect(weekLabel('2027-01-01')).toBe('Jan 1');
    expect(weekLabel('2026-12-31')).toBe('Dec 31');
  });

  it('FE-27 never shifts the date, whatever the process time zone', () => {
    for (const zone of Object.keys(JANUARY_OFFSET)) {
      // Pacific/Pago_Pago is UTC-11 and Pacific/Kiritimati is UTC+14: the extremes.
      setProcessTimeZone(zone);
      for (const [input, label] of WEEK_LABELS) {
        expect(weekLabel(input), `${input} in ${zone}`).toBe(label);
      }
      expect(weekLabel('2027-01-01'), `2027-01-01 in ${zone}`).toBe('Jan 1');
      expect(weekLabel('2026-12-31'), `2026-12-31 in ${zone}`).toBe('Dec 31');
    }
  });
});

describe('issueSourceLabel', () => {
  it('FE-28 formats "<measurable> · week of <Mon D>" (contract example)', () => {
    expect(issueSourceLabel({ measurable_name: 'New deals closed', week_start: '2026-11-02' })).toBe(
      'New deals closed · week of Nov 2',
    );
  });

  it('FE-29 uses a middle dot with single spaces and the same week label as weekLabel', () => {
    expect(issueSourceLabel({ measurable_name: 'Payroll runs', week_start: '2026-10-26' })).toBe(
      'Payroll runs · week of Oct 26',
    );
    expect(issueSourceLabel({ measurable_name: 'Qualified leads', week_start: '2026-11-02' })).toBe(
      'Qualified leads · week of Nov 2',
    );
  });

  it('FE-30 does not shift the week in a time zone west of UTC', () => {
    setProcessTimeZone('America/Los_Angeles');
    expect(issueSourceLabel({ measurable_name: 'Avg first response', week_start: '2026-11-02' })).toBe(
      'Avg first response · week of Nov 2',
    );
  });

  it('FE-31 keeps the measurable name verbatim', () => {
    expect(issueSourceLabel({ measurable_name: 'Cash on hand ($k)', week_start: '2026-08-17' })).toBe(
      'Cash on hand ($k) · week of Aug 17',
    );
  });
});

describe('formatPercent', () => {
  it('FE-32 formats a whole percent with a % sign (90 -> "90%")', () => {
    expect(formatPercent(90)).toBe('90%');
    expect(formatPercent(13)).toBe('13%');
    expect(formatPercent(100)).toBe('100%');
  });

  it('FE-33 formats 0 as "0%", not as the null message', () => {
    expect(formatPercent(0)).toBe('0%');
  });

  it('FE-34 formats null (nothing due) as "No To-Dos due"', () => {
    expect(formatPercent(null)).toBe('No To-Dos due');
  });

  it('FE-35 shows the server value as-is: it does not recompute or re-round it', () => {
    // The server already rounds half up (RULE-2/RULE-5). The client must not, e.g., divide by 100.
    expect(formatPercent(33)).toBe('33%');
    expect(formatPercent(1)).toBe('1%');
  });
});
