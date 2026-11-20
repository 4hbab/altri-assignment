#!/usr/bin/env python3
"""Independent oracle for the rules report (brief section 2.6, README report format).

This is NOT the app's implementation. It is a deliberately small, separate
re-implementation that reads seed.json directly, so the app's rules report
(computed from Postgres) can be diffed against it at any APP_NOW. If the two
disagree, one of them is wrong: investigate, don't just update the fixture.

Interpretations encoded here are listed in docs/requirements.md ("INT-*").
"As of now" semantics (INT-2): a record whose timestamp is after APP_NOW is
treated as not having happened yet (not created / not done / not solved /
meeting not ended).

Usage:
    python3 tests/oracle/expected_report.py [--seed seed.json] [--now 2026-11-11T15:00:00Z]
"""
from __future__ import annotations

import argparse
import json
from datetime import date, datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SEED = REPO_ROOT / "seed.json"
WEEKS_SHOWN = 13
TODO_TARGET = Decimal("0.9")


def parse_ts(ts: str) -> datetime:
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(timezone.utc)


def fmt_ts(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def half_up(value: Decimal, places: str) -> Decimal:
    return value.quantize(Decimal(places), rounding=ROUND_HALF_UP)


def percent(num: int, den: int) -> int:
    return int(half_up(Decimal(num) * 100 / Decimal(den), "1"))


class Oracle:
    def __init__(self, seed: dict, now: datetime):
        self.seed = seed
        self.now = now
        self.tz = ZoneInfo(seed["company"]["timezone"])
        self.today = now.astimezone(self.tz).date()
        self.current_week = self.week_of(self.today)

    # ---- time helpers -------------------------------------------------
    def local_date(self, ts: str) -> date:
        return parse_ts(ts).astimezone(self.tz).date()

    @staticmethod
    def week_of(d: date) -> date:
        return d - timedelta(days=d.weekday())

    def happened(self, ts: str | None) -> bool:
        """True if the timestamp exists and is not after APP_NOW (INT-2)."""
        return ts is not None and parse_ts(ts) <= self.now

    def quarter_of(self, d: date) -> str:
        return f"{d.year}-Q{(d.month - 1) // 3 + 1}"

    # ---- rules --------------------------------------------------------
    def score(self, measurable_id: str, week: date):
        for s in self.seed["scores"]:
            if s["measurable_id"] == measurable_id and s["week_start"] == week.isoformat():
                return Decimal(str(s["value"]))
        return None

    def measurable_status(self, m: dict, week: date, current_week: date) -> str:
        value = self.score(m["id"], week)
        if value is None:
            return "pending" if week >= current_week else "off_track"
        g = m["goal"]
        d = lambda k: Decimal(str(g[k]))  # noqa: E731
        ok = {
            "at_least": lambda: value >= d("value"),
            "at_most": lambda: value <= d("value"),
            "between": lambda: d("min") <= value <= d("max"),
            "exactly": lambda: value == d("value"),
        }[g["type"]]()
        return "on_track" if ok else "off_track"

    def todos(self, team_id: str) -> list[dict]:
        return [t for t in self.seed["todos"] if t["team_id"] == team_id and self.happened(t["created_at"])]

    def is_done(self, todo: dict) -> bool:
        return self.happened(todo["done_at"])

    def todo_completion(self, team_id: str, week: date):
        week_end = week + timedelta(days=6)
        due = [t for t in self.todos(team_id) if week <= date.fromisoformat(t["due_date"]) <= week_end]
        if not due:
            return None
        done = [t for t in due if self.is_done(t) and self.local_date(t["done_at"]) <= week_end]
        return {
            "due": len(due),
            "done": len(done),
            "rate_percent": percent(len(done), len(due)),
            "meets_target": Decimal(len(done)) / Decimal(len(due)) >= TODO_TARGET,
        }

    def overdue_todos(self, team_id: str) -> list[str]:
        return sorted(
            t["id"] for t in self.todos(team_id)
            if not self.is_done(t) and date.fromisoformat(t["due_date"]) < self.today
        )

    def rock(self, rock: dict) -> dict:
        milestones = [m for m in self.seed["milestones"] if m["rock_id"] == rock["id"]]
        if rock["status"] == "complete":
            status = "complete"
        elif rock["status"] == "off_track" or any(
            not m["done"] and date.fromisoformat(m["due_date"]) < self.today for m in milestones
        ):
            status = "off_track"
        else:
            status = "on_track"
        if milestones:
            progress = percent(sum(1 for m in milestones if m["done"]), len(milestones))
        else:
            progress = 100 if status == "complete" else 0
        return {"status": status, "progress_percent": progress}

    def issues(self, team_id: str) -> list[dict]:
        return [i for i in self.seed["issues"] if i["team_id"] == team_id and self.happened(i["created_at"])]

    def issue_order(self, team_id: str) -> list[str]:
        unsolved = [i for i in self.issues(team_id) if not self.happened(i["solved_at"])]
        # priority 5..1, no priority last; oldest first; id as final tie-break (INT-7)
        unsolved.sort(key=lambda i: (-(i["priority"] or 0), parse_ts(i["created_at"]), i["id"]))
        return [i["id"] for i in unsolved]

    def meeting_summary(self, mt: dict, measurables: list[dict]) -> dict:
        start, end = parse_ts(mt["started_at"]), parse_ts(mt["ended_at"])
        meeting_week = self.week_of(start.astimezone(self.tz).date())
        scorecard_week = meeting_week - timedelta(weeks=1)
        ratings = [Decimal(r["rating"]) for r in mt["ratings"]]
        rating = float(half_up(sum(ratings) / len(ratings), "0.1")) if ratings else None
        team = mt["team_id"]
        return {
            "scorecard_week": scorecard_week.isoformat(),
            "measurable_status": {
                m["id"]: self.measurable_status(m, scorecard_week, meeting_week) for m in measurables
            },
            "issues_solved": sorted(
                i["id"] for i in self.issues(team)
                if i["solved_at"] and start <= parse_ts(i["solved_at"]) <= end
            ),
            "todos_created": sorted(
                t["id"] for t in self.todos(team) if start <= parse_ts(t["created_at"]) <= end
            ),
            "attendee_ids": sorted(mt["attendee_ids"]),
            "rating": rating,
        }

    # ---- report -------------------------------------------------------
    def report(self) -> dict:
        weeks = [self.current_week - timedelta(weeks=i) for i in range(WEEKS_SHOWN - 1, -1, -1)]
        quarter = self.quarter_of(self.today)
        out = {"now": fmt_ts(self.now), "teams": {}}
        for team in self.seed["teams"]:
            tid = team["id"]
            measurables = [m for m in self.seed["measurables"] if m["team_id"] == tid]
            out["teams"][tid] = {
                "measurable_status": {
                    m["id"]: {w.isoformat(): self.measurable_status(m, w, self.current_week) for w in weeks}
                    for m in measurables
                },
                "todo_completion": {w.isoformat(): self.todo_completion(tid, w) for w in weeks},
                "overdue_todos": self.overdue_todos(tid),
                "rocks": {
                    r["id"]: self.rock(r) for r in self.seed["rocks"]
                    if r["team_id"] == tid and r["quarter"] == quarter
                },
                "issue_order": self.issue_order(tid),
                "meetings": {
                    mt["id"]: self.meeting_summary(mt, measurables)
                    for mt in self.seed["meetings"]
                    if mt["team_id"] == tid and self.happened(mt["ended_at"])
                },
            }
        return out


def compute(seed: dict, now: datetime | None = None) -> dict:
    return Oracle(seed, now or parse_ts(seed["meta"]["now"])).report()


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--seed", type=Path, default=DEFAULT_SEED)
    p.add_argument("--now", help="ISO 8601 UTC instant; defaults to seed meta.now")
    args = p.parse_args()
    seed = json.loads(args.seed.read_text())
    print(json.dumps(compute(seed, parse_ts(args.now) if args.now else None), indent=2))


if __name__ == "__main__":
    main()
