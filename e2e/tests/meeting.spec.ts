/**
 * D. Level 10 Meeting. E2E-20..33 (docs/verification/e2e-spec-list.md).
 *
 * Unless stated otherwise: facilitator F = u3 Casey Cho (context A), follower B = u2
 * Blake Brooks (context B), team Leadership. Every person has their own BrowserContext.
 * Cross-browser expectations use SYNC (1.5 s), the brief's "about a second" plus slack.
 */
import {
  SYNC,
  advanceClock,
  advanceTo,
  agendaItem,
  averageText,
  connectionStates,
  editScore,
  elapsedMs,
  endMeeting,
  expect,
  expectLive,
  expectRowOrder,
  expectSection,
  gotoTeam,
  issuesList,
  joinMeeting,
  loginAs,
  makeIssueButton,
  openMeeting,
  rate,
  recordConnectionStates,
  scoreCell,
  scoreText,
  sectionTimer,
  startMeeting,
  statusMessage,
  test,
  todosList,
  visibleTextOutside,
} from '../fixtures';
import type { Page } from '@playwright/test';

/** Assert that a control is absent, or present but disabled. */
async function expectNoEnabled(page: Page, testId: string): Promise<void> {
  const el = page.getByTestId(testId);
  const n = await el.count();
  for (let i = 0; i < n; i++) await expect(el.nth(i)).toBeDisabled();
}

/** Observer / follower must have no write controls for Scorecard or Issues on screen. */
async function expectNoEditControls(page: Page): Promise<void> {
  await expect(page.getByRole('textbox', { name: /^Score for / })).toHaveCount(0);
  await expect(page.getByRole('textbox', { name: 'Issue title' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Add issue' })).toHaveCount(0);
  await expect(page.getByLabel('Priority')).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Solve', exact: true })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Add To-Do' })).toHaveCount(0);
  await expect(page.getByRole('checkbox', { name: /^Done: / })).toHaveCount(0);
  const makeIssue = page.getByRole('button', { name: 'Make it an Issue' });
  for (let i = 0; i < (await makeIssue.count()); i++) await expect(makeIssue.nth(i)).toBeDisabled();
}

test('E2E-20 starting a meeting shows the agenda, a timer from 00:00 and facilitator controls', async ({ page }) => {
  await loginAs(page, 'u3');
  await openMeeting(page);
  await expect(page.getByTestId('advance-section')).toHaveCount(0);

  await page.getByRole('button', { name: 'Start meeting' }).click();

  // Agenda: Scorecard 5 min, IDS 60 min, Conclude 10 min, in that order.
  const items = page.getByTestId(/^agenda-item-/);
  await expect(items).toHaveCount(3);
  const agenda = [
    { section: 'scorecard', title: 'Scorecard', minutes: '5 min' },
    { section: 'ids', title: 'IDS', minutes: '60 min' },
    { section: 'conclude', title: 'Conclude', minutes: '10 min' },
  ] as const;
  for (const [i, a] of agenda.entries()) {
    await expect(items.nth(i)).toHaveAttribute('data-testid', `agenda-item-${a.section}`);
    await expect(agendaItem(page, a.section)).toContainText(a.title);
    await expect(agendaItem(page, a.section)).toContainText(new RegExp(`(^|\\D)${a.minutes}`));
  }
  await expectSection(page, 'scorecard');

  // Timer counts up from 00:00.
  const timer = sectionTimer(page);
  await expect(timer).toHaveText(/^00:0[0-3]$/);
  await expect(timer).not.toHaveAttribute('data-over-time', 'true');
  const first = await elapsedMs(page);
  expect(first).toBeGreaterThanOrEqual(0);
  expect(first).toBeLessThan(4_000);
  await expect.poll(() => elapsedMs(page), { timeout: 4_000 }).toBeGreaterThanOrEqual(first + 1_000);
  await expect(timer).toHaveText(/^00:(0[1-9]|1\d)$/);

  // Facilitator controls.
  await expect(page.getByRole('button', { name: 'Next section' })).toHaveAttribute('data-testid', 'advance-section');
  await expect(page.getByRole('button', { name: 'End meeting' })).toHaveAttribute('data-testid', 'end-meeting');
  await expect(page.getByTestId('start-meeting')).toHaveCount(0);

  // Casey is an attendee, marked as facilitator.
  const chip = page.getByTestId('attendee-u3');
  await expect(chip).toContainText('Casey Cho');
  await expect(chip).toContainText(/facilitator/i);
  await expect(page.getByTestId(/^attendee-u\d+$/)).toHaveCount(1);
});

test('E2E-21 a second browser joins and sees the same section, timer and attendees', async ({ meetingPair }) => {
  const { facilitator: f, follower: b } = meetingPair;
  await startMeeting(f);

  await joinMeeting(b, 'u2');

  await expectSection(b, 'scorecard');
  // Read both timers at the same moment, then compare (text reads can straddle a tick).
  // server_now has millisecond precision (contracts.md section 1), so the browsers agree to
  // well under a second.
  const [ea, eb] = await Promise.all([elapsedMs(f), elapsedMs(b)]);
  expect(Math.abs(ea - eb), `elapsed A=${ea}ms B=${eb}ms`).toBeLessThanOrEqual(1_000);

  for (const p of [f, b]) {
    await expect(p.getByTestId('attendee-u3')).toBeVisible({ timeout: SYNC });
    await expect(p.getByTestId('attendee-u2')).toBeVisible({ timeout: SYNC });
    await expect(p.getByTestId(/^attendee-u\d+$/)).toHaveCount(2, { timeout: SYNC });
  }
});

test('E2E-22 facilitator advances the agenda; second browser follows', async ({ meetingPair }) => {
  // Two separate BrowserContexts (separate cookies): Casey (u3) facilitates, Blake (u2) follows.
  const { facilitator, follower } = meetingPair;

  await test.step('facilitator starts the meeting', async () => {
    await facilitator.goto('/teams/team_lead/meeting');
    await expect(facilitator.getByTestId('connection-status')).toHaveAttribute('data-state', 'connected');
    await facilitator.getByTestId('start-meeting').click();
    await expect(facilitator.getByTestId('agenda-item-scorecard')).toHaveAttribute('aria-current', 'step');
  });

  await test.step('follower joins and sees Scorecard', async () => {
    await follower.goto('/teams/team_lead/meeting');
    await expect(follower.getByTestId('connection-status')).toHaveAttribute('data-state', 'connected');
    const join = follower.getByTestId('join-meeting');
    const ownChip = follower.getByTestId('attendee-u2');
    await expect(join.or(ownChip).first()).toBeVisible(); // explicit Join, or auto-join
    if (await join.isVisible()) await join.click();
    await expect(ownChip).toBeVisible();
    await expect(follower.getByTestId('agenda-item-scorecard')).toHaveAttribute('aria-current', 'step');
    await expect(follower.getByTestId('agenda-item-ids')).not.toHaveAttribute('aria-current', 'step');
  });

  await test.step('follower has no facilitator controls', async () => {
    await expect(facilitator.getByTestId('advance-section')).toBeVisible();
    await expect(follower.getByTestId('advance-section')).toHaveCount(0);
    await expect(follower.getByTestId('end-meeting')).toHaveCount(0);
  });

  await test.step('time passes in Scorecard (server clock +90 s)', async () => {
    // Makes the restart on advance observable: the follower's timer must drop from 01:xx to 00:0x.
    await advanceClock(90);
    // 90 s plus the few real seconds since Start: 01:30..01:49.
    await expect(follower.getByTestId('section-timer')).toHaveText(/^01:[34]\d$/, { timeout: SYNC });
  });

  await test.step('facilitator advances to IDS; follower follows within 1.5 s', async () => {
    await facilitator.getByTestId('advance-section').click();
    await expect(follower.getByTestId('agenda-item-ids')).toHaveAttribute('aria-current', 'step', { timeout: SYNC });
    await expect(follower.getByTestId('agenda-item-scorecard')).not.toHaveAttribute('aria-current', 'step');
    // The section timer restarts near 00:00.
    await expect(follower.getByTestId('section-timer')).toHaveText(/^00:0[0-2]$/, { timeout: SYNC });
    const elapsed = Number(await follower.getByTestId('section-timer').getAttribute('data-elapsed-ms'));
    expect(elapsed).toBeGreaterThanOrEqual(0);
    expect(elapsed).toBeLessThan(3_000);
    await expect(follower.getByTestId('section-timer')).not.toHaveAttribute('data-over-time', 'true');
  });

  await test.step('facilitator advances to Conclude; follower follows within 1.5 s', async () => {
    await facilitator.getByTestId('advance-section').click();
    await expect(follower.getByTestId('agenda-item-conclude')).toHaveAttribute('aria-current', 'step', {
      timeout: SYNC,
    });
    await expect(follower.getByTestId('agenda-item-ids')).not.toHaveAttribute('aria-current', 'step');
  });

  await test.step('facilitator ends; both browsers show the summary within 1.5 s', async () => {
    await endMeeting(facilitator);
    await expect(facilitator.getByTestId('meeting-summary')).toBeVisible({ timeout: SYNC });
    await expect(follower.getByTestId('meeting-summary')).toBeVisible({ timeout: SYNC });
  });
});

test('E2E-23 only one active meeting per team: a member joins instead of starting another', async ({
  meetingPair,
}) => {
  const { facilitator: f, follower: b } = meetingPair;
  await startMeeting(f);

  await openMeeting(b);
  // Offered Join (or auto-joined), never a second Start.
  await expect(b.getByTestId('join-meeting').or(b.getByTestId('attendee-u2')).first()).toBeVisible();
  await expect(b.getByTestId('start-meeting')).toHaveCount(0);
  await joinMeeting(b, 'u2');

  // B is in F's meeting: Casey facilitates, and each browser sees the other.
  await expect(b.getByTestId('attendee-u3')).toContainText(/facilitator/i);
  await expect(f.getByTestId('attendee-u2')).toBeVisible({ timeout: SYNC });
  await expect(b.getByTestId('advance-section')).toHaveCount(0);

  // Same meeting id from both sessions, and exactly one active meeting.
  const fromF = await (await f.request.get('/api/teams/team_lead/meetings/active')).json();
  const fromB = await (await b.request.get('/api/teams/team_lead/meetings/active')).json();
  expect(fromF.meeting?.id).toBeTruthy();
  expect(fromB.meeting?.id).toBe(fromF.meeting.id);
  expect(fromB.meeting.facilitator.id).toBe('u3');
  expect(fromB.meeting.attendees.map((a: { id: string }) => a.id)).toEqual(['u2', 'u3']);
});

test('E2E-24 an Observer joins, follows the meeting and has no controls or rating', async ({ openUser }) => {
  const f = await openUser('u3');
  const observer = await openUser('u5'); // Ellis Evans
  await startMeeting(f);

  await joinMeeting(observer, 'u5');
  await expectSection(observer, 'scorecard');
  await expect(sectionTimer(observer)).toHaveText(/^\d{2,}:\d{2}$/);
  await expect(observer.getByTestId('attendee-u5')).toContainText('Ellis Evans');
  await expect(f.getByTestId('attendee-u5')).toBeVisible({ timeout: SYNC });

  // No meeting controls.
  for (const id of ['advance-section', 'end-meeting', 'start-meeting', 'rating-input']) {
    await expect(observer.getByTestId(id)).toHaveCount(0);
  }
  // Scorecard section is shown, read-only.
  await expect(scoreCell(observer, 'm3', '2026-11-02')).toBeVisible();
  await scoreCell(observer, 'm1', '2026-11-02').click();
  await expectNoEditControls(observer);
  await expectNoEnabled(observer, 'make-issue-m1-2026-11-02');

  // IDS: Issues are shown, read-only.
  await advanceTo(f, 'ids');
  await expectSection(observer, 'ids', SYNC);
  await expect(issuesList(observer).getByTestId('issue-row-i2')).toBeVisible();
  await expectNoEditControls(observer);
  await expect(observer.getByTestId('rating-input')).toHaveCount(0);

  // Conclude: the facilitator can rate, the Observer cannot.
  await advanceTo(f, 'conclude');
  await expectSection(observer, 'conclude', SYNC);
  await expect(f.getByTestId('rating-input')).toBeVisible();
  await expect(observer.getByTestId('rating-input')).toHaveCount(0);
  await expect(observer.getByLabel('Your rating')).toHaveCount(0);
  await expect(observer.getByTestId('advance-section')).toHaveCount(0);
  await expect(observer.getByTestId('end-meeting')).toHaveCount(0);
});

test('E2E-25 Scorecard section highlights the last closed week; Make it an Issue reaches IDS', async ({
  meetingPair,
}) => {
  const { facilitator: f, follower: b } = meetingPair;
  await startMeeting(f);
  await joinMeeting(b, 'u2');

  // Both browsers highlight the last closed week, Nov 2 (not the current week Nov 9).
  for (const p of [f, b]) {
    await expect(p.getByRole('columnheader', { name: 'Nov 2', exact: true })).toHaveAttribute('aria-current', 'date');
    await expect(p.getByRole('columnheader', { name: 'Nov 9', exact: true })).not.toHaveAttribute(
      'aria-current',
      'date',
    );
  }

  const title = 'Avg first response, week of Nov 2';
  await makeIssueButton(b, 'm3', '2026-11-02').click();
  // MT-10: the Scorecard section reuses the team page's Scorecard section only; the Issues
  // list belongs to IDS. So before the advance B gets the result message, and the Issue
  // itself is checked in IDS in both browsers.
  await expect(statusMessage(b, `Issue created: ${title}`)).toBeVisible();
  await expectSection(f, 'scorecard');

  await advanceTo(f, 'ids');
  await expectSection(b, 'ids', SYNC);
  await expect(issuesList(f).getByText(title, { exact: true })).toBeVisible({ timeout: SYNC });
  await expect(issuesList(b).getByText(title, { exact: true })).toBeVisible({ timeout: SYNC });
});

test('E2E-25b same-section sync: a score edit and a priority change reach the facilitator without advancing', async ({
  meetingPair,
}) => {
  const { facilitator: f, follower: b } = meetingPair;
  await startMeeting(f);
  await joinMeeting(b, 'u2');
  await expectSection(b, 'scorecard');

  // Before: m1 / Nov 2 is 8 (goal at least 10), off track, with Make it an Issue.
  const fCell = scoreCell(f, 'm1', '2026-11-02');
  await expect(fCell).toHaveAttribute('data-status', 'off_track');
  await expect(fCell).toHaveText(scoreText('8'));
  await expect(makeIssueButton(f, 'm1', '2026-11-02')).toBeVisible();

  // B edits it to 12 in the meeting's Scorecard section. The cell is off track, so click its
  // corner rather than its centre, where the Make it an Issue button may sit.
  await editScore(b, 'm1', '2026-11-02', 'Score for New deals closed, week of Nov 2', '12', {
    position: { x: 3, y: 3 },
  });
  await expect(scoreCell(b, 'm1', '2026-11-02')).toHaveAttribute('data-status', 'on_track');

  // F sees it within SYNC while both stay in Scorecard (nobody advances).
  await expect(fCell).toHaveAttribute('data-status', 'on_track', { timeout: SYNC });
  await expect(makeIssueButton(f, 'm1', '2026-11-02')).toHaveCount(0, { timeout: SYNC });
  await expect(fCell).toHaveText(scoreText('12'), { timeout: SYNC });
  await expectSection(f, 'scorecard');
  await expectSection(b, 'scorecard');

  // IDS: B sets i4 to priority 5; F's list reorders within SYNC (ties: oldest first, RULE-6).
  await advanceTo(f, 'ids');
  await expectSection(b, 'ids', SYNC);
  await expectRowOrder(issuesList(f), 'issue-row-', ['i2', 'i1', 'i5', 'i3', 'i4']);
  await issuesList(b).getByTestId('issue-row-i4').getByLabel('Priority').selectOption({ label: '5' });
  await expectRowOrder(issuesList(f), 'issue-row-', ['i4', 'i2', 'i1', 'i5', 'i3'], SYNC);
  await expectSection(f, 'ids');
});

test('E2E-26 IDS: add a To-Do and solve an Issue; everyone sees it', async ({ meetingPair }) => {
  const { facilitator: f, follower: b } = meetingPair;
  await startMeeting(f);
  await joinMeeting(b, 'u2');
  await advanceTo(f, 'ids');
  await expectSection(b, 'ids', SYNC);
  const i2 = issuesList(b).getByTestId('issue-row-i2');

  // Add the To-Do first, while i2 is still in the unsolved list.
  await i2.getByRole('button', { name: 'Add To-Do' }).click();
  const todoDialog = b.getByRole('dialog');
  await todoDialog.getByRole('textbox', { name: 'To-Do title' }).fill('Exec call with account');
  await todoDialog.getByLabel('Owner').selectOption({ label: 'Blake Brooks' });
  await todoDialog.getByRole('button', { name: 'Create To-Do' }).click();
  await expect(todoDialog).toBeHidden();

  // Then solve i2.
  await i2.getByRole('button', { name: 'Solve', exact: true }).click();
  const solveDialog = b.getByRole('dialog');
  await solveDialog.getByRole('textbox', { name: 'Resolution note' }).fill('Exec sponsor assigned to both accounts');
  await solveDialog.getByRole('button', { name: 'Solve issue' }).click();
  await expect(solveDialog).toBeHidden();

  // F sees both changes within the sync budget.
  await expect(issuesList(f).getByTestId('issue-row-i2')).toHaveCount(0, { timeout: SYNC });
  await expect(f.getByText('Exec call with account', { exact: true }).first()).toBeVisible({ timeout: SYNC });
  await expect(issuesList(b).getByTestId('issue-row-i2')).toHaveCount(0);

  // Conclude lists the new To-Do in both browsers.
  await advanceTo(f, 'conclude');
  await expectSection(b, 'conclude', SYNC);
  for (const p of [f, b]) {
    await expect(p.getByText('Exec call with account', { exact: true }).first()).toBeVisible({ timeout: SYNC });
  }
});

test('E2E-26b Conclude stays live: a To-Do added from the team page shows under new To-Dos', async ({
  meetingPair,
}) => {
  const { facilitator: f, follower: b, followerContext } = meetingPair;
  await startMeeting(f);
  await joinMeeting(b, 'u2');
  await advanceTo(f, 'ids');
  await advanceTo(f, 'conclude');
  await expectSection(b, 'conclude', SYNC);
  const title = 'Weekend on-call rota';
  await expect(f.getByText(title, { exact: true })).toHaveCount(0);

  // B adds a To-Do on i3 from the team page, in a second tab of B's own context.
  const bTeam = await followerContext.newPage();
  await gotoTeam(bTeam, 'team_lead');
  await bTeam.getByTestId('issue-row-i3').getByRole('button', { name: 'Add To-Do' }).click();
  const dialog = bTeam.getByRole('dialog');
  await dialog.getByRole('textbox', { name: 'To-Do title' }).fill(title);
  await dialog.getByLabel('Owner').selectOption({ label: 'Dana Diaz' });
  await dialog.getByRole('button', { name: 'Create To-Do' }).click();
  await expect(dialog).toBeHidden();
  await expect(todosList(bTeam).getByTestId(/^todo-row-/).filter({ hasText: title })).toHaveCount(1);

  // F's Conclude lists it under the meeting's new To-Dos within SYNC. The data change alters
  // the meeting's todos_created, so the server also sends a `meeting` message (contracts.md
  // section 4). Counted outside any team `todos-list`, so a refreshed To-Dos section alone
  // cannot satisfy it.
  await expect
    .poll(() => visibleTextOutside(f, title, todosList(f)), {
      timeout: SYNC,
      message: `F's Conclude new To-Dos show "${title}"`,
    })
    .toBeGreaterThan(0);
  await expect
    .poll(() => visibleTextOutside(b, title, todosList(b)), {
      timeout: SYNC,
      message: `B's meeting page shows "${title}" under new To-Dos`,
    })
    .toBeGreaterThan(0);
  await expectSection(f, 'conclude');
});

test('E2E-27 an overrun section shows over time and does not auto-advance', async ({ meetingPair }) => {
  const { facilitator: f, follower: b } = meetingPair;
  await startMeeting(f);
  await joinMeeting(b, 'u2');

  // Scorecard is 5 min; 360 s puts it about 1 minute over. The advance broadcasts a time-sync.
  await advanceClock(360);

  for (const p of [f, b]) {
    await expect(sectionTimer(p)).toHaveText(/^\+01:\d{2}$/, { timeout: SYNC });
    await expect(sectionTimer(p)).toHaveAttribute('data-over-time', 'true', { timeout: SYNC });
    await expectSection(p, 'scorecard');
    expect(await elapsedMs(p)).toBeGreaterThanOrEqual(360_000);
  }
  // Still Scorecard a moment later: no auto-advance.
  await expect.poll(() => elapsedMs(b), { timeout: 3_000 }).toBeGreaterThanOrEqual(361_000);
  await expectSection(f, 'scorecard');
  await expectSection(b, 'scorecard');

  // Only the facilitator moves it on.
  await advanceTo(f, 'ids');
  await expectSection(b, 'ids', SYNC);
  await expect(sectionTimer(b)).toHaveText(/^00:0\d$/, { timeout: SYNC });
  await expect(sectionTimer(b)).not.toHaveAttribute('data-over-time', 'true');
});

test('E2E-28 a follower refresh mid-meeting restores section, timer and attendees', async ({ meetingPair }) => {
  const { facilitator: f, follower: b } = meetingPair;
  await startMeeting(f);
  await joinMeeting(b, 'u2');
  await advanceTo(f, 'ids');
  await expectSection(b, 'ids', SYNC);

  await advanceClock(120);
  await b.reload();

  await expectSection(b, 'ids');
  // 120 s plus the real time spent reloading and hydrating.
  await expect(sectionTimer(b)).toHaveText(/^02:(0\d|1[0-5])$/);
  await expect(sectionTimer(b)).not.toHaveAttribute('data-over-time', 'true');
  await expect(b.getByTestId('attendee-u2')).toBeVisible();
  await expect(b.getByTestId('attendee-u3')).toBeVisible();
  await expect(b.getByTestId(/^attendee-u\d+$/)).toHaveCount(2);
  await expect(b.getByTestId('join-meeting')).toHaveCount(0);
  await expect(b.getByTestId('advance-section')).toHaveCount(0);
  await expect(f.getByTestId('attendee-u2')).toBeVisible();
});

test('E2E-29 a facilitator refresh keeps control and the section', async ({ meetingPair }) => {
  const { facilitator: f, follower: b } = meetingPair;
  await startMeeting(f);
  await joinMeeting(b, 'u2');
  await advanceTo(f, 'ids');
  await expectSection(b, 'ids', SYNC);

  await f.reload();
  await expectLive(f);

  await expectSection(f, 'ids');
  await expect(f.getByTestId('advance-section')).toBeVisible();
  await expect(f.getByTestId('end-meeting')).toBeVisible();
  await expect(f.getByTestId('start-meeting')).toHaveCount(0);
  await expect(f.getByTestId('join-meeting')).toHaveCount(0);

  await advanceTo(f, 'conclude');
  await expectSection(b, 'conclude', SYNC);
});

test('E2E-30 reconnect after going offline resnapshots; a late joiner lands in Conclude', async ({
  meetingPair,
  openUser,
}) => {
  const { facilitator: f, follower: b, followerContext } = meetingPair;
  await startMeeting(f);
  await joinMeeting(b, 'u2');
  await expect(b.getByTestId('connection-status')).toHaveAttribute('data-state', 'connected');

  // Drop B's network. Chromium may keep an open WebSocket alive through setOffline, so the
  // test hook also closes it: the spec cannot pass without a real reconnect.
  await recordConnectionStates(b);
  await followerContext.setOffline(true);
  await b.evaluate(() => {
    if (!window.__l10Test) throw new Error('window.__l10Test is missing: build the web app with NEXT_PUBLIC_APP_ENV=test');
    window.__l10Test.dropRealtime();
  });
  await expect
    .poll(async () => (await connectionStates(b)).some((s) => s === 'reconnecting' || s === 'disconnected'), {
      timeout: 5_000,
      message: 'connection-status leaves "connected" within 5 s',
    })
    .toBe(true);

  // While B is offline: F moves to Conclude and rates 8.
  await advanceTo(f, 'ids');
  await advanceTo(f, 'conclude');
  await rate(f, 8);
  await expect(f.getByTestId('meeting-rating')).toHaveText(averageText('8.0'), { timeout: SYNC });

  // B comes back: reconnects, then shows Conclude within 3 s of reconnecting.
  await followerContext.setOffline(false);
  await expect(b.getByTestId('connection-status')).toHaveAttribute('data-state', 'connected', { timeout: 10_000 });
  await expectSection(b, 'conclude', 3_000);
  await expect(b.getByTestId('meeting-rating')).toHaveText(averageText('8.0'), { timeout: 3_000 });

  // A late joiner (u4 Dana Diaz, context D) lands directly in Conclude with a correct timer.
  const d = await openUser('u4');
  await joinMeeting(d, 'u4');
  await expectSection(d, 'conclude');
  await expect(sectionTimer(d)).toHaveText(/^\d{2,}:\d{2}$/);
  await expect(sectionTimer(d)).not.toHaveAttribute('data-over-time', 'true');
  const [ef, ed] = await Promise.all([elapsedMs(f), elapsedMs(d)]);
  expect(Math.abs(ef - ed), `elapsed F=${ef}ms D=${ed}ms`).toBeLessThanOrEqual(1_000);
  await expect(d.getByTestId('meeting-rating')).toHaveText(averageText('8.0'));
});

test('E2E-31 ratings: Conclude only, average to one decimal, changeable', async ({ meetingPair }) => {
  const { facilitator: f, follower: b } = meetingPair;
  await startMeeting(f);
  await joinMeeting(b, 'u2');

  // No rating input before Conclude.
  for (const p of [f, b]) await expect(p.getByTestId('rating-input')).toHaveCount(0);
  await advanceTo(f, 'ids');
  await expectSection(b, 'ids', SYNC);
  for (const p of [f, b]) await expect(p.getByTestId('rating-input')).toHaveCount(0);

  await advanceTo(f, 'conclude');
  await expectSection(b, 'conclude', SYNC);
  for (const p of [f, b]) {
    const input = p.getByLabel('Your rating');
    await expect(input).toHaveAttribute('data-testid', 'rating-input');
    for (let n = 1; n <= 10; n++) {
      await expect(input.getByRole('option', { name: String(n), exact: true })).toHaveCount(1);
    }
  }

  await rate(f, 8);
  await rate(b, 9);
  for (const p of [f, b]) {
    await expect(p.getByTestId('meeting-rating')).toHaveText(averageText('8.5'), { timeout: SYNC });
  }

  // B changes the rating: (8 + 10) / 2 = 9.0, shown with one decimal.
  await rate(b, 10);
  for (const p of [f, b]) {
    await expect(p.getByTestId('meeting-rating')).toHaveText(averageText('9.0'), { timeout: SYNC });
  }
  await expect(b.getByTestId('rating-input').getByRole('option', { selected: true })).toHaveText('10');
});

test('E2E-32 the summary at the end shows statuses, solved Issues, new To-Dos, attendees and rating', async ({
  meetingPair,
}) => {
  const { facilitator: f, follower: b } = meetingPair;
  await startMeeting(f);
  await joinMeeting(b, 'u2');

  // Scorecard (E2E-25): B makes an Issue from m3 / Nov 2.
  await makeIssueButton(b, 'm3', '2026-11-02').click();
  await advanceTo(f, 'ids');
  await expectSection(b, 'ids', SYNC);
  await expect(issuesList(b).getByText('Avg first response, week of Nov 2', { exact: true })).toBeVisible({
    timeout: SYNC,
  });

  // IDS (E2E-26): B adds a To-Do on i2, then solves i2.
  const i2 = issuesList(b).getByTestId('issue-row-i2');
  await i2.getByRole('button', { name: 'Add To-Do' }).click();
  const todoDialog = b.getByRole('dialog');
  await todoDialog.getByRole('textbox', { name: 'To-Do title' }).fill('Exec call with account');
  await todoDialog.getByLabel('Owner').selectOption({ label: 'Blake Brooks' });
  await todoDialog.getByRole('button', { name: 'Create To-Do' }).click();
  await expect(todoDialog).toBeHidden();
  await i2.getByRole('button', { name: 'Solve', exact: true }).click();
  const solveDialog = b.getByRole('dialog');
  await solveDialog.getByRole('textbox', { name: 'Resolution note' }).fill('Exec sponsor assigned to both accounts');
  await solveDialog.getByRole('button', { name: 'Solve issue' }).click();
  await expect(solveDialog).toBeHidden();
  await expect(issuesList(f).getByTestId('issue-row-i2')).toHaveCount(0, { timeout: SYNC });

  // Conclude (E2E-31): 8 and 9, then B changes to 10.
  await advanceTo(f, 'conclude');
  await expectSection(b, 'conclude', SYNC);
  await rate(f, 8);
  await rate(b, 9);
  await expect(f.getByTestId('meeting-rating')).toHaveText(averageText('8.5'), { timeout: SYNC });
  await rate(b, 10);
  await expect(f.getByTestId('meeting-rating')).toHaveText(averageText('9.0'), { timeout: SYNC });

  await endMeeting(f);

  for (const p of [f, b]) {
    const summary = p.getByTestId('meeting-summary');
    await expect(summary).toBeVisible({ timeout: SYNC });

    await expect(summary.getByTestId('summary-scorecard-week')).toContainText('Nov 2');

    const statuses: Record<string, string> = {
      m1: 'off_track', // 8 < 10
      m2: 'on_track', // 3.0, at most 3
      m3: 'off_track', // 4.5, outside 2..4
      m4: 'on_track', // exactly 1
      m5: 'off_track', // no score in a closed week
    };
    await expect(summary.getByTestId(/^summary-measurable-/)).toHaveCount(5);
    for (const [id, status] of Object.entries(statuses)) {
      await expect(summary.getByTestId(`summary-measurable-${id}`), `${id}`).toHaveAttribute('data-status', status);
    }

    await expect(summary.getByTestId(/^summary-issue-/)).toHaveCount(1);
    await expect(summary.getByTestId('summary-issue-i2')).toContainText('Two key accounts at risk');

    await expect(summary.getByTestId('summary-todo')).toHaveCount(1);
    await expect(summary.getByTestId('summary-todo')).toContainText('Exec call with account');
    await expect(summary.getByTestId('summary-todo')).toContainText('Blake Brooks');

    await expect(summary.getByTestId(/^summary-attendee-/)).toHaveCount(2);
    await expect(summary.getByTestId('summary-attendee-u2')).toContainText('Blake Brooks');
    await expect(summary.getByTestId('summary-attendee-u3')).toContainText('Casey Cho');

    await expect(summary.getByTestId('summary-rating')).toHaveText(averageText('9.0'));
  }

  // The meeting is over: B can no longer rate; both are offered a way back.
  await expectNoEnabled(b, 'rating-input');
  await expect(b.getByTestId('advance-section')).toHaveCount(0);
  await expect(f.getByTestId('advance-section')).toHaveCount(0);
  await expect(f.getByTestId('end-meeting')).toHaveCount(0);
  await expect(f.getByRole('link', { name: 'Back to team' })).toBeVisible();
  await b.getByRole('link', { name: 'Back to team' }).click();
  await expect(b).toHaveURL(/\/teams\/team_lead$/);
  await expect(b.getByRole('heading', { name: 'Scorecard', exact: true })).toBeVisible();
});

test('E2E-33 ending asks first; after a reload the last meeting\'s summary is still one click away', async ({
  meetingPair,
}) => {
  const { facilitator: f, follower: b } = meetingPair;
  await startMeeting(f);
  await openMeeting(b);
  await joinMeeting(b, 'u2');

  await test.step('End meeting opens a confirmation; "Keep going" leaves the meeting running', async () => {
    await f.getByTestId('end-meeting').click();
    const dialog = f.getByRole('dialog');
    await expect(dialog).toContainText('End the meeting?');
    await dialog.getByRole('button', { name: 'Keep going' }).click();
    await expect(dialog).toBeHidden();
    await expectSection(f, 'scorecard');
    await expect(b.getByTestId('meeting-summary')).toHaveCount(0);
  });

  await test.step('confirming ends it for everyone', async () => {
    await endMeeting(f);
    await expect(f.getByTestId('meeting-summary')).toBeVisible({ timeout: SYNC });
    await expect(b.getByTestId('meeting-summary')).toBeVisible({ timeout: SYNC });
  });

  await test.step('after a reload, "Last meeting" opens the same summary', async () => {
    await b.reload();
    await expect(b.getByTestId('start-meeting')).toBeVisible();
    await expect(b.getByTestId('meeting-summary')).toHaveCount(0); // collapsed until asked for
    await b.getByTestId('toggle-last-summary').click();
    const summary = b.getByTestId('meeting-summary');
    await expect(summary).toBeVisible();
    await expect(summary.getByTestId('summary-scorecard-week')).toContainText('Nov 2');
    await expect(summary.getByTestId(/^summary-attendee-/)).toHaveCount(2);
    await expect(summary.getByTestId('summary-rating')).toHaveText('No ratings');
  });
});
