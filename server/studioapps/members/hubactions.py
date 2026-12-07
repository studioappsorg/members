"""StudioHub's automations calling Members (contract 2, design §6.2).

The hub calls `POST /_studio/accounts/{a}/actions/{action}`, signed, with an `Idempotency-Key` of
`<run>:<step>`. The reply is saved in the same transaction as the change, so a repeat of a call
that worked gets the same reply without doing it again, for 7 days. A call that failed isn't
kept, so it can be tried again once whatever was wrong is fixed.

The signed token's `run` claim says which automation run is calling: events the action leads to
carry it back as `caused_by`, so the hub can stop loops. Its `automation` claim names the
automation, and the timeline and history say "by automation: {name}".

Answers: 200 with the action's outputs; 404 for an action Members doesn't have; 422 when the
input won't do (the hub doesn't retry those).
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import ValidationError

from . import automation
from .auth import ALL_SCOPES, Principal
from .config import Place
from .db import now, transaction
from .errors import ProblemError
from .hubevents import AUTOMATION, RUN

KEEP = timedelta(days=7)


def perform(
    conn: sqlite3.Connection, where: Place, key: str, action: str, given: dict[str, Any], claims: dict[str, Any]
) -> dict[str, Any]:
    if action not in automation.ACTIONS:
        raise ProblemError(404, "no-action", f"Members has no action {action!r}", None)
    if not key or len(key) > 200:
        raise ProblemError(422, "idempotency-key", "Idempotency-Key is needed (at most 200 characters)", None)
    model, do = automation.ACTIONS[action]
    fingerprint = hashlib.sha256(json.dumps([action, given], sort_keys=True).encode()).hexdigest()
    run = str(claims.get("run") or "")[:100]
    name = str(claims.get("automation") or "")[:100]
    who = Principal(run or "automation", name or "unnamed", ALL_SCOPES, "automation", account_id=where.account_id)
    reset = RUN.set(run or None), AUTOMATION.set(name or None)
    try:
        with transaction(conn):
            stored = conn.execute("SELECT fingerprint, reply FROM hub_actions WHERE key = ?", (key,)).fetchone()
            if stored is not None:
                if stored["fingerprint"] != fingerprint:
                    raise ProblemError(
                        422, "idempotency-key-reused", "Idempotency key reused",
                        "This Idempotency-Key was already used for a different action or input.",
                    )  # fmt: skip
                before: dict[str, Any] = json.loads(stored["reply"])
                return before
            reply = do(conn, where, who, model.model_validate(given))
            old = (datetime.now(UTC) - KEEP).isoformat(timespec="milliseconds").replace("+00:00", "Z")
            conn.execute("DELETE FROM hub_actions WHERE created_at < ?", (old,))
            conn.execute(
                "INSERT INTO hub_actions (key, action, fingerprint, reply, created_at) VALUES (?, ?, ?, ?, ?)",
                (key, action, fingerprint, json.dumps(reply, default=str), now()),
            )
            return reply
    except ValidationError as exc:
        wrong = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'input'}: {e['msg']}" for e in exc.errors()[:5])
        raise ProblemError(422, "bad-input", "That can't be used", wrong) from exc
    except ProblemError as exc:
        if exc.status in (404, 409):  # what it names isn't there: waiting won't change that
            raise ProblemError(422, exc.slug, exc.title, exc.detail) from exc
        raise
    finally:
        RUN.reset(reset[0])
        AUTOMATION.reset(reset[1])
