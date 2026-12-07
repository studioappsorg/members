"""/api/v1/series and /occurrences: live sessions."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Request, Response
from pydantic import Field, model_validator

from .. import access, audit, content, sessions, tenancy
from ..db import now, transaction
from ..deps import Db, MainDb, ReadKey, WriteKey, place_of
from ..errors import ProblemError
from ..ids import new_id
from ..schemas import Medium, Strict
from .content import Title, one
from .settings import general

router = APIRouter(tags=["Live sessions"])
Local = Annotated[str, Field(pattern=r"^\d{4}-(0[1-9]|1[0-2])-\d\dT([01]\d|2[0-3]):[0-5]\d$")]
Link = Annotated[str, Field(max_length=1000, pattern=r"^(https?://\S+)?$")]


class SeriesIn(Strict):
    title: Title
    description: Medium = ""
    starts: Local
    """Where the business is, like 2026-12-09T19:00."""
    minutes: Annotated[int, Field(ge=5, le=1440)] = 60
    repeats: Literal["none", "weekly", "fortnightly", "monthly"] = "none"
    until: Annotated[str, Field(pattern=r"^\d{4}-\d\d-\d\d$")] | None = None
    join_url: Link = ""
    remind_day: bool = True
    remind_hour: bool = True

    @model_validator(mode="after")
    def _ends(self) -> SeriesIn:
        datetime.fromisoformat(self.starts)
        if self.repeats == "none":
            self.until = None
        elif not self.until:
            raise ValueError("Say when it stops repeating")
        return self


class OccurrencePatch(Strict):
    starts: Local | None = None
    join_url: Link | None = None
    recording_url: Annotated[str, Field(max_length=500)] | None = None
    cancelled: bool | None = None
    tell: bool = True
    """Email the members if it's being cancelled."""


class AttendanceIn(Strict):
    member_ids: list[str]


def series_view(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    occurrences = conn.execute("SELECT * FROM occurrences WHERE series_id = ? ORDER BY starts_at", (row["id"],))
    flags = ("cancelled", "moved")
    return {
        **dict(row), "remind_day": bool(row["remind_day"]), "remind_hour": bool(row["remind_hour"]),
        "occurrences": [{**dict(o), **{f: bool(o[f]) for f in flags}} for o in occurrences],
    }  # fmt: skip


@router.get("/series", summary="Live sessions")
def list_series(conn: Db, _: ReadKey) -> dict[str, Any]:
    return {"data": [series_view(conn, r) for r in conn.execute("SELECT * FROM series ORDER BY title").fetchall()]}


@router.post("/series", status_code=201, summary="Add a live session, or a series of them")
def add_series(body: SeriesIn, conn: Db, who: WriteKey) -> dict[str, Any]:
    with transaction(conn):
        id_ = new_id("series")
        conn.execute(
            "INSERT INTO series (id, title, description, starts, timezone, minutes, repeats, until, join_url, remind_day,"
            " remind_hour, created_at) VALUES (:id, :title, :description, :starts, :tz, :minutes, :repeats, :until,"
            " :join_url, :remind_day, :remind_hour, :at)",
            {**body.model_dump(), "id": id_, "tz": general(conn).timezone, "at": now()},
        )
        sessions.spread(conn, id_)
        audit.record(conn, who, "series", id_, "created", {"title": body.title})
    return series_view(conn, one(conn, "series", "Live session", id_))


@router.get("/series/{series_id}", summary="One series, with its sessions")
def read_series(series_id: str, conn: Db, _: ReadKey) -> dict[str, Any]:
    return series_view(conn, one(conn, "series", "Live session", series_id))


@router.put("/series/{series_id}", summary="Change a series")
def put_series(series_id: str, body: SeriesIn, conn: Db, _: WriteKey) -> dict[str, Any]:
    with transaction(conn):
        one(conn, "series", "Live session", series_id)
        conn.execute(
            "UPDATE series SET title = :title, description = :description, starts = :starts, minutes = :minutes,"
            " repeats = :repeats, until = :until, join_url = :join_url, remind_day = :remind_day,"
            " remind_hour = :remind_hour WHERE id = :id",
            {**body.model_dump(), "id": series_id},
        )
        sessions.spread(conn, series_id)
    return series_view(conn, one(conn, "series", "Live session", series_id))


@router.delete("/series/{series_id}", status_code=204, summary="Delete a series and its sessions")
def delete_series(series_id: str, conn: Db, who: WriteKey) -> Response:
    with transaction(conn):
        row = one(conn, "series", "Live session", series_id)
        conn.execute("DELETE FROM unlocks WHERE kind = 'series' AND target_id = ?", (series_id,))
        conn.execute("DELETE FROM steps WHERE series_id = ?", (series_id,))
        conn.execute("DELETE FROM series WHERE id = ?", (series_id,))
        audit.record(conn, who, "series", series_id, "deleted", {"title": row["title"]})
    return Response(status_code=204)


@router.patch("/occurrences/{occurrence_id}", summary="Move, cancel, or add a recording to one session")
def patch_occurrence(
    occurrence_id: str, body: OccurrencePatch, request: Request, conn: Db, main: MainDb, who: WriteKey
) -> dict[str, Any]:
    if body.recording_url and content.embed(body.recording_url) is None:
        raise ProblemError(422, "not-a-video", "Use a Vimeo link", "Copy it from the video's page on Vimeo.")
    business = tenancy.get(main, place_of(request).account_id)["name"]
    with transaction(conn):
        o = one(conn, "occurrences", "Session", occurrence_id)
        s = one(conn, "series", "Live session", o["series_id"])
        if body.starts is not None:
            start = sessions.to_utc(body.starts, s["timezone"])
            conn.execute(
                "UPDATE occurrences SET starts_at = ?, ends_at = ?, moved = 1 WHERE id = ?",
                (access.iso(start), access.iso(start + timedelta(minutes=s["minutes"])), occurrence_id),
            )
            conn.execute("DELETE FROM reminders WHERE occurrence_id = ?", (occurrence_id,))
        for field in ("join_url", "recording_url"):
            value = getattr(body, field)
            if value is not None:
                conn.execute(f"UPDATE occurrences SET {field} = ? WHERE id = ?", (value, occurrence_id))
        if body.cancelled is not None and body.cancelled != bool(o["cancelled"]):
            conn.execute("UPDATE occurrences SET cancelled = ? WHERE id = ?", (int(body.cancelled), occurrence_id))
            if body.cancelled and body.tell and o["starts_at"] > now():
                sessions.tell_cancelled(
                    conn, conn.execute(f"{sessions.ALL} WHERE o.id = ?", (occurrence_id,)).fetchone(), business
                )
        audit.record(conn, who, "occurrence", occurrence_id, "changed", body.model_dump(exclude_none=True))
    return series_view(conn, one(conn, "series", "Live session", o["series_id"]))


@router.get("/occurrences/{occurrence_id}/attendance", summary="Who a session is for, and who came")
def read_attendance(occurrence_id: str, conn: Db, _: ReadKey) -> dict[str, Any]:
    o = one(conn, "occurrences", "Session", occurrence_id)
    came = {r[0] for r in conn.execute("SELECT member_id FROM attendance WHERE occurrence_id = ?", (occurrence_id,))}
    return {
        "data": [
            {"id": m["id"], "name": m["name"] or m["email"], "came": m["id"] in came}
            for m in sessions.who(conn, o["series_id"])
        ]
    }


@router.put("/occurrences/{occurrence_id}/attendance", status_code=204, summary="Tick who came")
def put_attendance(occurrence_id: str, body: AttendanceIn, conn: Db, _: WriteKey) -> Response:
    with transaction(conn):
        one(conn, "occurrences", "Session", occurrence_id)
        conn.execute("DELETE FROM attendance WHERE occurrence_id = ?", (occurrence_id,))
        for m in dict.fromkeys(body.member_ids):
            one(conn, "members", "Member", m)
            conn.execute("INSERT INTO attendance VALUES (?, ?)", (occurrence_id, m))
    return Response(status_code=204)
