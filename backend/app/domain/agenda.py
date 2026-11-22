"""MT-1: the Level 10 agenda, its sections and their time limits. Pure data, shared by the meeting API
(app/api/meeting_views.py, app/api/meetings.py), the `section` CHECK constraint (app/models.py) and the
seed (app/seed.py)."""

from __future__ import annotations

from typing import Literal

Section = Literal["scorecard", "ids", "conclude"]

# Section order is the list order; NEXT_SECTION is what `advance` moves to.
AGENDA: tuple[tuple[Section, str, int], ...] = (
    ("scorecard", "Scorecard", 5),
    ("ids", "IDS", 60),
    ("conclude", "Conclude", 10),
)
SECTIONS: tuple[Section, ...] = tuple(s for s, _, _ in AGENDA)
SECTION_LIMIT_SECONDS: dict[str, int] = {s: minutes * 60 for s, _, minutes in AGENDA}
NEXT_SECTION: dict[str, Section] = {a: b for a, b in zip(SECTIONS, SECTIONS[1:], strict=False)}
