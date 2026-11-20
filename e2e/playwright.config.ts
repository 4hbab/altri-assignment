import { defineConfig, devices } from '@playwright/test';

/**
 * Playwright config for the E2E-* specs (docs/verification/e2e-spec-list.md).
 *
 * Targets the TEST stack (docker-compose.yml + docker-compose.test.yml, APP_ENV=test),
 * which scripts/verify.sh starts. The specs reset the database through the test-only
 * API before every test, so they must run serially against one shared stack.
 */
const artifactRun = process.env.E2E_ARTIFACT === '1';

export default defineConfig({
  testDir: './tests',
  testMatch: '**/*.spec.ts',
  // One shared database, reset before every test: never run two tests at once.
  workers: 1,
  fullyParallel: false,
  // Never paper over flakiness with retries; a red spec must be investigated.
  retries: 0,
  forbidOnly: !!process.env.CI,
  // Meeting specs drive up to four browser contexts and several sign-ins.
  timeout: 60_000,
  expect: { timeout: 5_000 },
  // E2E-99 is a deliberate failure that produces the committed trace (TEST-5).
  // It only runs when E2E_ARTIFACT=1 (see README.md).
  grepInvert: artifactRun ? undefined : /@artifact/,
  reporter: process.env.CI ? [['list'], ['html', { open: 'never' }]] : [['list']],
  use: {
    baseURL: process.env.WEB_URL ?? 'http://localhost:3001',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: 'off',
    // Company time zone. A frontend that parses "2026-11-02" with `new Date()` shows
    // "Nov 1" here, so date-label bugs surface instead of hiding behind UTC.
    timezoneId: 'America/Chicago',
    locale: 'en-US',
  },
  projects: [
    {
      name: 'chromium',
      use: { ...devices['Desktop Chrome'], timezoneId: 'America/Chicago', locale: 'en-US' },
    },
  ],
});
