/**
 * E. Failure artifact. E2E-99 (TEST-5), tagged @artifact and excluded from the default run.
 *
 * A copy of E2E-22 that deliberately asserts the WRONG section after the first advance
 * (Conclude instead of IDS), so it fails and Playwright retains a trace.zip. Produce it with
 *   cd e2e && E2E_ARTIFACT=1 npx --no-install playwright test --grep @artifact
 * and commit test-results/<test dir>/trace.zip to docs/verification/artifacts/.
 * This spec is expected to FAIL; it is never part of the green gate.
 */
import { SYNC, expect, test } from '../fixtures';

test(
  'E2E-99 deliberate failure: asserts the wrong section after the facilitator advances',
  { tag: '@artifact' },
  async ({ meetingPair }) => {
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
      await expect(join.or(ownChip).first()).toBeVisible();
      if (await join.isVisible()) await join.click();
      await expect(ownChip).toBeVisible();
      await expect(follower.getByTestId('agenda-item-scorecard')).toHaveAttribute('aria-current', 'step');
    });

    await test.step('follower has no facilitator controls', async () => {
      await expect(follower.getByTestId('advance-section')).toHaveCount(0);
      await expect(follower.getByTestId('end-meeting')).toHaveCount(0);
    });

    await test.step('facilitator advances; DELIBERATELY WRONG expectation (Conclude instead of IDS)', async () => {
      await facilitator.getByTestId('advance-section').click();
      // The correct expectation is agenda-item-ids (see E2E-22). This one must fail.
      await expect(follower.getByTestId('agenda-item-conclude')).toHaveAttribute('aria-current', 'step', {
        timeout: SYNC,
      });
    });
  },
);
