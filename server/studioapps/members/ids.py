"""Prefixed, time-sortable identifiers such as `per_01JD0Q5V8Z3K2M4N6P7R8S9T0V`.

The body is a ULID (48-bit millisecond timestamp + 80 random bits, Crockford base32).
IDs sort by creation time, which makes them usable as pagination cursors.
"""

from __future__ import annotations

import secrets
import threading
import time
from typing import Final

_ALPHABET: Final = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"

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
    "webhook": "whk",
    "service_token": "svc",
}

_lock = threading.Lock()
_last = (0, 0)


def _ulid() -> str:
    # Monotonic within a millisecond, so IDs made in a burst still sort in creation order.
    global _last
    with _lock:
        ms = int(time.time() * 1000)
        if ms <= _last[0]:
            ms, rand = _last[0], _last[1] + 1
        else:
            rand = secrets.randbits(80)
        _last = (ms, rand)
    value = (ms << 80) | (rand & ((1 << 80) - 1))
    chars = []
    for _ in range(26):
        chars.append(_ALPHABET[value & 0x1F])
        value >>= 5
    return "".join(reversed(chars))


def new_id(kind: str) -> str:
    return f"{PREFIXES[kind]}_{_ulid()}"


def has_prefix(value: str, kind: str) -> bool:
    prefix = PREFIXES[kind] + "_"
    return value.startswith(prefix) and len(value) == len(prefix) + 26
