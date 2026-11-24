"""Meetings: start, join, advance, rate, end, state and summary (MT-1..MT-10, INT-1, INT-3, INT-10, INT-11;
contracts.md section 4, "Meetings").

Check order (app/api/deps.py): team 404 -> meeting 404 -> role/position 403 -> body 422 -> state 409.

Every invariant is held by the database, never by check-then-write:
- one active meeting per team: the partial unique index `meetings(team_id) WHERE ended_at IS NULL`. Start
  is `INSERT ... ON CONFLICT DO NOTHING`; of concurrent starts, one inserts and the others find the
  winner's row and answer 409 with its id (INT-11, API-16);
- advance is a conditional `UPDATE ... WHERE section = :from_section AND ended_at IS NULL`: a stale,
  replayed or concurrent advance matches no row and gets 409 (API-16b, API-23);
- one attendee row and one rating per (meeting, user): primary keys plus `ON CONFLICT` (API-16c/d);
- join and rating hold the meeting row FOR SHARE and end takes it FOR UPDATE, so a join or rating cannot
  slip in after the end, and `ended_at` is read from the clock only once the lock is held: every record
  linked to the meeting (writes.active_meeting_id) is then inside [started_at, ended_at]. A meeting started
  here has `links_recorded = true`, so "during the meeting" is exactly its linked records (INT-1).

Every change commits, then broadcasts the new state as a `meeting` message (writes.publish_meeting).
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Request
from pydantic import Field
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert

from .. import clock
from ..domain.agenda import NEXT_SECTION, SECTIONS, Section
from ..errors import conflict, forbidden, not_found
from ..models import Meeting, MeetingAttendee, MeetingRating
from ..queries import load_active_meeting_id, load_meeting_detail
from . import meeting_views
from .body import RawBody, json_body, parse_body
from .deps import DB, TeamCtx, get_in_team, require_writer
from .schemas import (
    ActiveMeetingOut,
    LastSummaryOut,
    MeetingStateOut,
    StrictBody,
    SummaryOut,
    error_responses,
)
from .writes import new_id, publish_meeting, record_now

router = APIRouter(prefix="/api/teams/{team_id}", tags=["meetings"])

START_ATTEMPTS = 3  # an active meeting that ends between our INSERT and our SELECT: just try again


class AdvanceIn(StrictBody):
    """The section the facilitator is moving on FROM, so a stale or replayed click is refused (409)."""

    from_section: Section


class RatingIn(StrictBody):
    """MT-8: a whole number 1..10. The rater is the caller; `user_id` / `meeting_id` are refused."""

    rating: Annotated[int, Field(ge=1, le=10)]


def _state(db: DB, team_id: str, meeting_id: str) -> MeetingStateOut:
    state = meeting_views.meeting_state(db, team_id, meeting_id, clock.now(db))
    if state is None:
        raise not_found("Meeting not found")
    return state


def _published(request: Request, db: DB, team_id: str, meeting_id: str) -> MeetingStateOut:
    state = publish_meeting(request.app, db, team_id, meeting_id)
    if state is None:  # the team's reset endpoint (tests only) removed it in between
        raise not_found("Meeting not found")
    return state


def _summary(db: DB, team_id: str, meeting_id: str) -> SummaryOut:
    detail = load_meeting_detail(db.connection(), team_id, meeting_id)
    if detail is None:
        raise not_found("Meeting not found")
    if detail.ended_at is None:
        raise conflict("The summary is available once the meeting has ended")
    return meeting_views.summary_from_detail(db, detail, clock.now(db))


@router.get("/meetings/active", summary="The team's active meeting", responses=error_responses(401, 404))
def active_meeting(ctx: TeamCtx, db: DB) -> ActiveMeetingOut:
    """`{"meeting": MeetingState}` while the team has an active meeting, else `{"meeting": null}`."""
    return ActiveMeetingOut(meeting=meeting_views.active_meeting(db, ctx.team_id, clock.now(db)))


@router.get(
    "/meetings/last-summary",
    summary="The summary of the team's most recently ended meeting",
    responses=error_responses(401, 404),
)
def last_summary(ctx: TeamCtx, db: DB) -> LastSummaryOut:
    """MT-9: what attendees saw at the end, still reachable after a refresh or by a late arrival.
    `{"summary": Summary}` for the meeting that ended last (by now), else `{"summary": null}`."""
    now = clock.now(db)
    meeting_id = db.execute(
        select(Meeting.id)
        .where(Meeting.team_id == ctx.team_id, Meeting.ended_at.is_not(None), Meeting.ended_at <= now)
        .order_by(Meeting.ended_at.desc(), Meeting.id.desc())
        .limit(1)
    ).scalar_one_or_none()
    return LastSummaryOut(summary=None if meeting_id is None else _summary(db, ctx.team_id, meeting_id))


@router.post(
    "/meetings",
    status_code=201,
    summary="Start a meeting",
    responses=error_responses(401, 403, 404, 409, 415),
)
def start_meeting(request: Request, ctx: TeamCtx, db: DB) -> MeetingStateOut:
    """MT-2: an Admin or Team Member starts the meeting and becomes its facilitator and first attendee.
    One active meeting per team: if there is one, 409 with `details: {"meeting_id"}` (INT-11), and the
    client joins it instead."""
    require_writer(ctx)
    for _ in range(START_ATTEMPTS):
        now = record_now(db)
        meeting_id = new_id("mt")
        created = db.execute(
            insert(Meeting)
            .values(
                id=meeting_id,
                team_id=ctx.team_id,
                facilitator_id=ctx.user.id,
                started_at=now,
                ended_at=None,
                section=SECTIONS[0],
                section_started_at=now,
                links_recorded=True,  # INT-1: records solved / created in it store its id
            )
            .on_conflict_do_nothing(index_elements=[Meeting.team_id], index_where=Meeting.ended_at.is_(None))
            .returning(Meeting.id)
        ).scalar_one_or_none()
        if created is not None:
            db.execute(
                insert(MeetingAttendee).values(meeting_id=meeting_id, user_id=ctx.user.id, joined_at=now)
            )
            db.commit()
            return _published(request, db, ctx.team_id, meeting_id)
        active = load_active_meeting_id(db.connection(), ctx.team_id)
        db.rollback()
        if active is not None:
            raise conflict("This team already has an active meeting", {"meeting_id": active})
    raise conflict("This team's meeting changed while starting; try again")


@router.post(
    "/meetings/{meeting_id}/join",
    summary="Join a meeting",
    responses=error_responses(401, 404, 409, 415),
)
def join_meeting(request: Request, ctx: TeamCtx, db: DB, meeting_id: str) -> MeetingStateOut:
    """MT-3: anyone who can read the team joins, Observers included. Idempotent. Ended meeting -> 409."""
    meeting = get_in_team(db, Meeting, ctx.team_id, meeting_id, for_share=True)
    if meeting.ended_at is not None:
        db.rollback()
        raise conflict("This meeting has ended")
    joined = db.execute(
        insert(MeetingAttendee)
        .values(meeting_id=meeting.id, user_id=ctx.user.id, joined_at=record_now(db))
        .on_conflict_do_nothing(index_elements=[MeetingAttendee.meeting_id, MeetingAttendee.user_id])
        .returning(MeetingAttendee.user_id)
    ).scalar_one_or_none()
    db.commit()
    if joined is None:  # already an attendee: nothing changed, nothing to broadcast
        return _state(db, ctx.team_id, meeting.id)
    return _published(request, db, ctx.team_id, meeting.id)


@router.post(
    "/meetings/{meeting_id}/advance",
    summary="Move to the next section",
    openapi_extra=json_body(AdvanceIn),
    responses=error_responses(401, 403, 404, 409, 413, 415, 422),
)
def advance_meeting(request: Request, ctx: TeamCtx, db: DB, raw: RawBody, meeting_id: str) -> MeetingStateOut:
    """MT-4: only the facilitator, at any time (an overrun never advances by itself, MT-5). `from_section`
    must be the current section, else 409 (stale or replayed); there is nothing after Conclude (409)."""
    meeting = get_in_team(db, Meeting, ctx.team_id, meeting_id)
    require_writer(ctx)  # defence in depth: start already refuses Observers, so none can be facilitator
    if meeting.facilitator_id != ctx.user.id:
        raise forbidden("Only the facilitator can move the meeting to the next section")
    body = parse_body(AdvanceIn, raw)
    next_section = NEXT_SECTION.get(body.from_section)
    if next_section is None:
        raise conflict("Conclude is the last section; end the meeting instead")
    now = record_now(db)
    moved = db.execute(
        update(Meeting)
        .where(
            Meeting.team_id == ctx.team_id,
            Meeting.id == meeting.id,
            Meeting.ended_at.is_(None),
            Meeting.section == body.from_section,
        )
        # never before the section's own start, so the timer cannot go negative if the test clock moved back
        .values(section=next_section, section_started_at=func.greatest(now, Meeting.section_started_at))
        .returning(Meeting.id)
        .execution_options(synchronize_session=False)
    ).scalar_one_or_none()
    if moved is None:
        db.rollback()
        if meeting.ended_at is not None:
            raise conflict("This meeting has ended")
        raise conflict("The meeting is no longer in that section")
    db.commit()
    return _published(request, db, ctx.team_id, meeting.id)


@router.put(
    "/meetings/{meeting_id}/rating",
    summary="Rate the meeting (Conclude)",
    openapi_extra=json_body(RatingIn),
    responses=error_responses(401, 403, 404, 409, 413, 415, 422),
)
def rate_meeting(request: Request, ctx: TeamCtx, db: DB, raw: RawBody, meeting_id: str) -> MeetingStateOut:
    """MT-8, INT-10: an attending Admin or Team Member rates 1..10 in Conclude while the meeting is
    active, and may change it until the end (one rating per person: the last value is kept)."""
    meeting = get_in_team(db, Meeting, ctx.team_id, meeting_id, for_share=True)
    require_writer(ctx)
    attending = db.execute(
        select(MeetingAttendee.user_id).where(
            MeetingAttendee.meeting_id == meeting.id, MeetingAttendee.user_id == ctx.user.id
        )
    ).first()
    if attending is None:
        raise forbidden("Only attendees can rate the meeting; join it first")
    body = parse_body(RatingIn, raw)
    if meeting.ended_at is not None:
        raise conflict("This meeting has ended")
    if meeting.section != "conclude":
        raise conflict("Ratings open in the Conclude section")
    now = record_now(db)
    stmt = insert(MeetingRating).values(
        meeting_id=meeting.id, user_id=ctx.user.id, rating=body.rating, updated_at=now
    )
    db.execute(
        stmt.on_conflict_do_update(
            index_elements=[MeetingRating.meeting_id, MeetingRating.user_id],
            set_={"rating": stmt.excluded.rating, "updated_at": stmt.excluded.updated_at},
        )
    )
    db.commit()
    return _published(request, db, ctx.team_id, meeting.id)


@router.post(
    "/meetings/{meeting_id}/end",
    summary="End the meeting",
    responses=error_responses(401, 403, 404, 409, 415),
)
def end_meeting(request: Request, ctx: TeamCtx, db: DB, meeting_id: str) -> SummaryOut:
    """MT-4, MT-9: only the facilitator, from any section. Returns the summary. Already ended -> 409."""
    # Lock first, then read the clock: writes linked to this meeting hold it FOR SHARE until they commit,
    # so ended_at is never earlier than any of them (INT-1).
    meeting = get_in_team(db, Meeting, ctx.team_id, meeting_id, for_update=True)
    require_writer(ctx)  # defence in depth, as in advance
    if meeting.facilitator_id != ctx.user.id:
        raise forbidden("Only the facilitator can end the meeting")
    if meeting.ended_at is not None:
        raise conflict("This meeting has already ended")
    ended_at = max(record_now(db), clock.truncate_to_seconds(meeting.started_at))
    db.execute(
        update(Meeting)
        .where(Meeting.team_id == ctx.team_id, Meeting.id == meeting.id, Meeting.ended_at.is_(None))
        .values(ended_at=ended_at)
        .execution_options(synchronize_session=False)
    )
    db.commit()
    _published(request, db, ctx.team_id, meeting.id)
    return _summary(db, ctx.team_id, meeting.id)


@router.get(
    "/meetings/{meeting_id}",
    summary="A meeting's state (active or ended)",
    responses=error_responses(401, 404),
)
def get_meeting(ctx: TeamCtx, db: DB, meeting_id: str) -> MeetingStateOut:
    meeting = get_in_team(db, Meeting, ctx.team_id, meeting_id)
    return _state(db, ctx.team_id, meeting.id)


@router.get(
    "/meetings/{meeting_id}/summary",
    summary="An ended meeting's summary",
    responses=error_responses(401, 404, 409),
)
def get_summary(ctx: TeamCtx, db: DB, meeting_id: str) -> SummaryOut:
    """MT-9: Measurable statuses for the reviewed week (INT-3), Issues solved and To-Dos created during
    the meeting (INT-1), attendees and rating (RULE-7). Any ended meeting, the seeded ones included; an
    active meeting -> 409."""
    meeting = get_in_team(db, Meeting, ctx.team_id, meeting_id)
    return _summary(db, ctx.team_id, meeting.id)
