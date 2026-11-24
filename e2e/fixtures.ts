/**
 * Shared harness for the E2E-* specs (docs/verification/e2e-spec-list.md, "Harness rules").
 *
 * - Every test starts from a fresh seed with the clock pinned to 2026-11-11T15:00:00Z
 *   (an auto fixture calls POST /api/__test__/reset before each test).
 * - Each simulated person gets their own BrowserContext (separate cookies and storage).
 * - Sign-in always goes through the seeded user switcher UI.
 * - Cross-browser assertions use SYNC (1.5 s). Do not raise it to make a spec pass.
 */
import {
  test as base,
  expect,
  request,
  type Browser,
  type BrowserContext,
  type Locator,
  type Page,
} from '@playwright/test';

// ------------------------------------------------------------------ constants

/** Test-stack API, called directly for the test-only endpoints (contracts.md section 4). */
export const API_URL = process.env.API_URL ?? 'http://localhost:8001';

/** The seed's "now" (Wednesday Nov 11 2026, 09:00 in Chicago). */
export const DEFAULT_NOW = '2026-11-11T15:00:00Z';

/** Cross-browser sync budget: "about a second" (MT-6) plus render slack. Never raise it. */
export const SYNC = 1_500;

/** Seeded users (seed.json). */
export const USERS = {
  u1: 'Avery Admin',
  u2: 'Blake Brooks',
  u3: 'Casey Cho',
  u4: 'Dana Diaz',
  u5: 'Ellis Evans',
  u6: 'Finley Ford',
  u7: 'Gray Green',
  u8: 'Harper Hill',
  u9: 'Indy Ito',
} as const;
export type UserId = keyof typeof USERS;
export type UserName = (typeof USERS)[UserId];
/** A seeded user, by id (`'u2'`) or by display name (`'Blake Brooks'`). */
export type UserRef = UserId | UserName;

export const TEAMS = {
  team_lead: 'Leadership',
  team_sales: 'Sales',
  team_ops: 'Operations',
} as const;
export type TeamId = keyof typeof TEAMS;

export type Section = 'scorecard' | 'ids' | 'conclude';
export const SECTIONS: readonly Section[] = ['scorecard', 'ids', 'conclude'];

/** The frontend test hook, present only when built with NEXT_PUBLIC_APP_ENV=test (contracts.md section 5). */
declare global {
  interface Window {
    __l10Test?: { dropRealtime(): void };
    __l10ConnStates?: string[];
  }
}

export function userId(ref: UserRef): UserId {
  if (ref in USERS) return ref as UserId;
  const hit = (Object.keys(USERS) as UserId[]).find((id) => USERS[id] === ref);
  if (!hit) throw new Error(`Unknown seeded user: ${ref}`);
  return hit;
}

export function userName(ref: UserRef): UserName {
  return USERS[userId(ref)];
}

// ------------------------------------------------------- test-only API (stack)

async function postTestApi(path: string, data: unknown, expectedStatus: number): Promise<unknown> {
  const api = await request.newContext({ baseURL: API_URL });
  try {
    const res = await api.post(path, { data });
    if (res.status() !== expectedStatus) {
      throw new Error(
        `POST ${API_URL}${path} returned HTTP ${res.status()} (expected ${expectedStatus}): ${await res.text()}`,
      );
    }
    return expectedStatus === 204 ? null : await res.json();
  } finally {
    await api.dispose();
  }
}

async function serverNow(): Promise<number> {
  const api = await request.newContext({ baseURL: API_URL });
  try {
    const res = await api.get('/api/clock');
    expect(res.status(), 'GET /api/clock').toBe(200);
    const body = (await res.json()) as { now: string };
    return Date.parse(body.now);
  } finally {
    await api.dispose();
  }
}

/**
 * Restore the seed and pin the server clock (POST /api/__test__/reset).
 * Also checks that the server clock really reads the pinned instant afterwards.
 */
export async function resetStack(now: string = DEFAULT_NOW): Promise<void> {
  await postTestApi('/api/__test__/reset', { now }, 204);
  const pinned = Date.parse(now);
  const actual = await serverNow();
  expect(actual, `server clock after reset to ${now}`).toBeGreaterThanOrEqual(pinned);
  expect(actual, `server clock after reset to ${now}`).toBeLessThan(pinned + 30_000);
}

/** Set the server clock (POST /api/__test__/clock). Broadcasts a time-sync to open clients. */
export async function setClock(now: string): Promise<string> {
  const body = (await postTestApi('/api/__test__/clock', { now }, 200)) as { now: string };
  return body.now;
}

/** Move the server clock forward (POST /api/__test__/clock/advance). Broadcasts a time-sync. */
export async function advanceClock(seconds: number): Promise<string> {
  if (!Number.isInteger(seconds) || seconds < 0) throw new Error(`advanceClock: bad seconds ${seconds}`);
  const body = (await postTestApi('/api/__test__/clock/advance', { seconds }, 200)) as { now: string };
  return body.now;
}

// ------------------------------------------------------------------ sign-in

/**
 * Sign in through the seeded user switcher on `/` (AUTH-1). The app then redirects to
 * the user's first team page.
 */
export async function loginAs(page: Page, user: UserRef): Promise<void> {
  const name = userName(user);
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
  await page.getByRole('button', { name, exact: true }).click();
  await expect(page).toHaveURL(/\/teams\/[^/?#]+$/);
  await expect(page.getByRole('button', { name: 'Sign out' })).toBeVisible();
}

/** A new, isolated BrowserContext signed in as `user`. The caller owns closing it. */
export async function newUserContext(
  browser: Browser,
  user: UserRef,
): Promise<{ context: BrowserContext; page: Page }> {
  const context = await browser.newContext();
  const page = await context.newPage();
  await loginAs(page, user);
  return { context, page };
}

// --------------------------------------------------------------- navigation

/** Open a team page and wait until its sections have rendered. */
export async function gotoTeam(page: Page, team: TeamId = 'team_lead'): Promise<void> {
  await page.goto(`/teams/${team}`);
  await expect(page.getByRole('heading', { name: 'Scorecard', exact: true })).toBeVisible();
}

/** Wait until the page's real-time channel reports `connected`. */
export async function expectLive(page: Page): Promise<void> {
  await expect(page.getByTestId('connection-status')).toHaveAttribute('data-state', 'connected', {
    timeout: 10_000,
  });
}

/** Open the meeting page and wait for the live channel. */
export async function openMeeting(page: Page, team: TeamId = 'team_lead'): Promise<void> {
  await page.goto(`/teams/${team}/meeting`);
  await expectLive(page);
}

// ------------------------------------------------------------ team-page bits

export const scoreCell = (page: Page | Locator, measurableId: string, week: string): Locator =>
  page.getByTestId(`score-cell-${measurableId}-${week}`);

export const makeIssueButton = (page: Page | Locator, measurableId: string, week: string): Locator =>
  page.getByTestId(`make-issue-${measurableId}-${week}`);

/**
 * Matches a cell whose text contains `value` as a whole number token, e.g. "8" matches
 * "8" or "8 Make it an Issue" but not "48" or "8.5". A ".0" decimal (e.g. "3.0") also
 * accepts the integer form "3", because JSON numbers do not keep trailing zeros and the
 * display precision is not pinned by the contract.
 */
export function scoreText(value: string): RegExp {
  const m = /^(-?\d+)\.0+$/.exec(value);
  const body = m ? `${m[1]}(?:\\.0+)?` : value.replace('.', '\\.');
  return new RegExp(`(^|[^\\d.])${body}([^\\d.]|$)`);
}

/**
 * Click a score cell, type a value into its editor and press Enter (SC-2).
 * `position` clicks a point inside the cell instead of its centre: an off-track cell may
 * hold its Make it an Issue button ("in or next to" the cell, contracts.md section 5), so
 * specs that edit an off-track cell click its top-left corner.
 */
export async function editScore(
  page: Page,
  measurableId: string,
  week: string,
  editorLabel: string,
  value: string,
  options: { position?: { x: number; y: number } } = {},
): Promise<void> {
  await scoreCell(page, measurableId, week).click(options.position ? { position: options.position } : undefined);
  const editor = page.getByRole('textbox', { name: editorLabel, exact: true });
  await expect(editor).toBeVisible();
  await editor.fill(value);
  await editor.press('Enter');
  await expect(editor).toBeHidden();
}

/** The facilitator ends the meeting: End meeting, then confirm in the dialog (MT-4). */
export async function endMeeting(page: Page): Promise<void> {
  await page.getByTestId('end-meeting').click();
  await page.getByRole('dialog').getByTestId('confirm-end-meeting').click();
}

export const issuesList = (page: Page): Locator => page.getByTestId('issues-list');
export const issueRows = (page: Page): Locator => issuesList(page).getByTestId(/^issue-row-/);
export const todosList = (page: Page): Locator => page.getByTestId('todos-list');

/**
 * Assert the exact row order of a list by the rows' `{prefix}{id}` test ids. The whole
 * order is read in one snapshot and retried as a unit, so `timeout` (e.g. SYNC for a change
 * made in another browser) bounds the complete order, not each row separately.
 */
export async function expectRowOrder(list: Locator, prefix: string, ids: string[], timeout?: number): Promise<void> {
  const rows = list.getByTestId(new RegExp(`^${prefix}`));
  await expect
    .poll(() => rows.evaluateAll((els) => els.map((el) => el.getAttribute('data-testid'))), {
      timeout,
      message: `order of ${prefix}* rows`,
    })
    .toEqual(ids.map((id) => `${prefix}${id}`));
}

/**
 * The `role="status"` message that reports a result, e.g. "Issue created: {title}" or
 * "Existing Issue: {title}" after Make it an Issue (contracts.md section 5).
 */
export const statusMessage = (page: Page, text: string): Locator => page.getByRole('status').filter({ hasText: text });

/**
 * A `role="alert"` element containing `text`. Always filter by text: Next.js renders an
 * off-screen route announcer with role="alert", so an unfiltered alert locator can match it.
 */
export const alertMessage = (page: Page, text: string | RegExp): Locator =>
  page.getByRole('alert').filter({ hasText: text });

/** How many visible elements show exactly `text` on the page outside `container`. */
export async function visibleTextOutside(page: Page, text: string, container: Locator): Promise<number> {
  const all = await page.getByText(text, { exact: true }).filter({ visible: true }).count();
  const inside = await container.getByText(text, { exact: true }).filter({ visible: true }).count();
  return all - inside;
}

/** The visible label of the selected option of a native <select>. */
export const selectedOption = (select: Locator): Locator => select.getByRole('option', { selected: true });

// --------------------------------------------------------------- meeting bits

export const agendaItem = (page: Page, section: Section): Locator => page.getByTestId(`agenda-item-${section}`);
export const sectionTimer = (page: Page): Locator => page.getByTestId('section-timer');

/** Assert that `section` is the current agenda item, and no other item is. */
export async function expectSection(page: Page, section: Section, timeout?: number): Promise<void> {
  await expect(agendaItem(page, section)).toHaveAttribute('aria-current', 'step', { timeout });
  for (const other of SECTIONS.filter((s) => s !== section)) {
    await expect(agendaItem(page, other)).not.toHaveAttribute('aria-current', 'step', { timeout });
  }
}

/** Server-derived elapsed milliseconds of the current section at the last render. */
export async function elapsedMs(page: Page): Promise<number> {
  const raw = await sectionTimer(page).getAttribute('data-elapsed-ms');
  if (raw === null || raw.trim() === '' || Number.isNaN(Number(raw))) {
    throw new Error(`section-timer has no numeric data-elapsed-ms (got ${JSON.stringify(raw)})`);
  }
  return Number(raw);
}

/** Facilitator: open the meeting page, click Start meeting, land in Scorecard (MT-2). */
export async function startMeeting(page: Page, team: TeamId = 'team_lead'): Promise<void> {
  await openMeeting(page, team);
  await page.getByTestId('start-meeting').click();
  await expectSection(page, 'scorecard');
}

/**
 * Open the meeting page and join the active meeting (MT-3). The spec allows either an
 * explicit "Join meeting" button or auto-join on open; both end with the user's chip.
 */
export async function joinMeeting(page: Page, user: UserRef, team: TeamId = 'team_lead'): Promise<void> {
  await openMeeting(page, team);
  const join = page.getByTestId('join-meeting');
  const chip = page.getByTestId(`attendee-${userId(user)}`);
  await expect(join.or(chip).first()).toBeVisible();
  if (await join.isVisible()) await join.click();
  await expect(chip).toBeVisible();
  await expect(join).toHaveCount(0);
}

/** Facilitator: click Next section and wait until the own view shows `to`. */
export async function advanceTo(page: Page, to: Section): Promise<void> {
  await page.getByTestId('advance-section').click();
  await expectSection(page, to);
}

/** Choose a 1–10 rating in "Your rating" (MT-8). */
export async function rate(page: Page, rating: number): Promise<void> {
  await page.getByTestId('rating-input').selectOption(String(rating));
}

/** Matches an average rating shown with one decimal, e.g. averageText('8.5'). */
export function averageText(avg: string): RegExp {
  return new RegExp(`(^|[^\\d.])${avg.replace('.', '\\.')}([^\\d]|$)`);
}

/**
 * Start recording every value `connection-status[data-state]` takes, so a short
 * disconnected/reconnecting phase cannot be missed between two polls (E2E-30).
 */
export async function recordConnectionStates(page: Page): Promise<void> {
  await page.evaluate(() => {
    const states: string[] = [];
    window.__l10ConnStates = states;
    const push = () => {
      const s = document.querySelector('[data-testid="connection-status"]')?.getAttribute('data-state');
      if (s && states[states.length - 1] !== s) states.push(s);
    };
    push();
    new MutationObserver(push).observe(document.body, {
      subtree: true,
      childList: true,
      attributes: true,
      attributeFilter: ['data-state'],
    });
  });
}

export async function connectionStates(page: Page): Promise<string[]> {
  return page.evaluate(() => window.__l10ConnStates ?? []);
}

// ------------------------------------------------------------------ fixtures

export type MeetingPair = {
  /** Context A: the facilitator, u3 Casey Cho. */
  facilitator: Page;
  facilitatorContext: BrowserContext;
  /** Context B: the follower, u2 Blake Brooks. */
  follower: Page;
  followerContext: BrowserContext;
};

type Fixtures = {
  /** Auto: reset the seed and pin the clock before every test (the harness's beforeEach). */
  freshStack: void;
  /** Open another signed-in user in their own BrowserContext; closed after the test. */
  openUser: (user: UserRef) => Promise<Page>;
  /** Two separate BrowserContexts: facilitator u3 (A) and follower u2 (B), both signed in. */
  meetingPair: MeetingPair;
};

export const test = base.extend<Fixtures>({
  freshStack: [
    async ({}, use) => {
      await resetStack();
      await use();
    },
    { auto: true },
  ],

  openUser: async ({ browser, freshStack }, use) => {
    void freshStack;
    const contexts: BrowserContext[] = [];
    await use(async (user) => {
      const { context, page } = await newUserContext(browser, user);
      contexts.push(context);
      return page;
    });
    for (const c of contexts) await c.close();
  },

  meetingPair: async ({ browser, freshStack }, use) => {
    void freshStack;
    const a = await newUserContext(browser, 'u3');
    const b = await newUserContext(browser, 'u2');
    await use({
      facilitator: a.page,
      facilitatorContext: a.context,
      follower: b.page,
      followerContext: b.context,
    });
    await a.context.close();
    await b.context.close();
  },
});

export { expect };
