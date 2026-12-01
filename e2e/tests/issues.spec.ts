/**
 * C. Team page: Issues. E2E-11..15, E2E-35b (docs/verification/e2e-spec-list.md).
 * Default unsolved order on Leadership: i2, i1, i5, i3, i4 (RULE-6).
 */
import {
  SYNC,
  alertMessage,
  expect,
  expectLive,
  expectRowOrder,
  gotoTeam,
  issueRows,
  issuesList,
  loginAs,
  selectedOption,
  test,
  todosList,
} from '../fixtures';
import type { Locator, Page } from '@playwright/test';

/** Escape a literal string for use inside a RegExp. */
const escapeRegExp = (s: string): string => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

/** The error envelope's message plus any per-field messages (contracts.md section 1). */
type ErrorEnvelope = { error: { code: string; message: string; details: unknown } };
function envelopeMessages(body: ErrorEnvelope): string[] {
  const out = [body.error.message];
  if (Array.isArray(body.error.details)) {
    for (const d of body.error.details as Array<{ message?: unknown }>) {
      if (typeof d?.message === 'string') out.push(d.message);
    }
  }
  return out.map((m) => m.trim()).filter((m) => m !== '');
}

test('E2E-11 unsolved Issues are in Issue order with their fields', async ({ page }) => {
  await loginAs(page, 'u2');
  await gotoTeam(page, 'team_lead');

  await expectRowOrder(issuesList(page), 'issue-row-', ['i2', 'i1', 'i5', 'i3', 'i4']);

  // created_at in Chicago: i2 Oct 14, i1 Oct 20, i5 Nov 9, i3 Oct 5, i4 Sep 1.
  const expected = [
    { id: 'i2', title: 'Two key accounts at risk', owner: 'Blake Brooks', priority: '5', created: 'Oct 14' },
    { id: 'i1', title: 'Hiring pipeline is slow', owner: 'Casey Cho', priority: '5', created: 'Oct 20' },
    { id: 'i5', title: 'New deals closed, week of Nov 2', owner: 'Blake Brooks', priority: '4', created: 'Nov 9' },
    { id: 'i3', title: 'Support coverage on weekends', owner: 'Dana Diaz', priority: '3', created: 'Oct 5' },
    { id: 'i4', title: 'Idea: quarterly customer survey', owner: 'Blake Brooks', priority: 'None', created: 'Sep 1' },
  ];
  for (const e of expected) {
    const row = page.getByTestId(`issue-row-${e.id}`);
    await expect(row.getByText(e.title, { exact: true })).toBeVisible();
    await expect(row).toContainText(e.owner);
    await expect(selectedOption(row.getByLabel('Priority')), `${e.id} priority`).toHaveText(e.priority);
    await expect(row, `${e.id} created time`).toContainText(e.created);
  }

  // Source Measurable and week: i5 has one, i1 has none.
  await expect(page.getByTestId('issue-row-i5')).toContainText('New deals closed · week of Nov 2');
  await expect(page.getByTestId('issue-row-i1')).not.toContainText('week of');
  await expect(page.getByTestId('issue-row-i1')).not.toContainText('·');

  // Solved Issues are not in the unsolved list.
  await expect(issuesList(page).getByTestId('issue-row-i6')).toHaveCount(0);
  await expect(issuesList(page).getByTestId('issue-row-i7')).toHaveCount(0);
});

test('E2E-12 create an Issue: title required; owner is the creator; no priority sorts last', async ({ page }) => {
  await loginAs(page, 'u4'); // Dana Diaz; first team by name is Leadership
  await gotoTeam(page, 'team_lead');
  await expect(issueRows(page)).toHaveCount(5);

  // Empty title: validation message, nothing created.
  const title = page.getByRole('textbox', { name: 'Issue title' });
  await expect(title).toHaveValue('');
  await page.getByRole('button', { name: 'Add issue' }).click();
  await expect(page.getByText('Title is required')).toBeVisible();
  await expect(issueRows(page)).toHaveCount(5);

  // Valid Issue with no priority.
  await title.fill('Warehouse Wi-Fi drops');
  await page.getByRole('button', { name: 'Add issue' }).click();

  await expect(issueRows(page)).toHaveCount(6);
  const last = issueRows(page).last();
  await expect(last.getByText('Warehouse Wi-Fi drops', { exact: true })).toBeVisible();
  await expect(last).toContainText('Dana Diaz');
  await expect(selectedOption(last.getByLabel('Priority'))).toHaveText('None');
  await expect(page.getByText('Title is required')).toHaveCount(0);

  await page.reload();
  await expect(issueRows(page)).toHaveCount(6);
  await expect(issueRows(page).last()).toContainText('Warehouse Wi-Fi drops');
  await expect(issueRows(page).last()).toContainText('Dana Diaz');
  // The empty submit created nothing: still exactly one new Issue.
  await expect(issueRows(page).filter({ hasText: 'Warehouse Wi-Fi drops' })).toHaveCount(1);
});

test('E2E-12b an over-long Issue title (201 characters) is refused visibly and nothing is added', async ({ page }) => {
  await loginAs(page, 'u4'); // Dana Diaz
  await gotoTeam(page, 'team_lead');
  await expect(issueRows(page)).toHaveCount(5);
  const longTitle = 'W'.repeat(201); // contracts.md section 4: titles are 1-200 characters

  // The server's own refusal for this input, so its message is recognised if the UI shows it.
  // A 422 creates nothing, so this probe does not change the data.
  const probe = await page.request.post('/api/teams/team_lead/issues', { data: { title: longTitle } });
  expect(probe.status(), 'POST a 201-character title').toBe(422);
  const serverMessages = envelopeMessages((await probe.json()) as ErrorEnvelope);
  expect(serverMessages.length, 'the 422 envelope carries a message').toBeGreaterThan(0);
  // Either the server's message (in role="alert") or a client-side field message about the length.
  const errorText = new RegExp(
    [...serverMessages.map(escapeRegExp), 'at most 200', '200 characters', 'too long'].join('|'),
    'i',
  );

  const title = page.getByRole('textbox', { name: 'Issue title' });
  await title.fill(longTitle);
  // A maxlength that silently cuts the title to 200 would create a different Issue than typed.
  await expect(title, 'the title box keeps all 201 characters (no silent truncation)').toHaveValue(longTitle);
  await page.getByRole('button', { name: 'Add issue' }).click();

  const error: Locator = alertMessage(page, errorText).or(page.getByText(errorText));
  await expect(error.first()).toBeVisible();
  await expect(issueRows(page)).toHaveCount(5);
  await expect(issuesList(page).getByText(/^W{200,}$/)).toHaveCount(0);

  await page.reload();
  await expect(issueRows(page)).toHaveCount(5);
  await expect(issuesList(page).getByText(/^W{200,}$/)).toHaveCount(0);
});

test('E2E-13 setting priority reorders the list (ties: oldest first)', async ({ page }) => {
  await loginAs(page, 'u2');
  await gotoTeam(page, 'team_lead');
  await expectRowOrder(issuesList(page), 'issue-row-', ['i2', 'i1', 'i5', 'i3', 'i4']);

  await page.getByTestId('issue-row-i4').getByLabel('Priority').selectOption({ label: '5' });

  // Within priority 5, i4 (created Sep 1) is older than i2 (Oct 14) and i1 (Oct 20).
  await expectRowOrder(issuesList(page), 'issue-row-', ['i4', 'i2', 'i1', 'i5', 'i3']);
  await expect(selectedOption(page.getByTestId('issue-row-i4').getByLabel('Priority'))).toHaveText('5');

  await page.reload();
  await expectRowOrder(issuesList(page), 'issue-row-', ['i4', 'i2', 'i1', 'i5', 'i3']);
});

test('E2E-14 solving requires a note; the solved view shows note and solved time', async ({ page }) => {
  await loginAs(page, 'u3');
  await gotoTeam(page, 'team_lead');
  const i1 = issuesList(page).getByTestId('issue-row-i1');

  // Empty note is blocked.
  await i1.getByRole('button', { name: 'Solve', exact: true }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole('textbox', { name: 'Resolution note' })).toHaveValue('');
  await dialog.getByRole('button', { name: 'Solve issue' }).click();
  await expect(dialog.getByText('A note is required')).toBeVisible();
  await expect(dialog).toBeVisible();
  await expect(i1).toBeVisible();

  // Solve with a note.
  await dialog.getByRole('textbox', { name: 'Resolution note' }).fill('Recruiter engaged');
  await dialog.getByRole('button', { name: 'Solve issue' }).click();
  await expect(dialog).toBeHidden();
  await expect(i1).toHaveCount(0);
  await expectRowOrder(issuesList(page), 'issue-row-', ['i2', 'i5', 'i3', 'i4']);

  // Solved view: i1 with its note and solved time, next to seeded i6 and i7.
  await page.getByRole('button', { name: 'Solved issues' }).click();
  const solved = page.getByTestId('solved-issues-list');
  await expect(solved).toBeVisible();
  // Most recently solved first: i1 (now, Nov 11), i6 (Nov 4), i7 (Oct 28).
  await expectRowOrder(solved, 'issue-row-', ['i1', 'i6', 'i7']);
  const s1 = solved.getByTestId('issue-row-i1');
  await expect(s1).toContainText('Hiring pipeline is slow');
  await expect(s1).toContainText('Recruiter engaged');
  await expect(s1).toContainText('Nov 11');
  const s6 = solved.getByTestId('issue-row-i6');
  await expect(s6).toContainText('Bank holiday moved the run; added a reminder.');
  await expect(s6).toContainText('Nov 4');
  const s7 = solved.getByTestId('issue-row-i7');
  await expect(s7).toContainText('Assign an owner and refresh the docs.');
  await expect(s7).toContainText('Oct 28');

  // Persisted.
  await page.reload();
  await expect(issuesList(page).getByTestId('issue-row-i1')).toHaveCount(0);
});

test('E2E-14b concurrent solve: the second browser gets the server conflict and the first note is kept', async ({
  meetingPair,
}) => {
  const { facilitator: casey, follower: blake } = meetingPair; // u3 (F), u2 (B), separate contexts
  await gotoTeam(casey, 'team_lead');
  await gotoTeam(blake, 'team_lead');
  await expectLive(casey);
  await expectLive(blake);

  const openSolve = async (p: Page, note: string): Promise<Locator> => {
    await issuesList(p).getByTestId('issue-row-i1').getByRole('button', { name: 'Solve', exact: true }).click();
    const dialog = p.getByRole('dialog');
    await expect(dialog).toBeVisible();
    await dialog.getByRole('textbox', { name: 'Resolution note' }).fill(note);
    return dialog;
  };
  // Both have the Solve dialog for i1 open before either submits.
  const caseysDialog = await openSolve(casey, 'first');
  const blakesDialog = await openSolve(blake, 'second');

  // F submits first and wins.
  await caseysDialog.getByRole('button', { name: 'Solve issue' }).click();
  await expect(caseysDialog).toBeHidden();
  await expect(issuesList(casey).getByTestId('issue-row-i1')).toHaveCount(0);

  // The server's conflict message for a second solve (409, contracts.md section 4). A 409
  // changes nothing, so this probe does not affect the outcome.
  const probe = await blake.request.post('/api/teams/team_lead/issues/i1/solve', { data: { note: 'probe' } });
  expect(probe.status(), 'second solve of i1').toBe(409);
  const conflict = ((await probe.json()) as ErrorEnvelope).error.message.trim();
  expect(conflict, 'the 409 envelope carries a message').not.toBe('');

  // B's list loses i1 through real time, but B's open dialog (and the typed note) is not
  // thrown away silently: B can still submit and must be told why it failed.
  await expect(issuesList(blake).getByTestId('issue-row-i1')).toHaveCount(0, { timeout: SYNC });
  await expect(blakesDialog).toBeVisible();
  await expect(blakesDialog.getByRole('textbox', { name: 'Resolution note' })).toHaveValue('second');
  await blakesDialog.getByRole('button', { name: 'Solve issue' }).click();

  // The refusal is shown with the server's message, and nothing is rolled back into the list.
  await expect(alertMessage(blake, conflict)).toBeVisible({ timeout: SYNC });
  await expect(issuesList(blake).getByTestId('issue-row-i1')).toHaveCount(0, { timeout: SYNC });

  // The winner's note is the one kept.
  await blake.reload();
  await expect(issuesList(blake).getByTestId('issue-row-i1')).toHaveCount(0);
  await blake.getByRole('button', { name: 'Solved issues' }).click();
  const solvedI1 = blake.getByTestId('solved-issues-list').getByTestId('issue-row-i1');
  await expect(solvedI1).toContainText('Hiring pipeline is slow');
  await expect(solvedI1).toContainText('first');
  await expect(solvedI1).not.toContainText('second');
});

test('E2E-35b a priority changed from a stale view is refused, and the row shows the current priority', async ({
  meetingPair,
}) => {
  const { facilitator: casey, follower: blake } = meetingPair; // u3, u2, separate contexts
  await gotoTeam(casey, 'team_lead');
  await gotoTeam(blake, 'team_lead');
  await expectLive(casey);
  await expectLive(blake);
  const blakesSelect = issuesList(blake).getByTestId('issue-row-i3').getByLabel('Priority');
  await expect(selectedOption(blakesSelect)).toHaveText('3');

  // Keep Blake's view stale deterministically: hold his refetches of the unsolved list (the real-time
  // invalidate still arrives; its refetch is parked until Blake has made his change).
  const isUnsolvedList = (url: URL) => url.pathname === '/api/teams/team_lead/issues' && url.searchParams.get('status') === 'unsolved';
  let hold = true;
  const parked: Array<() => Promise<void>> = [];
  let sawRefetch!: () => void;
  const refetchParked = new Promise<void>((resolve) => (sawRefetch = resolve));
  await blake.route(isUnsolvedList, async (route) => {
    if (!hold) return route.continue();
    parked.push(() => route.continue().catch(() => undefined)); // may have been aborted meanwhile
    sawRefetch();
  });

  // Casey changes i3 from 3 to 5; Blake's page is told, but its refetch is parked.
  await issuesList(casey).getByTestId('issue-row-i3').getByLabel('Priority').selectOption({ label: '5' });
  await expect(selectedOption(issuesList(casey).getByTestId('issue-row-i3').getByLabel('Priority'))).toHaveText('5');
  await refetchParked;
  await expect(selectedOption(blakesSelect), "Blake's view is still stale").toHaveText('3');

  // Blake, still seeing 3, sets 1: the server refuses (Casey's 5 is not overwritten).
  hold = false;
  await blakesSelect.selectOption({ label: '1' });
  await expect(
    alertMessage(blake, "Someone else changed this Issue's priority (it now has priority 5); your change was not saved"),
  ).toBeVisible({ timeout: SYNC });
  await expect(selectedOption(blakesSelect)).toHaveText('5', { timeout: SYNC });
  for (const release of parked) await release();

  await blake.reload();
  await expect(selectedOption(issuesList(blake).getByTestId('issue-row-i3').getByLabel('Priority'))).toHaveText('5');
});

test('E2E-15a add a To-Do from an Issue: owner options, due in 7 days, linked source', async ({ page }) => {
  await loginAs(page, 'u2');
  await gotoTeam(page, 'team_lead');

  await page.getByTestId('issue-row-i3').getByRole('button', { name: 'Add To-Do' }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog).toBeVisible();

  // Team's Admins and Team Members (INT-6). Observer Ellis Evans is not offered.
  const owner = dialog.getByLabel('Owner');
  await expect(owner.getByRole('option')).toHaveText(['Avery Admin', 'Blake Brooks', 'Casey Cho', 'Dana Diaz']);
  await expect(owner.getByRole('option', { name: 'Ellis Evans' })).toHaveCount(0);

  await dialog.getByRole('textbox', { name: 'To-Do title' }).fill('Draft weekend rota');
  await owner.selectOption({ label: 'Dana Diaz' });
  await dialog.getByRole('button', { name: 'Create To-Do' }).click();
  await expect(dialog).toBeHidden();

  // Due = today (Nov 11) + 7 = Nov 18, 2026. The date display format is not pinned by the
  // contract, so only the month and day are asserted.
  const row = todosList(page).getByTestId(/^todo-row-/).filter({ hasText: 'Draft weekend rota' });
  await expect(row).toHaveCount(1);
  await expect(row).toContainText('Nov 18');
  await expect(row).toContainText('Dana Diaz');
  await expect(row).toContainText('Support coverage on weekends');
  await expect(row.getByTestId('overdue-badge')).toHaveCount(0);

  await page.reload();
  const reloaded = todosList(page).getByTestId(/^todo-row-/).filter({ hasText: 'Draft weekend rota' });
  await expect(reloaded).toContainText('Nov 18');
  await expect(reloaded).toContainText('Dana Diaz');
  await expect(reloaded).toContainText('Support coverage on weekends');
});

test('E2E-15b owner options on Sales include any Admin and exclude the Observer (INT-6)', async ({ page }) => {
  await loginAs(page, 'u6'); // Finley Ford, Sales
  await gotoTeam(page, 'team_sales');

  await page.getByTestId('issue-row-i8').getByRole('button', { name: 'Add To-Do' }).click();
  const dialog = page.getByRole('dialog');
  await expect(dialog).toBeVisible();
  const owner = dialog.getByLabel('Owner');
  // Avery is an Admin (member of Leadership only) and can own in every team; Gray Green is an Observer.
  await expect(owner.getByRole('option')).toHaveText(['Avery Admin', 'Blake Brooks', 'Finley Ford']);
  await expect(owner.getByRole('option', { name: 'Gray Green' })).toHaveCount(0);
});
