"""Prefixed, time-sortable identifiers such as `mem_01JD0Q5V8Z3K2M4N6P7R8S9T0V` (studioapps.common.ids)."""

from __future__ import annotations

from typing import Final

from studioapps.common import ids

PREFIXES: Final = {
    "account": "acc",
    "user": "usr",
    "api_key": "key",
    "audit": "aud",
    "event": "evt",
    "member": "mem",
    "product": "prd",
    "price": "prc",
    "grant": "grt",
    "grant_event": "gev",
    "collection": "col",
    "item": "itm",
    "file": "fil",
    "version": "fvr",
    "order": "ord",
    "subscription": "sbc",
    "programme": "prg",
    "module": "mod",
    "lesson": "les",
    "step": "stp",
    "question": "qst",
    "series": "srs",
    "occurrence": "occ",
    "announcement": "ann",
    "certificate": "crt",
    "delivery": "dlv",
    "credit_batch": "crb",
    "credit_move": "crm",
    "webhook": "whk",
    "service_token": "svc",
}


def new_id(kind: str) -> str:
    return ids.new_id(PREFIXES[kind])


def has_prefix(value: str, kind: str) -> bool:
    return ids.has_prefix(value, PREFIXES[kind])
