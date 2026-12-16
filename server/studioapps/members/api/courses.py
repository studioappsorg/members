"""/api/v1/programmes, /modules, /lessons, /steps and /questions: courses."""

from __future__ import annotations

import sqlite3
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Request, Response
from pydantic import Field, model_validator

from .. import access, audit, content, courses
from ..db import now, transaction
from ..deps import Db, ReadKey, WriteKey
from ..ids import new_id
from ..schemas import Long, Medium, Strict
from .content import OrderIn, Title, next_position, one, reorder

router = APIRouter(tags=["Courses"])


class ProgrammeIn(Strict):
    title: Title
    summary: Medium = ""
    pacing: Literal["open", "drip", "sequential"] = "open"
    drip_days: Annotated[int, Field(ge=1, le=365)] = 7
    group_url: Annotated[str, Field(max_length=500, pattern=r"^(https?://\S+)?$")] = ""
    published: bool = False
    certificate: bool = False
    cert_line: Annotated[str, Field(max_length=150)] = ""


class ModuleIn(Strict):
    title: Title


class LessonIn(Strict):
    title: Title
    required: bool = True
    preview: bool = False
    group_post_url: Annotated[str, Field(max_length=500, pattern=r"^(https?://\S+)?$")] = ""
    """This lesson's own thread in the course's group. Empty: the group itself."""


class StepIn(Strict):
    kind: Literal["video", "read", "pdf", "session"]
    title: Annotated[str, Field(max_length=200)] = ""
    body: Long = ""
    url: Annotated[str, Field(max_length=500)] = ""
    file_id: str | None = None
    series_id: str | None = None

    @model_validator(mode="after")
    def _whole(self) -> StepIn:
        if self.kind == "video" and content.embed(self.url) is None:
            raise ValueError("Use a Vimeo, YouTube or Bunny Stream link")
        if self.kind == "pdf" and not self.file_id:
            raise ValueError("Choose the file")
        if self.kind == "session" and not self.series_id:
            raise ValueError("Choose the live session")
        return self


class QuestionPatch(Strict):
    answered: bool


def programme_view(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    return {
        **dict(row), "published": bool(row["published"]), "certificate": bool(row["certificate"]),
        "modules": courses.outline(conn, row["id"]),
    }  # fmt: skip


def lesson_view(conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
    steps = conn.execute("SELECT * FROM steps WHERE lesson_id = ? ORDER BY position, id", (row["id"],))
    return {
        **dict(row), "required": bool(row["required"]), "preview": bool(row["preview"]),
        "programme_id": courses.for_lesson(conn, row["id"]), "steps": [dict(s) for s in steps],
    }  # fmt: skip


@router.get("/programmes", summary="Courses")
def list_programmes(conn: Db, _: ReadKey) -> dict[str, Any]:
    return {
        "data": [programme_view(conn, r) for r in conn.execute("SELECT * FROM programmes ORDER BY title").fetchall()]
    }


@router.post("/programmes", status_code=201, summary="Add a course")
def add_programme(body: ProgrammeIn, conn: Db, who: WriteKey) -> dict[str, Any]:
    with transaction(conn):
        id_ = new_id("programme")
        conn.execute(
            "INSERT INTO programmes (id, title, summary, pacing, drip_days, group_url, published, certificate, cert_line,"
            " created_at) VALUES (:id, :title, :summary, :pacing, :drip_days, :group_url, :published, :certificate,"
            " :cert_line, :at)",
            {**body.model_dump(), "id": id_, "at": now()},
        )
        audit.record(conn, who, "programme", id_, "created", {"title": body.title})
    return programme_view(conn, one(conn, "programmes", "Course", id_))


@router.get("/programmes/groups", summary="The business's groups, to link one to a course (behind StudioHub)")
def groups_to_link(request: Request, conn: Db, _: ReadKey) -> dict[str, Any]:
    """From Groups, through StudioHub (its `groups.list` answer). Empty on an install of its own:
    paste the group's address instead."""
    from .. import hubanswers, tenancy
    from ..deps import place_of

    settings = request.app.state.settings
    if not settings.hub:
        return {"data": [], "hub": False}
    try:
        account = tenancy.hub_name(settings, place_of(request).account_id)
        found = hubanswers.ask(settings, account, "groups", "groups.list", {})
    except hubanswers.AskError:
        return {"data": [], "hub": True}
    return {"data": [g for g in found.get("groups", []) if isinstance(g, dict)], "hub": True}


@router.get("/programmes/{programme_id}", summary="One course")
def read_programme(programme_id: str, conn: Db, _: ReadKey) -> dict[str, Any]:
    return programme_view(conn, one(conn, "programmes", "Course", programme_id))


@router.put("/programmes/{programme_id}", summary="Change a course")
def put_programme(programme_id: str, body: ProgrammeIn, conn: Db, _: WriteKey) -> dict[str, Any]:
    with transaction(conn):
        one(conn, "programmes", "Course", programme_id)
        conn.execute(
            "UPDATE programmes SET title = :title, summary = :summary, pacing = :pacing, drip_days = :drip_days,"
            " group_url = :group_url, published = :published, certificate = :certificate, cert_line = :cert_line WHERE id = :id",
            {**body.model_dump(), "id": programme_id},
        )
    return programme_view(conn, one(conn, "programmes", "Course", programme_id))


@router.delete("/programmes/{programme_id}", status_code=204, summary="Delete a course")
def delete_programme(programme_id: str, conn: Db, who: WriteKey) -> Response:
    with transaction(conn):
        row = one(conn, "programmes", "Course", programme_id)
        conn.execute("DELETE FROM unlocks WHERE kind = 'programme' AND target_id = ?", (programme_id,))
        conn.execute("UPDATE certificates SET programme_id = NULL WHERE programme_id = ?", (programme_id,))
        conn.execute("DELETE FROM programmes WHERE id = ?", (programme_id,))
        audit.record(conn, who, "programme", programme_id, "deleted", {"title": row["title"]})
    return Response(status_code=204)


@router.get("/programmes/{programme_id}/progress", summary="Who's where in a course")
def progress(programme_id: str, conn: Db, _: ReadKey) -> dict[str, Any]:
    one(conn, "programmes", "Course", programme_id)
    ids = content.unlocking(conn, "programme", programme_id)
    marks = ",".join(f":p{n}" for n in range(len(ids)))
    params = {f"p{n}": i for n, i in enumerate(ids)} | {"now": now()}
    people = conn.execute(
        f"SELECT DISTINCT m.id, m.name, m.email FROM members m JOIN grants g ON g.member_id = m.id"
        f" WHERE g.product_id IN ({marks}) AND {access.LIVE} ORDER BY m.name, m.email",
        params,
    ).fetchall()
    data = []
    for p in people:
        course = courses.load(conn, programme_id, p["id"])
        if course is not None:
            at = course.next
            data.append({
                "id": p["id"], "name": p["name"] or p["email"], "done": course.done, "of": len(course.lessons),
                "complete": course.complete, "at": f"{at.module}: {at.title}" if at else "",
            })  # fmt: skip
    return {"data": data}


# ---------------------------------------------------------------------------
# Modules


@router.post("/programmes/{programme_id}/modules", status_code=201, summary="Add a module")
def add_module(programme_id: str, body: ModuleIn, conn: Db, _: WriteKey) -> dict[str, Any]:
    with transaction(conn):
        row = one(conn, "programmes", "Course", programme_id)
        position = next_position(conn, "modules", "programme_id", programme_id)
        conn.execute("INSERT INTO modules VALUES (?, ?, ?, ?)", (new_id("module"), programme_id, body.title, position))
    return programme_view(conn, row)


@router.put("/programmes/{programme_id}/order", status_code=204, summary="Put a course's modules in order")
def order_modules(programme_id: str, body: OrderIn, conn: Db, _: WriteKey) -> Response:
    with transaction(conn):
        reorder(conn, "modules", "programme_id", programme_id, body.ids)
    return Response(status_code=204)


@router.put("/modules/{module_id}", status_code=204, summary="Rename a module")
def put_module(module_id: str, body: ModuleIn, conn: Db, _: WriteKey) -> Response:
    with transaction(conn):
        one(conn, "modules", "Module", module_id)
        conn.execute("UPDATE modules SET title = ? WHERE id = ?", (body.title, module_id))
    return Response(status_code=204)


@router.delete("/modules/{module_id}", status_code=204, summary="Delete a module and its lessons")
def delete_module(module_id: str, conn: Db, who: WriteKey) -> Response:
    with transaction(conn):
        row = one(conn, "modules", "Module", module_id)
        conn.execute("DELETE FROM modules WHERE id = ?", (module_id,))
        audit.record(conn, who, "module", module_id, "deleted", {"title": row["title"]})
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# Lessons and steps


@router.post("/modules/{module_id}/lessons", status_code=201, summary="Add a lesson")
def add_lesson(module_id: str, body: LessonIn, conn: Db, _: WriteKey) -> dict[str, Any]:
    with transaction(conn):
        one(conn, "modules", "Module", module_id)
        id_ = new_id("lesson")
        conn.execute(
            "INSERT INTO lessons (id, module_id, title, required, preview, position, group_post_url)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                id_,
                module_id,
                body.title,
                body.required,
                body.preview,
                next_position(conn, "lessons", "module_id", module_id),
                body.group_post_url,
            ),
        )
    return lesson_view(conn, one(conn, "lessons", "Lesson", id_))


@router.put("/modules/{module_id}/order", status_code=204, summary="Put a module's lessons in order")
def order_lessons(module_id: str, body: OrderIn, conn: Db, _: WriteKey) -> Response:
    with transaction(conn):
        reorder(conn, "lessons", "module_id", module_id, body.ids)
    return Response(status_code=204)


@router.get("/lessons/{lesson_id}", summary="One lesson, with its steps")
def read_lesson(lesson_id: str, conn: Db, _: ReadKey) -> dict[str, Any]:
    return lesson_view(conn, one(conn, "lessons", "Lesson", lesson_id))


@router.put("/lessons/{lesson_id}", summary="Change a lesson")
def put_lesson(lesson_id: str, body: LessonIn, conn: Db, _: WriteKey) -> dict[str, Any]:
    with transaction(conn):
        one(conn, "lessons", "Lesson", lesson_id)
        conn.execute(
            "UPDATE lessons SET title = ?, required = ?, preview = ?, group_post_url = ? WHERE id = ?",
            (body.title, body.required, body.preview, body.group_post_url, lesson_id),
        )
    return lesson_view(conn, one(conn, "lessons", "Lesson", lesson_id))


@router.delete("/lessons/{lesson_id}", status_code=204, summary="Delete a lesson")
def delete_lesson(lesson_id: str, conn: Db, who: WriteKey) -> Response:
    with transaction(conn):
        row = one(conn, "lessons", "Lesson", lesson_id)
        conn.execute("DELETE FROM lessons WHERE id = ?", (lesson_id,))
        audit.record(conn, who, "lesson", lesson_id, "deleted", {"title": row["title"]})
    return Response(status_code=204)


def _check(conn: sqlite3.Connection, body: StepIn) -> None:
    if body.file_id:
        one(conn, "files", "File", body.file_id)
    if body.series_id:
        one(conn, "series", "Live session", body.series_id)


@router.post("/lessons/{lesson_id}/steps", status_code=201, summary="Add a step")
def add_step(lesson_id: str, body: StepIn, conn: Db, _: WriteKey) -> dict[str, Any]:
    with transaction(conn):
        one(conn, "lessons", "Lesson", lesson_id)
        _check(conn, body)
        conn.execute(
            "INSERT INTO steps (id, lesson_id, kind, title, body, url, file_id, series_id, position)"
            " VALUES (:id, :lesson, :kind, :title, :body, :url, :file_id, :series_id, :position)",
            {**body.model_dump(), "id": new_id("step"), "lesson": lesson_id,
             "position": next_position(conn, "steps", "lesson_id", lesson_id)},
        )  # fmt: skip
    return lesson_view(conn, one(conn, "lessons", "Lesson", lesson_id))


@router.put("/lessons/{lesson_id}/order", status_code=204, summary="Put a lesson's steps in order")
def order_steps(lesson_id: str, body: OrderIn, conn: Db, _: WriteKey) -> Response:
    with transaction(conn):
        reorder(conn, "steps", "lesson_id", lesson_id, body.ids)
    return Response(status_code=204)


@router.put("/steps/{step_id}", summary="Change a step")
def put_step(step_id: str, body: StepIn, conn: Db, _: WriteKey) -> dict[str, Any]:
    with transaction(conn):
        row = one(conn, "steps", "Step", step_id)
        _check(conn, body)
        conn.execute(
            "UPDATE steps SET kind = :kind, title = :title, body = :body, url = :url, file_id = :file_id,"
            " series_id = :series_id WHERE id = :id",
            {**body.model_dump(), "id": step_id},
        )
    return lesson_view(conn, one(conn, "lessons", "Lesson", row["lesson_id"]))


@router.delete("/steps/{step_id}", status_code=204, summary="Delete a step")
def delete_step(step_id: str, conn: Db, _: WriteKey) -> Response:
    with transaction(conn):
        one(conn, "steps", "Step", step_id)
        conn.execute("DELETE FROM steps WHERE id = ?", (step_id,))
    return Response(status_code=204)


# ---------------------------------------------------------------------------
# Questions members have asked


@router.get("/questions", summary="Questions from lessons")
def list_questions(conn: Db, _: ReadKey, answered: bool = False) -> dict[str, Any]:
    rows = conn.execute(
        "SELECT q.*, l.title AS lesson, m.name, m.email FROM questions q JOIN lessons l ON l.id = q.lesson_id"
        " JOIN members m ON m.id = q.member_id WHERE q.answered = ? ORDER BY q.id DESC LIMIT 200",
        (int(answered),),
    )
    return {"data": [{**dict(r), "answered": bool(r["answered"])} for r in rows]}


@router.patch("/questions/{question_id}", status_code=204, summary="Mark a question answered")
def patch_question(question_id: str, body: QuestionPatch, conn: Db, _: WriteKey) -> Response:
    with transaction(conn):
        one(conn, "questions", "Question", question_id)
        conn.execute("UPDATE questions SET answered = ? WHERE id = ?", (int(body.answered), question_id))
    return Response(status_code=204)
