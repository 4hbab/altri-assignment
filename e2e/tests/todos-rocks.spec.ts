/**
 * C. Team page: To-Dos and Rocks. E2E-16..19, E2E-34 (docs/verification/e2e-spec-list.md).
 * Today is Wed 2026-11-11 (Chicago); the last closed week is Nov 2.
 */
import { expect, gotoTeam, loginAs, test } from '../fixtures';

test('E2E-16 overdue flags: due before today and not done (due today is not overdue)', async ({ page }) => {
  await loginAs(page, 'u2');
  await gotoTeam(page, 'team_lead');
  const row = (id: string) => page.getByTestId('todos-list').getByTestId(`todo-row-${id}`);

  // t12 due Nov 1, t31 due Nov 10: overdue.
  for (const id of ['t12', 't31']) {
    await expect(row(id).getByTestId('overdue-badge'), `${id} is overdue`).toBeVisible();
    await expect(row(id).getByTestId('overdue-badge')).toHaveText('Overdue');
  }
  // t30 due today (Nov 11) and t32 due Nov 13: not overdue.
  for (const id of ['t30', 't32']) {
    await expect(row(id)).toBeVisible();
    await expect(row(id).getByTestId('overdue-badge'), `${id} is not overdue`).toHaveCount(0);
  }
  // Done To-Dos are never flagged, even when long past due (t1 due Sep 15, done).
  await expect(row('t1').getByTestId('overdue-badge')).toHaveCount(0);
  // Exactly the two seeded overdue To-Dos are flagged.
  await expect(page.getByTestId('todos-list').getByTestId('overdue-badge')).toHaveCount(2);

  // Source Issue of t30 is i6.
  await expect(row('t30')).toContainText('Payroll runs, week of Oct 26');
  await expect(row('t30')).toContainText('Set payroll reminder');
});

test('E2E-17 last closed week completion rate: 90% meets target; Sales has none due', async ({ page }) => {
  await loginAs(page, 'u2');
  await gotoTeam(page, 'team_lead');

  // Week of Nov 2: 9 of 10 done by Sunday 23:59:59 local (t28 on time, t29 late) = 90%.
  const widget = page.getByTestId('todo-completion');
  await expect(widget).toContainText(/(^|[^\d])90%/);
  await expect(widget).toHaveAttribute('data-meets-target', 'true');

  // Switch team through the header switcher.
  await page.getByTestId('team-switcher').selectOption({ label: 'Sales' });
  await expect(page).toHaveURL(/\/teams\/team_sales$/);
  // Sales: nothing was due in the week of Nov 2 -> null rate, not 0%.
  await expect(page.getByTestId('todo-completion')).toContainText('No To-Dos due');
  await expect(page.getByTestId('todo-completion')).not.toContainText('%');
});

test('E2E-18 mark a To-Do done and undo; both states survive a reload', async ({ page }) => {
  await loginAs(page, 'u2');
  await gotoTeam(page, 'team_lead');
  const row = page.getByTestId('todo-row-t31'); // due Nov 10, overdue
  const done = page.getByRole('checkbox', { name: 'Done: Send portal beta invites' });
  await expect(done).not.toBeChecked();
  await expect(row.getByTestId('overdue-badge')).toBeVisible();
  await expect(row).not.toContainText('Nov 11');

  // Done: flag gone, done time shown (server now, Nov 11 local).
  await done.check();
  await expect(done).toBeChecked();
  await expect(row.getByTestId('overdue-badge')).toHaveCount(0);
  await expect(row).toContainText('Nov 11');

  await page.reload();
  await expect(done).toBeChecked();
  await expect(row.getByTestId('overdue-badge')).toHaveCount(0);
  await expect(row).toContainText('Nov 11');

  // Undo: flag returns, done time cleared.
  await done.uncheck();
  await expect(done).not.toBeChecked();
  await expect(row.getByTestId('overdue-badge')).toBeVisible();
  await expect(row).not.toContainText('Nov 11');

  await page.reload();
  await expect(done).not.toBeChecked();
  await expect(row.getByTestId('overdue-badge')).toBeVisible();
  await expect(row).not.toContainText('Nov 11');
});

test('E2E-19 Rocks are read-only with computed status and progress', async ({ page }) => {
  await loginAs(page, 'u2');
  await gotoTeam(page, 'team_lead');
  const rocks = page.getByTestId('rocks-list');

  // Current quarter (2026-Q4), Leadership only, sorted by id.
  const expected = [
    { id: 'r1', status: 'On track', dataStatus: 'on_track', progress: '33%' }, // 1/3, ms2 due today
    { id: 'r2', status: 'Off track', dataStatus: 'off_track', progress: '13%' }, // ms5 past due; 1/8 = 12.5 -> 13
    { id: 'r3', status: 'Complete', dataStatus: 'complete', progress: '100%' }, // complete, no milestones
    { id: 'r4', status: 'Off track', dataStatus: 'off_track', progress: '0%' }, // seeded off track
    { id: 'r5', status: 'On track', dataStatus: 'on_track', progress: '0%' }, // no milestones
  ];
  const rows = rocks.getByTestId(/^rock-row-/);
  await expect(rows).toHaveCount(expected.length);
  for (const [i, r] of expected.entries()) {
    const row = rocks.getByTestId(`rock-row-${r.id}`);
    await expect(rows.nth(i)).toHaveAttribute('data-testid', `rock-row-${r.id}`);
    await expect(row.getByText(r.status, { exact: true }), `${r.id} status text`).toBeVisible();
    // contracts.md: the row shows the status text "with data-status". Whether the attribute
    // sits on the row or on the status element is not pinned, so accept either.
    await expect
      .poll(
        () =>
          row.evaluate(
            (el, ds) => el.getAttribute('data-status') === ds || el.querySelector(`[data-status="${ds}"]`) !== null,
            r.dataStatus,
          ),
        { message: `${r.id} data-status=${r.dataStatus}` },
      )
      .toBe(true);
    await expect(row, `${r.id} progress`).toContainText(new RegExp(`(^|[^\\d.])${r.progress}`));
  }
  await expect(rocks.getByTestId('rock-row-r6')).toHaveCount(0); // Sales
  await expect(rocks.getByTestId('rock-row-r7')).toHaveCount(0); // Ops

  // Expanding r2 lists its 8 Milestones; ms5 "Shortlist of 5" is due Nov 10 and not done.
  await expect(page.getByTestId(/^milestone-/)).toHaveCount(0);
  await rocks.getByTestId('rock-row-r2').getByRole('button', { name: 'Show milestones' }).click();
  await expect(page.getByTestId(/^milestone-/)).toHaveCount(8);
  const ms5 = page.getByTestId('milestone-ms5');
  await expect(ms5).toContainText('Shortlist of 5');
  await expect(ms5).toContainText('Nov 10');
  await expect(ms5.getByRole('checkbox', { checked: true })).toHaveCount(0);
  await expect(page.getByTestId('milestone-ms4')).toContainText('Job description approved');

  // No edit controls on Rocks or Milestones.
  await expect(rocks.getByRole('textbox')).toHaveCount(0);
  await expect(rocks.getByRole('combobox')).toHaveCount(0);
  await expect(rocks.getByRole('spinbutton')).toHaveCount(0);
  const checkboxes = rocks.getByRole('checkbox');
  for (let i = 0; i < (await checkboxes.count()); i++) {
    await expect(checkboxes.nth(i)).toBeDisabled();
  }
  // The only buttons are the expand/collapse toggles.
  const buttons = rocks.getByRole('button');
  for (let i = 0; i < (await buttons.count()); i++) {
    await expect(buttons.nth(i)).toHaveAccessibleName(/milestones/i);
  }
});

test('E2E-34 open To-Dos come first; undoing a completion from a closed week asks first', async ({ page }) => {
  await loginAs(page, 'u2');
  await gotoTeam(page, 'team_lead');
  const rows = page.getByTestId('todos-list').getByTestId(/^todo-row-/);

  // Every open To-Do (t12 and t31 overdue, t30 due today, t32) is listed before any done one. Read the
  // order as one snapshot, retried until the list has loaded (like expectRowOrder).
  const open = ['t12', 't30', 't31', 't32'];
  await expect
    .poll(async () => {
      const ids = await rows.evaluateAll((els) => els.map((el) => el.getAttribute('data-testid')?.slice(9)));
      return ids.length > open.length ? ids.slice(0, open.length).sort() : null;
    })
    .toEqual(open);

  // t23 "Update cash forecast": due Nov 5, done on time, counted in the closed week of Nov 2 (90%).
  const widget = page.getByTestId('todo-completion');
  const done = page.getByRole('checkbox', { name: 'Done: Update cash forecast' });
  await done.click();
  const dialog = page.getByRole('dialog');
  await expect(dialog).toContainText('Undo a past completion?');
  await dialog.getByRole('button', { name: 'Keep it done' }).click();
  await expect(dialog).toBeHidden();
  await expect(done).toBeChecked();
  await expect(widget).toContainText(/(^|[^\d])90%/);

  await done.click();
  await dialog.getByTestId('confirm-undo-todo').click();
  await expect(done).not.toBeChecked();
  await expect(widget).toContainText(/(^|[^\d])80%/);

  // A current-week To-Do (t31, due Nov 10) toggles without a prompt.
  const current = page.getByRole('checkbox', { name: 'Done: Send portal beta invites' });
  await current.click();
  await expect(current).toBeChecked();
  await current.click();
  await expect(current).not.toBeChecked();
  await expect(page.getByRole('dialog')).toHaveCount(0);
});
