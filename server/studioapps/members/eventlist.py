"""What Members tells other apps about."""

from __future__ import annotations

from typing import Any

_PERSON = {"email": "sam@example.com", "name": "Sam Lee", "member_id": "mem_01JEXAMPLE0000000000000000"}
_PRODUCT = {"id": "prd_01JEXAMPLE0000000000000000", "name": "The Circle", "slug": "the-circle", "type": "membership"}
_ORDER = {"id": "ord_01JEXAMPLE0000000000000000", "amount": 49.0, "currency": "AUD", "refunded": 0.0,
          "paid_at": "2026-12-07T10:00:00.000Z", "paid_with": "stripe", "payment": "pi_123", "stripe_payment": "pi_123", "ref": ""}  # fmt: skip
_COURSE = {"id": "prg_01JEXAMPLE0000000000000000", "title": "Foundations"}

EVENTS: dict[str, tuple[str, bool, dict[str, Any]]] = {
    # name: (in words, shown in the hub's feed, an example)
    "member.joined": ("{person.name} joined {product.name}", True, {"person": _PERSON, "product": _PRODUCT}),
    "member.left": ("{person.name} no longer has {product.name}", True, {"person": _PERSON, "product": _PRODUCT}),
    "sale.paid": ("{person.name} paid for {product.name}", True, {"person": _PERSON, "product": _PRODUCT, "order": _ORDER}),
    "sale.refunded": ("{person.name} was refunded for {product.name}", True, {"person": _PERSON, "product": _PRODUCT, "order": _ORDER}),
    "course.completed": ("{person.name} completed {course.title}", True, {"person": _PERSON, "course": _COURSE, "certificate_url": ""}),
    "question.asked": ("{person.name} asked about {lesson}", True, {"person": _PERSON, "lesson": "Lesson 1", "question": "Why?"}),
}  # fmt: skip
