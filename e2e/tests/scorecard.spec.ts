/**
 * B. Team page: Scorecard. E2E-05..10, E2E-35 (docs/verification/e2e-spec-list.md).
 * Seed "now" is Wed 2026-11-11 (Chicago): current week Nov 9, last closed week Nov 2.
 */
import {
  SYNC,
  alertMessage,
  editScore,
  expect,
  expectLive,
  gotoTeam,
  issueRows,
  issuesList,
  loginAs,
  makeIssueButton,
  scoreCell,
  scoreText,
  statusMessage,
  test,
} from '../fixtures';

/** The 13-week window at the seed's now: Aug 17 .. Nov 9 (Mondays). */
const WEEKS = [
  '2026-08-17', '2026-08-24', '2026-08-31', '2026-09-07', '2026-09-14', '2026-09-21', '2026-09-28',
  '2026-10-05', '2026-10-12', '2026-10-19', '2026-10-26', '2026-11-02', '2026-11-09',
];
const WEEK_LABELS = [
  'Aug 17', 'Aug 24', 'Aug 31', 'Sep 7', 'Sep 14', 'Sep 21', 'Sep 28',
  'Oct 5', 'Oct 12', 'Oct 19', 'Oct 26', 'Nov 2', 'Nov 9',
];

/**
 * Goal text is pinned by contracts.md section 5 (`measurable-goal-{id}`): "≥ v", "≤ v",
 * "min–max" (en dash) or "= v", numbers in JavaScript's default formatting (3.0 shows as 3).
 */
const LEADERSHIP_MEASURABLES = [
  { id: 'm1', name: 'New deals closed', owner: 'Blake Brooks', unit: 'count', goal: '≥ 10' }, // at_least 10
  { id: 'm2', name: 'Customer churn', owner: 'Casey Cho', unit: '%', goal: '≤ 3' }, // at_most 3.0
  { id: 'm3', name: 'Avg first response', owner: 'Dana Diaz', unit: 'hours', goal: '2–4' }, // between 2 and 4
  { id: 'm4', name: 'Payroll runs', owner: 'Casey Cho', unit: 'count', goal: '= 1' }, // exactly 1
  { id: 'm5', name: 'Cash on hand', owner: 'Dana Diaz', unit: '$k', goal: '≥ 500' }, // at_least 500
];

test('E2E-05 scorecard grid shows 5 measurables x 13 weeks with server statuses', async ({ page }) => {
  // Pinned rather than inherited from the device preset: the layout checks below depend on it.
  await page.setViewportSize({ width: 1280, height: 720 });
  await loginAs(page, 'u2');
  await gotoTeam(page, 'team_lead');

  // 5 rows x 13 weeks, and nothing from other teams (m6, m7).
  await expect(page.getByTestId(/^score-cell-/)).toHaveCount(5 * 13);
  for (const m of LEADERSHIP_MEASURABLES) {
    for (const week of WEEKS) {
      await expect(scoreCell(page, m.id, week)).toBeVisible();
    }
  }
  await expect(page.getByTestId(/^score-cell-m[67]-/)).toHaveCount(0);
  // Window edges: Aug 10 and Nov 16 are outside it.
  await expect(page.getByTestId(/^score-cell-m1-(2026-08-10|2026-11-16)$/)).toHaveCount(0);

  // Week columns Aug 17 .. Nov 9, left to right.
  let previousX = -Infinity;
  for (const label of WEEK_LABELS) {
    const header = page.getByRole('columnheader', { name: label, exact: true });
    await expect(header).toBeVisible();
    const box = await header.boundingBox();
    expect(box, `bounding box of column ${label}`).not.toBeNull();
    expect(box!.x, `column ${label} is right of the previous week`).toBeGreaterThan(previousX);
    previousX = box!.x;
  }
  await expect(page.getByRole('columnheader', { name: 'Aug 10', exact: true })).toHaveCount(0);
  await expect(page.getByRole('columnheader', { name: 'Nov 16', exact: true })).toHaveCount(0);

  // Each row shows its owner, goal and unit.
  for (const m of LEADERSHIP_MEASURABLES) {
    const row = page.getByRole('row').filter({ has: scoreCell(page, m.id, '2026-11-09') });
    await expect(row).toHaveCount(1);
    await expect(row).toContainText(m.name);
    await expect(row).toContainText(m.owner);
    await expect(row).toContainText(m.unit);
    // The goal, inside the Measurable's own row, with the exact contract text.
    await expect(row.getByTestId(`measurable-goal-${m.id}`), `${m.id} goal`).toHaveText(m.goal);
  }
  await expect(page.getByTestId(/^measurable-goal-/)).toHaveCount(5);

  // Layout, as an editor whose cells carry Make it an Issue flags (the widest grid). Measured by
  // geometry: toBeInViewport ignores sticky overlap, so a covered cell would still count as visible.
  const grid = page.getByRole('table').locator('xpath=..');
  const rowOf = (id: string) => page.getByRole('row').filter({ has: scoreCell(page, id, '2026-11-09') });

  // 1280 px: the whole 13-week grid fits, so nothing scrolls and the earliest week starts right of the
  // label columns (the grid used to overflow by 25 px, auto-scroll right and cover the start of Goal).
  expect(await grid.evaluate((el) => el.scrollWidth - el.clientWidth), 'the grid fits at 1280 px').toBeLessThanOrEqual(0);
  for (const m of LEADERSHIP_MEASURABLES) {
    const goalCell = await rowOf(m.id).getByRole('cell').filter({ has: page.getByTestId(`measurable-goal-${m.id}`) }).boundingBox();
    const firstWeek = await scoreCell(page, m.id, WEEKS[0]).boundingBox();
    expect(goalCell && firstWeek, `${m.id} boxes`).toBeTruthy();
    expect(firstWeek!.x, `${m.id} ${WEEKS[0]} starts right of Goal`).toBeGreaterThanOrEqual(goalCell!.x + goalCell!.width - 1);
  }

  // 1024 px: the grid overflows and opens scrolled to the newest week; Goal stays pinned beside
  // Measurable, uncovered (the point at its text's left edge belongs to Goal, not to Measurable).
  await page.setViewportSize({ width: 1024, height: 720 });
  await gotoTeam(page, 'team_lead');
  await expect(scoreCell(page, 'm1', WEEKS[0])).toBeAttached();
  expect(await grid.evaluate((el) => el.scrollLeft), 'the grid opened scrolled to the newest week').toBeGreaterThan(0);
  for (const m of LEADERSHIP_MEASURABLES) {
    const header = await rowOf(m.id).getByRole('rowheader').boundingBox();
    const goal = page.getByTestId(`measurable-goal-${m.id}`);
    const goalBox = await goal.boundingBox();
    expect(header && goalBox, `${m.id} boxes`).toBeTruthy();
    expect(goalBox!.x, `${m.id} goal is right of the Measurable column`).toBeGreaterThanOrEqual(header!.x + header!.width);
    const onTop = await goal.evaluate((el) => {
      const r = el.getBoundingClientRect();
      const hit = document.elementFromPoint(r.left + 1, r.top + r.height / 2);
      return hit !== null && el.closest('td')!.contains(hit);
    });
    expect(onTop, `${m.id} goal is not covered`).toBe(true);
  }

  // Exact cells from the spec table.
  const cases: Array<{ m: string; week: string; score: string | null; status: string }> = [
    { m: 'm1', week: '2026-11-02', score: '8', status: 'off_track' }, // below 10
    { m: 'm2', week: '2026-11-02', score: '3.0', status: 'on_track' }, // boundary of at most 3
    { m: 'm3', week: '2026-10-19', score: '2.0', status: 'on_track' }, // lower boundary of between
    { m: 'm5', week: '2026-10-19', score: null, status: 'off_track' }, // closed week, no score
    { m: 'm5', week: '2026-11-09', score: '520', status: 'on_track' }, // current week, scored
    { m: 'm1', week: '2026-11-09', score: null, status: 'pending' }, // current week, no score
  ];
  for (const c of cases) {
    const cell = scoreCell(page, c.m, c.week);
    await expect(cell, `${c.m} / ${c.week} status`).toHaveAttribute('data-status', c.status);
    if (c.score === null) {
      await expect(cell, `${c.m} / ${c.week} is empty`).not.toHaveText(/\d/);
    } else {
      await expect(cell, `${c.m} / ${c.week} score`).toHaveText(scoreText(c.score));
    }
  }
});

test('E2E-06 edit a score inline; it persists and its status is recomputed', async ({ page }) => {
  await loginAs(page, 'u2');
  await gotoTeam(page, 'team_lead');
  const label = 'Score for New deals closed, week of Nov 9';
  const cell = scoreCell(page, 'm1', '2026-11-09');
  await expect(cell).toHaveAttribute('data-status', 'pending');

  // Escape cancels: the typed 99 is never saved (contracts.md section 5: "Escape cancels").
  await cell.click();
  const editor = page.getByRole('textbox', { name: label, exact: true });
  await expect(editor).toBeVisible();
  await editor.fill('99');
  await editor.press('Escape');
  await expect(editor).toBeHidden();
  await expect(cell).toHaveAttribute('data-status', 'pending');
  await expect(cell).not.toHaveText(/\d/);
  await page.reload();
  await expect(cell).toHaveAttribute('data-status', 'pending');
  await expect(cell, 'still empty after a reload: Escape saved nothing').not.toHaveText(/\d/);

  await editScore(page, 'm1', '2026-11-09', label, '12');
  await expect(cell).toHaveText(scoreText('12'));
  await expect(cell).toHaveAttribute('data-status', 'on_track');

  await page.reload();
  await expect(cell).toHaveText(scoreText('12'));
  await expect(cell).toHaveAttribute('data-status', 'on_track');

  await editScore(page, 'm1', '2026-11-09', label, '9');
  await expect(cell).toHaveText(scoreText('9'));
  await expect(cell).toHaveAttribute('data-status', 'off_track');

  await page.reload();
  await expect(cell).toHaveText(scoreText('9'));
  await expect(cell).toHaveAttribute('data-status', 'off_track');
});

test('E2E-07 a score edit reaches another browser without a reload', async ({ meetingPair }) => {
  const { facilitator: casey, follower: blake } = meetingPair; // u3, u2
  await gotoTeam(casey, 'team_lead');
  await gotoTeam(blake, 'team_lead');
  await expectLive(casey);
  await expectLive(blake);
  const caseysCell = scoreCell(casey, 'm2', '2026-11-09');
  await expect(caseysCell).toHaveAttribute('data-status', 'pending');

  await editScore(blake, 'm2', '2026-11-09', 'Score for Customer churn, week of Nov 9', '4');
  await expect(scoreCell(blake, 'm2', '2026-11-09')).toHaveAttribute('data-status', 'off_track');

  // at_most 3: 4 is off track. Casey sees it within the sync budget.
  await expect(caseysCell).toHaveText(scoreText('4'), { timeout: SYNC });
  await expect(caseysCell).toHaveAttribute('data-status', 'off_track', { timeout: SYNC });
});

test('E2E-08 Make it an Issue creates a linked Issue owned by the clicking user', async ({ page }) => {
  await loginAs(page, 'u6'); // Finley Ford, Sales
  await gotoTeam(page, 'team_sales');
  await expect(scoreCell(page, 'm6', '2026-11-02')).toHaveAttribute('data-status', 'off_track');
  await expect(issueRows(page)).toHaveCount(1); // i8

  await makeIssueButton(page, 'm6', '2026-11-02').click();

  await expect(statusMessage(page, 'Issue created: Qualified leads, week of Nov 2')).toBeVisible({ timeout: SYNC });
  await expect(statusMessage(page, 'Existing Issue:')).toHaveCount(0);
  const rows = issueRows(page);
  await expect(rows).toHaveCount(2);
  // No priority, so it is listed last, after i8 (priority 3).
  await expect(rows.first()).toHaveAttribute('data-testid', 'issue-row-i8');
  const created = rows.last();
  await expect(created.getByText('Qualified leads, week of Nov 2', { exact: true })).toBeVisible();
  await expect(created).toContainText('Finley Ford');
  await expect(created).toContainText('Qualified leads · week of Nov 2');
  await expect(created.getByLabel('Priority').getByRole('option', { selected: true })).toHaveText('None');

  // Persisted on the server, not just optimistic UI.
  await page.reload();
  await expect(issueRows(page)).toHaveCount(2);
  await expect(issueRows(page).last()).toContainText('Qualified leads, week of Nov 2');
});

test('E2E-09a Make it an Issue on a cell with an open linked Issue returns it (i5)', async ({ page }) => {
  await loginAs(page, 'u3'); // Casey Cho
  await gotoTeam(page, 'team_lead');
  await expect(issueRows(page)).toHaveCount(5);

  await makeIssueButton(page, 'm1', '2026-11-02').click();

  // The open Issue is returned: a status message names it and its row is highlighted.
  await expect(statusMessage(page, 'Existing Issue: New deals closed, week of Nov 2')).toBeVisible({
    timeout: SYNC,
  });
  await expect(statusMessage(page, 'Issue created:')).toHaveCount(0);
  const i5 = page.getByTestId('issue-row-i5');
  await expect(i5).toHaveAttribute('data-highlighted', 'true', { timeout: SYNC });
  await expect(issueRows(page)).toHaveCount(5, { timeout: SYNC });
  for (const other of ['i1', 'i2', 'i3', 'i4']) {
    await expect(page.getByTestId(`issue-row-${other}`)).not.toHaveAttribute('data-highlighted', 'true');
  }

  // No new row; the existing i5 is shown, still owned by Blake Brooks (not the clicker).
  await expect(i5).toBeVisible();
  await expect(i5).toContainText('New deals closed, week of Nov 2');
  await expect(i5).toContainText('Blake Brooks');
  await expect(i5).not.toContainText('Casey Cho');
  await expect(issueRows(page)).toHaveCount(5);
  await expect(issuesList(page).getByText('New deals closed, week of Nov 2', { exact: true })).toHaveCount(1);

  await page.reload();
  await expect(issueRows(page)).toHaveCount(5);
  await expect(page.getByTestId('issue-row-i5')).toContainText('Blake Brooks');
});

test('E2E-09b on-track and pending cells offer no Make it an Issue', async ({ page }) => {
  await loginAs(page, 'u3');
  await gotoTeam(page, 'team_lead');
  // Positive control: the off-track cell does offer it, so the page has rendered.
  await expect(makeIssueButton(page, 'm1', '2026-11-02')).toBeVisible();

  // On track: m2 / Nov 2 (3.0, at most 3) and m5 / Nov 9 (520, current week, scored).
  await expect(scoreCell(page, 'm2', '2026-11-02')).toHaveAttribute('data-status', 'on_track');
  await expect(makeIssueButton(page, 'm2', '2026-11-02')).toHaveCount(0);
  await expect(makeIssueButton(page, 'm5', '2026-11-09')).toHaveCount(0);
  // Pending: m1 / Nov 9 (current week, no score).
  await expect(scoreCell(page, 'm1', '2026-11-09')).toHaveAttribute('data-status', 'pending');
  await expect(makeIssueButton(page, 'm1', '2026-11-09')).toHaveCount(0);
});

test('E2E-10 simultaneous Make it an Issue from two browsers yields one Issue', async ({ meetingPair }) => {
  const { facilitator: casey, follower: blake } = meetingPair; // u3, u2
  await gotoTeam(casey, 'team_lead');
  await gotoTeam(blake, 'team_lead');
  await expectLive(casey);
  await expectLive(blake);
  await expect(issueRows(casey)).toHaveCount(5);
  await expect(issueRows(blake)).toHaveCount(5);
  await expect(scoreCell(casey, 'm3', '2026-11-02')).toHaveAttribute('data-status', 'off_track');

  // Both click at the same moment. API-03 is the authoritative concurrency test.
  await Promise.all([
    makeIssueButton(casey, 'm3', '2026-11-02').click(),
    makeIssueButton(blake, 'm3', '2026-11-02').click(),
  ]);

  const title = 'Avg first response, week of Nov 2';
  for (const p of [casey, blake]) {
    await expect(issueRows(p)).toHaveCount(6, { timeout: SYNC }); // 5 -> 6, not 7
    await expect(issuesList(p).getByText(title, { exact: true })).toHaveCount(1, { timeout: SYNC });
  }

  // After a reload both browsers show the same single Issue (same id).
  await casey.reload();
  await blake.reload();
  const caseysRow = issueRows(casey).filter({ hasText: title });
  const blakesRow = issueRows(blake).filter({ hasText: title });
  await expect(caseysRow).toHaveCount(1);
  await expect(blakesRow).toHaveCount(1);
  await expect(issueRows(casey)).toHaveCount(6);
  const id = await caseysRow.getAttribute('data-testid');
  expect(id).toMatch(/^issue-row-/);
  await expect(blakesRow).toHaveAttribute('data-testid', id!);
});

test('E2E-35 a score saved from a stale view is refused, not overwritten (lost-update protection)', async ({
  meetingPair,
}) => {
  const { facilitator: casey, follower: blake } = meetingPair; // u3, u2, separate contexts
  await gotoTeam(casey, 'team_lead');
  await gotoTeam(blake, 'team_lead');
  await expectLive(casey);
  await expectLive(blake);
  const label = 'Score for New deals closed, week of Nov 9';
  const caseysCell = scoreCell(casey, 'm1', '2026-11-09');
  const blakesCell = scoreCell(blake, 'm1', '2026-11-09');
  await expect(caseysCell).toHaveAttribute('data-status', 'pending');
  await expect(blakesCell).toHaveAttribute('data-status', 'pending');

  // Both open the same (empty) cell before either saves.
  await caseysCell.click();
  const caseysEditor = casey.getByRole('textbox', { name: label, exact: true });
  await expect(caseysEditor).toBeVisible();
  await blakesCell.click();
  const blakesEditor = blake.getByRole('textbox', { name: label, exact: true });
  await expect(blakesEditor).toBeVisible();

  // Casey saves first.
  await caseysEditor.fill('12');
  await caseysEditor.press('Enter');
  await expect(caseysCell).toHaveText(scoreText('12'));
  await expect(caseysCell).toHaveAttribute('data-status', 'on_track');

  // Blake's editor is still open on the empty cell he saw; his save must not overwrite Casey's 12.
  await expect(blakesEditor).toBeVisible();
  await blakesEditor.fill('9');
  await blakesEditor.press('Enter');

  // The server's conflict message is shown, and the cell shows Casey's value (not Blake's 9).
  await expect(alertMessage(blake, /Someone else changed this score \(it is now 12\)/)).toBeVisible({ timeout: SYNC });
  await expect(blakesCell).toHaveText(scoreText('12'), { timeout: SYNC });
  await expect(blakesCell).toHaveAttribute('data-status', 'on_track', { timeout: SYNC });
  await expect(blakesCell).not.toHaveText(scoreText('9'));
  // Casey's page never saw Blake's value either.
  await expect(caseysCell).toHaveText(scoreText('12'));

  // Persisted on the server: still 12 after a reload, in both browsers.
  await blake.reload();
  await casey.reload();
  await expect(scoreCell(blake, 'm1', '2026-11-09')).toHaveText(scoreText('12'));
  await expect(scoreCell(casey, 'm1', '2026-11-09')).toHaveText(scoreText('12'));

  // Saving again from the now-current view works (the conflict is not sticky).
  await editScore(blake, 'm1', '2026-11-09', label, '9');
  await expect(scoreCell(blake, 'm1', '2026-11-09')).toHaveText(scoreText('9'));
  await expect(scoreCell(blake, 'm1', '2026-11-09')).toHaveAttribute('data-status', 'off_track');
  await expect(alertMessage(blake, /Someone else changed this score/)).toHaveCount(0);
});
