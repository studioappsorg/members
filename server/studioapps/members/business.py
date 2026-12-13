"""What the business sells, and what that changes: product templates and the words used.

The Owner picks one or more business types (first in Welcome, later in Settings > Business).
Members keeps one model underneath, so a business can mix types. The types decide:

- which **product templates** come first when adding a product, each a ready-made kind of product
  with the product type and a starting price shape;
- the **words** the member area and the staff screens use ("classes left" or "credits left").

Copyright (c) 2026 Gavin Melhuish
MIT License; see LICENSE in the project root.
SPDX-License-Identifier: MIT
"""

from __future__ import annotations

import sqlite3
from typing import Any, Literal

from pydantic import field_validator

from .schemas import Strict

BusinessType = Literal["classes", "digital", "courses", "community"]

TYPES: list[dict[str, str]] = [
    {
        "key": "classes",
        "name": "Classes and sessions",
        "about": "Class packs and memberships for a studio, gym, dance school or tutoring.",
    },
    {
        "key": "digital",
        "name": "Digital products",
        "about": "Downloads and made-to-order products: reports, ebooks, templates, music.",
    },
    {
        "key": "courses",
        "name": "Courses and training",
        "about": "Courses with lessons, videos and quizzes, and live sessions.",
    },
    {
        "key": "community",
        "name": "Memberships and communities",
        "about": "Subscriptions that open content and groups.",
    },
]

TEMPLATES: list[dict[str, Any]] = [
    {
        "key": "class_pack",
        "for": "classes",
        "name": "Class pack",
        "about": "A number of classes, used within a time. Paid once.",
        "example": "10-class pack",
        "type": "membership",
        "credits": 10,
        "price": {"kind": "one_off", "access_days": 90},
    },
    {
        "key": "class_membership",
        "for": "classes",
        "name": "Membership with classes",
        "about": "A number of classes each month. Renews monthly.",
        "example": "8 classes a month",
        "type": "membership",
        "credits": 8,
        "price": {"kind": "recurring", "interval": "month"},
    },
    {
        "key": "unlimited",
        "for": "classes",
        "name": "Unlimited membership",
        "about": "As many classes as they like. Renews monthly.",
        "example": "Unlimited monthly",
        "type": "membership",
        "credits": "unlimited",
        "price": {"kind": "recurring", "interval": "month"},
    },
    {
        "key": "intro_offer",
        "for": "classes",
        "name": "Intro offer",
        "about": "A few classes for new people, used within two weeks.",
        "example": "Intro: 3 classes",
        "type": "membership",
        "credits": 3,
        "price": {"kind": "one_off", "access_days": 14},
    },
    {
        "key": "download",
        "for": "digital",
        "name": "Download",
        "about": "Files they keep: an ebook, templates, music.",
        "example": "Yoga Basics guide",
        "type": "digital",
        "price": {"kind": "one_off"},
    },
    {
        "key": "made_to_order",
        "for": "digital",
        "name": "Made to order",
        "about": "Made for each buyer after they pay, such as a personal report.",
        "example": "Birth chart reading",
        "type": "digital",
        "price": {"kind": "one_off"},
    },
    {
        "key": "course",
        "for": "courses",
        "name": "Course",
        "about": "Lessons they work through at their own pace. Paid once.",
        "example": "Small business bookkeeping",
        "type": "bundle",
        "price": {"kind": "one_off"},
    },
    {
        "key": "course_plan",
        "for": "courses",
        "name": "Course with a payment plan",
        "about": "A course paid in instalments.",
        "example": "Teacher training",
        "type": "bundle",
        "price": {"kind": "plan", "interval": "month", "payments": 3},
    },
    {
        "key": "subscription",
        "for": "community",
        "name": "Subscription",
        "about": "Ongoing access to content and groups. Renews monthly.",
        "example": "Insider membership",
        "type": "membership",
        "price": {"kind": "recurring", "interval": "month"},
    },
    {
        "key": "free_membership",
        "for": "community",
        "name": "Free membership",
        "about": "Free sign-up that opens some content.",
        "example": "Free members",
        "type": "membership",
        "price": {"kind": "free"},
    },
    {
        "key": "other",
        "for": "",
        "name": "Something else",
        "about": "Start from a blank product.",
        "example": "",
        "type": "digital",
        "price": None,
    },
]

TEMPLATE_KEYS = frozenset(t["key"] for t in TEMPLATES)

WORDS: dict[str, dict[str, str]] = {
    "classes": {"credit": "class", "credits": "classes", "library": "Library", "lead": "Book a class"},
    "digital": {"credit": "credit", "credits": "credits", "library": "Library", "lead": "Your library"},
    "courses": {"credit": "credit", "credits": "credits", "library": "Library", "lead": "Continue learning"},
    "community": {"credit": "credit", "credits": "credits", "library": "Library", "lead": "What's new"},
}
NEUTRAL = {"credit": "credit", "credits": "credits", "library": "Library", "lead": "Your library"}


class Business(Strict):
    types: list[BusinessType] = []
    """What the business sells, in the order the Owner ticked them. Empty: not chosen yet."""

    @field_validator("types")
    @classmethod
    def _once_each(cls, value: list[BusinessType]) -> list[BusinessType]:
        seen: list[BusinessType] = []
        for t in value:
            if t not in seen:
                seen.append(t)
        return seen


def read(conn: sqlite3.Connection) -> Business:
    from .api.settings import get_group

    result: Business = get_group(conn, "business", Business)
    return result


def words(types: list[str]) -> dict[str, str]:
    """The first type that has its own words wins: a yoga studio that also sells an ebook says
    "classes"."""
    return dict(WORDS[types[0]]) if types else dict(NEUTRAL)


def templates(types: list[str]) -> list[dict[str, Any]]:
    """Every template, the chosen types' first (in their order), then the rest, then "Something
    else". `suggested` marks the chosen types' ones."""
    order = {t: n for n, t in enumerate(types)}
    chosen = [t for t in TEMPLATES if t["for"] in order]
    chosen.sort(key=lambda t: order[t["for"]])
    rest = [t for t in TEMPLATES if t["for"] and t["for"] not in order]
    other = [t for t in TEMPLATES if not t["for"]]
    return [{**t, "suggested": t in chosen} for t in chosen + rest + other]


def view(conn: sqlite3.Connection) -> dict[str, Any]:
    chosen = read(conn).types
    return {
        "types": list(chosen),
        "chosen": bool(chosen),
        "choices": TYPES,
        "words": words(list(chosen)),
        "templates": templates(list(chosen)),
    }
