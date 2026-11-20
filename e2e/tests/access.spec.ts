/**
 * A. Access and navigation: E2E-01..04 (docs/verification/e2e-spec-list.md).
 * Server-side enforcement is proven by the API-* tests; these specs check what the UI shows.
 */
import { expect, gotoTeam, loginAs, scoreCell, makeIssueButton, test } from '../fixtures';

const LEADERSHIP_ISSUE_TITLES = [
  'Hiring pipeline is slow', // i1
  'Two key accounts at risk', // i2
  'Support coverage on weekends', // i3
  'Idea: quarterly customer survey', // i4
  'New deals closed, week of Nov 2', // i5
  'Payroll runs, week of Oct 26', // i6
  'Onboarding docs are outdated', // i7
];

test('E2E-01 sign in with the user switcher lands on a team page showing the user', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByRole('heading', { name: 'Sign in' })).toBeVisible();
  // One button per seeded user, named by the user's name.
  await expect(page.getByRole('button', { name: 'Blake Brooks', exact: true })).toBeVisible();

  await page.getByRole('button', { name: 'Blake Brooks', exact: true }).click();

  // Redirects to the first team's page (Blake's teams by name: Leadership, Sales).
  await expect(page).toHaveURL(/\/teams\/team_lead$/);
  await expect(page.getByRole('heading', { name: 'Scorecard', exact: true })).toBeVisible();
  await expect(page.getByRole('banner')).toContainText('Blake Brooks');
  await expect(page.getByRole('button', { name: 'Sign out' })).toBeVisible();
});

test('E2E-02 team switcher lists only the user’s teams (Admins see every team)', async ({ browser }) => {
  // Each user in their own context, so no session can leak between them.
  const cases: Array<{ user: 'u1' | 'u2' | 'u5'; teams: string[] }> = [
    { user: 'u2', teams: ['Leadership', 'Sales'] },
    { user: 'u1', teams: ['Leadership', 'Operations', 'Sales'] },
    { user: 'u5', teams: ['Leadership'] },
  ];
  for (const { user, teams } of cases) {
    await test.step(`as ${user}`, async () => {
      const context = await browser.newContext();
      try {
        const page = await context.newPage();
        await loginAs(page, user);
        const switcher = page.getByTestId('team-switcher');
        await expect(switcher).toBeVisible();
        // A native <select> labelled "Team" with one option per accessible team.
        await expect(page.getByLabel('Team', { exact: true })).toHaveAttribute('data-testid', 'team-switcher');
        // The spec lists the set; GET /api/teams sorts by name, so compare as a set.
        const options = switcher.getByRole('option');
        await expect(options).toHaveCount(teams.length);
        const labels = (await options.allTextContents()).map((t) => t.trim()).sort();
        expect(labels).toEqual([...teams].sort());
      } finally {
        await context.close();
      }
    });
  }
});

test('E2E-03 a guessed team URL is refused and shows no data from that team', async ({ page }) => {
  await loginAs(page, 'u6'); // Finley Ford, Sales only
  await expect(page).toHaveURL(/\/teams\/team_sales$/);

  for (const path of ['/teams/team_lead', '/teams/team_lead/meeting']) {
    await test.step(path, async () => {
      await page.goto(path);
      await expect(page.getByRole('heading', { name: 'Team not found' })).toBeVisible();
      await expect(page.getByRole('heading', { name: 'Scorecard', exact: true })).toHaveCount(0);
      await expect(page.getByText('New deals closed')).toHaveCount(0);
      for (const title of LEADERSHIP_ISSUE_TITLES) {
        await expect(page.getByText(title)).toHaveCount(0);
      }
      await expect(page.getByTestId(/^score-cell-/)).toHaveCount(0);
      await expect(page.getByTestId(/^issue-row-/)).toHaveCount(0);
      // The switcher still lists only Finley's own team.
      await expect(page.getByTestId('team-switcher').getByRole('option')).toHaveText(['Sales']);
    });
  }

  // A team that does not exist looks exactly the same (INT-8: no existence oracle).
  await page.goto('/teams/team_does_not_exist');
  await expect(page.getByRole('heading', { name: 'Team not found' })).toBeVisible();
});

test('E2E-04 an Observer sees every section read-only', async ({ page }) => {
  await loginAs(page, 'u5'); // Ellis Evans, Observer on Leadership
  await gotoTeam(page, 'team_lead');

  for (const name of ['Scorecard', 'Issues', 'To-Dos', 'Rocks']) {
    await expect(page.getByRole('heading', { name, exact: true })).toBeVisible();
  }
  // Data has rendered in all four sections.
  await expect(scoreCell(page, 'm1', '2026-11-02')).toBeVisible();
  await expect(page.getByTestId('issue-row-i2')).toBeVisible();
  await expect(page.getByTestId('todo-row-t31')).toBeVisible();
  await expect(page.getByTestId('rock-row-r1')).toBeVisible();

  // No editable score input, even after clicking a cell.
  await scoreCell(page, 'm1', '2026-11-09').click();
  await expect(page.getByRole('textbox', { name: /^Score for / })).toHaveCount(0);
  await expect(page.getByRole('spinbutton')).toHaveCount(0);

  // No create-issue form.
  await expect(page.getByRole('textbox', { name: 'Issue title' })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Add issue' })).toHaveCount(0);

  // No priority, solve or add-To-Do controls.
  await expect(page.getByLabel('Priority')).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Solve', exact: true })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Add To-Do' })).toHaveCount(0);

  // No done checkbox.
  await expect(page.getByRole('checkbox', { name: /^Done: / })).toHaveCount(0);

  // No enabled Make it an Issue action (absent, or present but disabled).
  const makeIssue = page.getByRole('button', { name: 'Make it an Issue' });
  const n = await makeIssue.count();
  for (let i = 0; i < n; i++) {
    await expect(makeIssue.nth(i)).toBeDisabled();
  }
  const offTrackCell = makeIssueButton(page, 'm1', '2026-11-02');
  if ((await offTrackCell.count()) > 0) await expect(offTrackCell).toBeDisabled();
});
