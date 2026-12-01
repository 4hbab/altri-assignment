# Playwright E2E spec list

This is the full list of end-to-end specs, written so each one can be implemented and checked mechanically.
- Every spec states its users, preconditions, steps and **exact expected values from the seed**.
- Test titles must start with the spec ID (e.g. `test('E2E-22 facilitator advances, follower follows', …)`).
- Requirement IDs refer to [`../requirements.md`](../requirements.md).

**Status:** all E2E-01..34 (incl. 12b, 14b, 25b, 26b) ✅ passing in `scripts/verify.sh --strict` (40 specs); E2E-35 and E2E-35b (BONUS-2) ✅ passing locally (full Playwright run on the local non-Docker stack, 42 specs in all; only the known environmental E2E-30 failure there); E2E-99 ✅ fails by design, trace committed in `docs/verification/artifacts/`.

**Priorities:**
- **P0**: required by the brief. The brief requires exactly one spec: **E2E-22**.
- **P1**: the core journey. These carry the 15% usability and 20% real-time weighting.
- **P2**: extra confidence. Do these after P0/P1 are green.

## Harness rules (apply to every spec)

| Topic | Rule |
|---|---|
| Location | `e2e/` (Playwright + TypeScript, installed in `e2e/package.json`). Run with `cd e2e && npx --no-install playwright test`; `scripts/verify.sh e2e` runs the same. |
| Target | The **test stack**: `docker-compose.yml` + `docker-compose.test.yml` (sets `APP_ENV=test`, its own project name, ports and volume), which `scripts/verify.sh` starts and tears down. The default `docker compose up` stack never sets `APP_ENV=test`. `baseURL` comes from env. |
| Fresh data | `beforeEach`: `POST /api/__test__/reset` restores the seed **and** pins the clock to `2026-11-11T15:00:00Z`. Available only when `APP_ENV=test`; API-24 proves it's off otherwise. Workers = 1, because the database is shared. |
| Clock | The server clock moves forward from the pinned instant in real time (INT-4; the anchor is a DB row shared by every API process). Specs that need minutes to pass call `POST /api/__test__/clock/advance {seconds}`, which also **broadcasts a time-sync** so open clients recompute their server-time offset. Never `waitForTimeout` for long periods. |
| Two browsers | A `meetingPair` fixture creates **two separate `BrowserContext`s** (separate cookies and storage, so they act as separate people), each logged in as a different user. E2E-30 adds a third. |
| Sign in | `loginAs(page, userId)` uses the seeded user switcher UI (not a cookie shortcut), except in setup-only steps. |
| Sync budget | Cross-browser assertions use `expect(...).toHaveText(..., { timeout: 1_500 })`: "about a second" plus render slack. Do not raise this to make a test pass. |
| Selectors | `getByRole` / `getByLabel` first. Use the `data-testid` values below for grid cells and meeting widgets. |
| Artifacts | `trace: 'retain-on-failure'`, `screenshot: 'only-on-failure'`. E2E-99 produces the committed failure artifact (TEST-5). |

### `data-testid` contract (frontend must render these)

| testid | Element |
|---|---|
| `team-switcher` | Header team switcher |
| `score-cell-{measurableId}-{weekStart}` | Scorecard cell. Carries `data-status="on_track|off_track|pending"`. |
| `make-issue-{measurableId}-{weekStart}` | Make it an Issue action on that cell |
| `issue-row-{issueId}` / `todo-row-{todoId}` / `rock-row-{rockId}` | List rows. New items are found by title within the list. |
| `issues-list`, `solved-issues-list`, `todos-list`, `rocks-list` | Section containers |
| `todo-completion` | Last closed week's completion rate widget |
| `agenda-item-{scorecard|ids|conclude}` | Agenda entries. The current one has `aria-current="step"`. |
| `section-timer` | Timer text, `mm:ss`. Over time shows `+mm:ss` and `data-over-time="true"`. Also carries `data-elapsed-ms` (server-derived elapsed at last render) so specs can compare timers numerically. |
| `connection-status` | Real-time connection indicator on the team page and the meeting page: `data-state="connected|reconnecting|disconnected"` |
| `attendee-{userId}` | Attendee chip |
| `advance-section`, `end-meeting`, `confirm-end-meeting`, `start-meeting`, `join-meeting`, `toggle-last-summary` | Meeting controls (End opens a confirmation dialog) |
| `measurable-goal-{id}` | Goal text: "≥ 10", "≤ 3", "2–4", "= 1" |
| `overdue-badge` | "Overdue" marker in a To-Do row |
| `milestone-{id}` | Milestone row under an expanded Rock |
| `rating-input`, `meeting-rating` | The user's own rating control; the average display |
| `meeting-summary` | End-of-meeting summary container, with `summary-scorecard-week`, `summary-measurable-{id}` (`data-status`), `summary-issue-{id}`, `summary-todo`, `summary-attendee-{userId}`, `summary-rating` |

---

## A. Access and navigation

**E2E-01 · Sign in with the user switcher** · P1 · AUTH-1
- Steps: open `/` → choose **Blake Brooks (u2)**.
- Expect: lands on a team page. The header shows Blake's name.

**E2E-02 · Team switcher lists only the user's teams** · P1 · AUTH-2
- As u2: the switcher lists exactly **Leadership, Sales**.
- As u1 (Admin): it lists **Leadership, Operations, Sales** (sorted by name, as `GET /api/teams`).
- As u5: it lists **Leadership** only.

**E2E-03 · Guessed team URL is refused** · P1 · AUTH-3
- As u6 (Sales), navigate directly to `/teams/team_lead`.
- Expect: an error page (not found / no access). No Leadership data appears anywhere: no "New deals closed", no i1–i7 titles.

**E2E-04 · Observer sees everything read-only** · P1 · AUTH-4
- As u5 on Leadership, all four sections render.
- Expect none of these:
  - an editable score input;
  - a create-issue form;
  - priority, solve or add-To-Do controls;
  - a done checkbox;
  - an enabled Make it an Issue action.
- Server-side enforcement is proven by API-02, not here.

## B. Team page: Scorecard

**E2E-05 · Scorecard grid and statuses** · P1 · SC-1, RULE-1
- As u2 on Leadership.
- Expect 5 Measurable rows (m1–m5) × 13 week columns, **Aug 17 … Nov 9**. Each row shows owner, goal and unit.
- Layout, checked by geometry (`toBeInViewport` ignores sticky overlap). At 1280 px the grid fits without horizontal scrolling and the Aug 17 cells start right of the Goal column. At 1024 px the grid opens scrolled right (`scrollLeft > 0`) and every Goal stays right of the pinned Measurable column and uncovered (`elementFromPoint` at its text lands in the Goal cell).

| Cell | Score | `data-status` | Why |
|---|---|---|---|
| m1 / 2026-11-02 | 8 | off_track | below 10 |
| m2 / 2026-11-02 | 3.0 | on_track | boundary of at most 3 |
| m3 / 2026-10-19 | 2.0 | on_track | lower boundary of between |
| m5 / 2026-10-19 | (empty) | off_track | closed week, no score |
| m5 / 2026-11-09 | 520 | on_track | current week, scored |
| m1 / 2026-11-09 | (empty) | pending | current week, no score |

**E2E-06 · Edit a score inline** · P1 · SC-2
- As u2: set m1 / 2026-11-09 to **12** and save.
- Expect: the cell shows 12 and turns on_track. After a reload it is still 12 and on_track.
- Then set it to **9**: it turns off_track.

**E2E-07 · Score edit reaches another browser** · P2 · SC-2, MT-6
- Two contexts (u2, u3), both on the Leadership page.
- u2 sets m2 / 2026-11-09 = 4.
- Expect: u3's cell shows 4 and off_track within 1.5 s, without a reload.

**E2E-08 · Make it an Issue creates a linked Issue** · P1 · SC-3
- As u6 on Sales: on cell m6 / 2026-11-02 (46, off track) choose Make it an Issue.
- Expect: a new Issue **"Qualified leads, week of Nov 2"** appears in the Issues list. Owner Finley Ford, source "Qualified leads · week of Nov 2", no priority, so it is listed last after i8.

**E2E-09 · Make it an Issue returns the existing Issue** · P1 · SC-3, RULE-8
- As u3 on Leadership: Make it an Issue on m1 / 2026-11-02.
- Expect: no new row. The UI highlights or opens existing **i5 "New deals closed, week of Nov 2"**, whose owner stays Blake Brooks. The Issues count is unchanged (5 unsolved).
- On-track cells (e.g. m2 / 2026-11-02) and pending cells offer no Make it an Issue action.

**E2E-10 · Simultaneous Make it an Issue from two browsers** · P2 · RULE-8
- Two contexts (u2, u3) on Leadership. Both click Make it an Issue on **m3 / 2026-11-02** (4.5, off track) at the same moment using `Promise.all`.
- Expect: both browsers end up showing the **same single** Issue "Avg first response, week of Nov 2". The unsolved count goes from 5 to 6, not 7. API-03 is the authoritative concurrency test; this spec only checks the UI.

**E2E-35 · A score saved from a stale view is refused, not overwritten** · P2 · BONUS-2, SC-2, INT-21
- Two contexts (u3, u2) on Leadership. Both open the editor of **m1 / 2026-11-09** (empty, pending) before either saves.
- u3 saves **12**: u3's cell shows 12, on_track.
- u2's editor is still open on the empty value he saw; he saves **9**.
- Expect: u2 sees a `role="alert"` with the server's message "Someone else changed this score (it is now 12)…"; u2's cell shows **12**, on_track (not 9) within 1.5 s; after a reload both browsers show 12.
- Then u2 saves 9 from the current view: it is accepted (off_track) and no conflict alert remains.
- API-55 is the authoritative concurrency test; this spec checks what the user sees.

**E2E-35b · A priority changed from a stale view is refused** · P2 · BONUS-2, IS-4, INT-21
- Two contexts (u3, u2) on Leadership; i3 shows priority 3 in both. u2's refetches of the unsolved list are held (`page.route`) so his view stays stale deterministically; the real-time `invalidate` still arrives and its refetch is parked.
- u3 sets **i3** to **5**. Once u2's refetch is parked, u2's select still shows 3; the hold is lifted and u2 selects **1**.
- Expect: u2 sees `role="alert"` "Someone else changed this Issue's priority (it now has priority 5); your change was not saved"; u2's i3 select shows **5** within 1.5 s; after a reload it is still 5.

## C. Team page: Issues, To-Dos, Rocks

**E2E-11 · Issue order and fields** · P1 · IS-1, RULE-6
- As u2 on Leadership. The unsolved list order is exactly **i2, i1, i5, i3, i4**.
- Rows show title, owner, priority (i2 = 5, i5 = 4, i3 = 3, i4 = none) and created time.
- i5 shows source "New deals closed · week of Nov 2". i1 shows no source.

**E2E-12 · Create an Issue** · P1 · IS-3, AUTH-5
- As u4: submit with an empty title → a validation message appears and nothing is created.
- Then create "Warehouse Wi-Fi drops" with no priority.
- Expect: it appears **last**, owner Dana Diaz.

**E2E-13 · Set priority reorders the list** · P1 · IS-4, RULE-6
- As u2: set **i4** priority to **5**.
- Expect: order becomes **i4, i2, i1, i5, i3**. Within priority 5, i4 (created Sep 1) is the oldest.

**E2E-14 · Solve requires a note; the solved view shows it** · P1 · IS-2, IS-5
- As u3: try to solve i1 with an empty note → blocked with a validation message.
- Solve it with the note "Recruiter engaged".
- Expect: i1 leaves the unsolved list. The solved view shows i1 with the note and a solved time, alongside seeded i6 and i7 with their notes.

**E2E-15 · Add a To-Do from an Issue** · P1 · IS-6
- As u2 on i3: open Add To-Do.
- Expect the owner options to be exactly **Avery Admin, Blake Brooks, Casey Cho, Dana Diaz**. Ellis Evans (Observer) is not offered.
- Create "Draft weekend rota" owned by u4.
- Expect: the To-Dos list shows it with due **Nov 18, 2026**, owner Dana Diaz, and source "Support coverage on weekends".
- As u6 on Sales (INT-6): the owner options are exactly **Avery Admin, Blake Brooks, Finley Ford**. Gray Green (Observer) is not offered; Avery is offered because Admins can own in every team.

**E2E-16 · Overdue flags** · P1 · TD-1, RULE-3
- As u2 on Leadership.
- Expect: **t12** (due Nov 1) and **t31** (due Nov 10) are flagged overdue. **t30** (due today, Nov 11) and t32 are **not** flagged.
- Expect: t30 shows source "Payroll runs, week of Oct 26".

**E2E-17 · Last closed week's completion rate** · P1 · TD-2, RULE-2
- As u2 on Leadership. The completion widget reads **90%** (9/10, week of Nov 2) and shows the target as met.
- On Sales the widget shows "no To-Dos due" (null), not 0%.

**E2E-18 · Mark done and undo** · P1 · TD-3
- As u2: mark t31 done.
- Expect: the overdue flag is gone and a done time is shown.
- Undo: the flag returns and the done time is cleared. Both states survive a reload.

**E2E-19 · Rocks are read-only with computed status and progress** · P1 · RK-1, RULE-4/5
- As u2 on Leadership.

| Rock | Status | Progress |
|---|---|---|
| r1 | On track | 33% |
| r2 | **Off track** | **13%** |
| r3 | Complete | 100% |
| r4 | Off track | 0% |
| r5 | On track | 0% |

- Expanding r2 lists 8 Milestones. "Shortlist of 5" is due Nov 10 and shown not done.
- No edit controls exist on Rocks or Milestones.

**E2E-34 · Open To-Dos first; undoing a past completion asks first** · P1 · TD-1, TD-3, RULE-2
- As u2 on Leadership. The open To-Dos (t12, t30, t31, t32) are listed before every done one.
- Unchecking t23 (due Nov 5, done on time, week of Nov 2 is closed) opens "Undo a past completion?". "Keep it done" leaves it done and the rate at 90%; "Undo" clears it and the rate drops to 80%.
- t31 (due Nov 10, current week) toggles without a prompt.

## D. Level 10 Meeting

Unless stated otherwise:
- **Facilitator (F)** = u3 Casey Cho, in context A.
- **Follower (B)** = u2 Blake Brooks, in context B.
- Team = Leadership.

**E2E-20 · Start a meeting** · P1 · MT-1, MT-2
- F opens the meeting page and clicks Start.
- Expect: the agenda lists **Scorecard 5 min, IDS 60 min, Conclude 10 min**. Scorecard is current and the timer counts up from 00:00. F sees `advance-section` and `end-meeting`. F is listed as an attendee and marked facilitator.

**E2E-21 · Second browser joins** · P1 · MT-3, MT-6
- After E2E-20 setup, B opens the meeting page.
- Expect: B sees the same current section (Scorecard). The timers' `data-elapsed-ms` in A and B differ by at most 2 s (read both, then compare; text reads can straddle a tick). Both browsers list attendees **u3 and u2** within 1.5 s.

**E2E-22 · ⭐ Facilitator advances the agenda; the second browser follows** · **P0** · TEST-3, MT-4, MT-6
- Setup: F starts; B joins.
- B does **not** see `advance-section` or `end-meeting`.
- F advances → **within 1.5 s** B's `agenda-item-ids` has `aria-current="step"` and B's timer restarts near 00:00.
- F advances again → B shows **Conclude** within 1.5 s.
- F ends → both browsers show `meeting-summary` within 1.5 s.

**E2E-23 · Only one active meeting per team** · P2 · MT-2, INT-11
- While F's meeting is active, B (a Team Member) opens the meeting page.
- Expect: B is offered **Join** (or auto-joins), not a second Start. After joining, B is in F's meeting, not a new one.

**E2E-24 · Observer in the meeting** · P1 · MT-3, AUTH-4
- u5 joins F's meeting in context C.
- Expect: u5 sees the current section and timer and is listed as an attendee. u5 has no advance or end controls and no Scorecard or Issue edit controls. In Conclude, u5 has **no rating input**.

**E2E-25 · Scorecard section in the meeting, with Make it an Issue** · P1 · MT-10, MT-6
- In the Scorecard section, both browsers highlight the **last closed week (Nov 2)**.
- B uses Make it an Issue on m3 / 2026-11-02.
- F advances to IDS.
- Expect: F's Issues list contains "Avg first response, week of Nov 2", visible in both browsers within 1.5 s.

**E2E-26 · IDS: solve and add a To-Do, visible to everyone** · P1 · MT-10, MT-6
- In IDS, B first adds the To-Do "Exec call with account" (owner u2) on **i2**, then solves i2 with a note. (Adding first keeps the control on the unsolved row; adding to a solved Issue is covered by API tests.)
- Expect: within 1.5 s, i2 disappears from F's unsolved list and the new To-Do appears in F's view.
- In Conclude, both browsers list "Exec call with account" under the new To-Dos.

**E2E-27 · Timer overrun shows over time and does not advance** · P1 · MT-5
- In Scorecard, call `clock/advance` with 360 s.
- Expect: within 1.5 s (the advance broadcasts a time-sync) both timers show `+01:xx`, with `data-over-time="true"`. The current section is still **Scorecard** in both browsers until F advances.

**E2E-28 · Follower refresh mid-meeting** · P1 · MT-7
- F advances to IDS; advance the clock by 120 s.
- B reloads the page.
- Expect: B lands back in IDS with the timer in the window **[02:00, 02:15]** (real time passes while reloading and hydrating), and the attendee list is intact.

**E2E-29 · Facilitator refresh keeps control** · P1 · MT-7
- F reloads mid-IDS.
- Expect: F still has `advance-section` and `end-meeting`, and the section is unchanged. F can advance, and B follows within 1.5 s.

**E2E-30 · Reconnect after going offline, and late join** · P2 · MT-7
- B goes offline (`context.setOffline(true)`; if the open WebSocket survives that in Chromium, the spec also closes it via a test hook, so the test can't pass without a real reconnect).
- Expect: B's `connection-status` leaves `connected` within 5 s.
- F advances to Conclude and rates 8. B comes back online.
- Expect: B's `connection-status` returns to `connected` and B shows Conclude within 3 s of reconnecting.
- Then u4 joins in a new context D.
- Expect: D lands directly in Conclude with a correct timer and sees the average **8.0**.

**E2E-31 · Ratings** · P1 · MT-8, RULE-7
- In Conclude: F rates 8, B rates 9.
- Expect: both browsers show an average of **8.5** within 1.5 s.
- B changes the rating to 10 → the average shows **9.0**.
- In IDS (before Conclude), no rating input is shown.

**E2E-32 · Summary at the end** · P1 · MT-9
- Run E2E-25 and E2E-26, then the ratings from E2E-31, then F ends the meeting.
- Expect, in both browsers:
  - scorecard week **Nov 2**, with statuses m1 off_track, m2 on_track, m3 off_track, m4 on_track, m5 off_track;
  - Issues solved = [i2];
  - To-Dos created = ["Exec call with account"];
  - attendees = [u2, u3];
  - rating **9.0**.
- Expect: B can no longer change the rating, and the page offers a way back to the team page.

**E2E-33 · End asks first; the last summary survives a reload** · P1 · MT-4, MT-9
- F clicks `end-meeting`: a dialog asks "End the meeting?". "Keep going" closes it and the meeting stays in Scorecard; B sees no summary.
- F confirms (`confirm-end-meeting`): both browsers show `meeting-summary` within 1.5 s.
- B reloads: "No meeting in progress" with a collapsed "Last meeting"; `toggle-last-summary` opens the same summary (week Nov 2, 2 attendees, no ratings).

## E. Failure artifact

**E2E-99 · Deliberate failure for the trace artifact** · TEST-5 · tagged `@artifact`, excluded from the default run
- A copy of E2E-22 that asserts the wrong section after advancing.
- Run with `npx playwright test --grep @artifact`.
- Commit the resulting `trace.zip` to `docs/verification/artifacts/`, with a one-line note in the README explaining how it was produced.
