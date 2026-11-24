"""Self-test for the oracle: pins the hand-verified answers and the seed's planted traps.

Run:  python3 tests/oracle/test_oracle.py      (no dependencies)
 or:  pytest tests/oracle                     (if pytest is installed)

Every expectation here was derived by hand from seed.json and the brief
(see docs/requirements.md, "Seed traps"). If one fails after an oracle change,
the oracle is wrong until proven otherwise.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from expected_report import DEFAULT_SEED, compute, parse_ts  # noqa: E402

SEED = json.loads(DEFAULT_SEED.read_text())
FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "expected_rules_report.default.json"


def at(now: str) -> dict:
    return compute(SEED, parse_ts(now))


DEFAULT = at("2026-11-11T15:00:00Z")
LEAD = DEFAULT["teams"]["team_lead"]


def test_matches_committed_fixture():
    assert DEFAULT == json.loads(FIXTURE.read_text())


def test_window_is_13_weeks_aug17_to_nov9():
    weeks = list(LEAD["measurable_status"]["m1"])
    assert len(weeks) == 13 and weeks[0] == "2026-08-17" and weeks[-1] == "2026-11-09"
    assert list(LEAD["todo_completion"]) == weeks


def test_measurable_status_boundaries_and_missing():
    ms = LEAD["measurable_status"]
    assert ms["m2"]["2026-11-02"] == "on_track"     # 3.0 at_most 3.0 -> boundary on track
    assert ms["m3"]["2026-10-19"] == "on_track"     # 2.0 between 2..4 -> lower boundary
    assert ms["m3"]["2026-08-31"] == "on_track"     # 4 between 2..4 -> upper boundary
    assert ms["m3"]["2026-09-07"] == "off_track"    # 4.5 above range
    assert ms["m4"]["2026-09-21"] == "off_track"    # exactly 1, got 2
    assert ms["m5"]["2026-08-31"] == "on_track"     # 500 at_least 500
    assert ms["m5"]["2026-10-19"] == "off_track"    # closed week, no score
    assert ms["m5"]["2026-11-02"] == "off_track"    # last closed week, no score
    assert ms["m5"]["2026-11-09"] == "on_track"     # current week WITH a score is evaluated
    assert ms["m1"]["2026-11-09"] == "pending"      # current week, no score


def test_todo_completion_week_boundaries_and_dst():
    tc = LEAD["todo_completion"]
    # t11 done 2026-11-02T05:30Z = Sun Nov 1 23:30 CST (DST ended Nov 1) -> on time
    assert tc["2026-10-26"] == {"due": 3, "done": 2, "rate_percent": 67, "meets_target": False}
    # t28 done Sun 23:59 local (counts), t29 done Mon 00:01 local (late) -> exactly 90% meets target
    assert tc["2026-11-02"] == {"due": 10, "done": 9, "rate_percent": 90, "meets_target": True}
    assert tc["2026-09-14"] == {"due": 2, "done": 2, "rate_percent": 100, "meets_target": True}
    assert tc["2026-11-09"] == {"due": 3, "done": 0, "rate_percent": 0, "meets_target": False}
    assert tc["2026-10-19"] is None                 # zero due -> no rate


def test_overdue_due_today_is_not_overdue():
    assert LEAD["overdue_todos"] == ["t12", "t31"]  # t30 is due today (Nov 11)


def test_rocks():
    r = LEAD["rocks"]
    assert r["r1"] == {"status": "on_track", "progress_percent": 33}   # ms2 due today: not past due
    assert r["r2"] == {"status": "off_track", "progress_percent": 13}  # ms5 past due; 12.5 -> 13
    assert r["r3"] == {"status": "complete", "progress_percent": 100}  # complete, no milestones
    assert r["r4"] == {"status": "off_track", "progress_percent": 0}   # seeded off track
    assert r["r5"] == {"status": "on_track", "progress_percent": 0}    # no milestones


def test_issue_order_priority_then_age_null_last():
    assert LEAD["issue_order"] == ["i2", "i1", "i5", "i3", "i4"]


def test_meeting_summaries():
    mt1, mt2 = LEAD["meetings"]["mt1"], LEAD["meetings"]["mt2"]
    assert mt1["scorecard_week"] == "2026-10-19" and mt2["scorecard_week"] == "2026-10-26"
    assert mt1["issues_solved"] == ["i7"] and mt1["todos_created"] == ["t20"]
    assert mt2["issues_solved"] == ["i6"] and mt2["todos_created"] == ["t30"]
    assert mt1["rating"] == 8.0
    assert mt2["rating"] == 8.3                     # 33/4 = 8.25 -> half up
    assert mt1["measurable_status"]["m5"] == "off_track"
    assert mt2["measurable_status"]["m4"] == "off_track"


def test_other_dates():
    # 05:59Z on Nov 11 is still Nov 10 in Chicago: ms5 (due Nov 10) not yet past due, t31 not overdue
    before = at("2026-11-11T05:59:00Z")["teams"]["team_lead"]
    assert before["rocks"]["r2"]["status"] == "on_track"
    assert before["overdue_todos"] == ["t12"]
    after = at("2026-11-11T06:00:00Z")["teams"]["team_lead"]
    assert after["rocks"]["r2"]["status"] == "off_track"
    assert after["overdue_todos"] == ["t12", "t31"]
    # next week: Nov 9 becomes closed; unscored Nov 9 cells turn off_track
    nxt = at("2026-11-16T06:00:00Z")["teams"]["team_lead"]
    assert nxt["measurable_status"]["m1"]["2026-11-09"] == "off_track"
    assert list(nxt["measurable_status"]["m1"])[0] == "2026-08-24"
    # earlier date: mt2 hasn't ended yet, so only mt1 is reported
    early = at("2026-11-04T16:00:00Z")["teams"]["team_lead"]
    assert list(early["meetings"]) == ["mt1"]
    # next quarter: the Q4 Rocks are still reported (INT-12), judged at the new today: every
    # unfinished Milestone of r1 and r2 is now past due, r4 is seeded off track, r3 stays complete
    q1 = at("2027-01-04T15:00:00Z")["teams"]["team_lead"]["rocks"]
    assert {k: (v["status"], v["progress_percent"]) for k, v in q1.items()} == {
        "r1": ("off_track", 33), "r2": ("off_track", 13), "r3": ("complete", 100),
        "r4": ("off_track", 0), "r5": ("on_track", 0),
    }


def test_cdt_side_week_boundary():
    # Before DST ends, Monday 00:00 local is 05:00Z (UTC-5). A fixed UTC-6 offset
    # (the offset in force at the seed's now) passes every post-Nov-1 check but fails here.
    sun = at("2026-10-26T04:59:00Z")["teams"]["team_lead"]["measurable_status"]["m1"]
    mon = at("2026-10-26T05:00:00Z")["teams"]["team_lead"]["measurable_status"]["m1"]
    assert list(sun)[-1] == "2026-10-19" and list(mon)[-1] == "2026-10-26"
    assert mon["2026-10-26"] == "off_track"         # current week but scored (9 < 10): evaluated, not pending
    assert at("2026-10-26T05:00:00Z")["teams"]["team_lead"]["measurable_status"]["m5"]["2026-10-19"] == "off_track"


def test_mid_meeting_as_of_now():
    # INT-2 at 2026-11-04T15:50Z: mt2 is running (ends 16:20), i6 was solved at 15:40,
    # t30 was created at 15:45, i5 doesn't exist yet (created Nov 9).
    lead = at("2026-11-04T15:50:00Z")["teams"]["team_lead"]
    assert list(lead["meetings"]) == ["mt1"]
    assert lead["issue_order"] == ["i2", "i1", "i3", "i4"]
    assert lead["overdue_todos"] == ["t12"]



if __name__ == "__main__":
    tests = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"PASS {name}")
        except AssertionError as e:
            failed += 1
            print(f"FAIL {name}: {e!r}")
    print(f"{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
