"""The business details shared with StudioHub (StudioHub-Functional-Design.md §5).

Members keeps its own settings (the account's name, time and money, email sending, role names)
and its screens work on those, standalone exactly as before. Behind the hub:

- the hub sends the `profile`, `regional`, `sending` and `roles` sections it holds
  (`PUT /_studio/accounts/{a}/settings`, or pulled on start-up and hourly). They're stored in
  `shared_settings`, marked "from StudioHub", and copied into Members's own settings, so
  everything that reads those (due dates, digests, new deals) uses them;
- the fields the hub has filled in show read-only, with "Change in StudioHub", and the server
  refuses changes to them. A field the hub leaves blank stays Members's own;
- Members's own email (the daily digest) is handed to the hub to send, unless the account's
  owner has told the hub that Members sends its own. The hub never gives Members the sending
  password. Emails to clients still go from each person's own mail account.

Out of the hub (STUDIO_HUB unset) the "from StudioHub" mark is ignored, so the last values the
hub sent are editable again.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from pydantic import ValidationError
from studioapps.settings import Profile, Regional, RoleNames, Sending, SettingsStore, validate

from .api import settings as own
from .config import APP_FOLDER, Settings
from .db import now, transaction
from .errors import ProblemError
from .mailer import smtp_settings

USES = ["profile", "regional", "sending", "roles"]
CHANGE_IN_HUB = "/business"
"""The hub's Business screens, on the hub's own address."""

_WEEK = {"sunday": 0, "monday": 1, "saturday": 6}
_THROUGH_HUB = "mail_through_hub"


def store(conn: sqlite3.Connection) -> SettingsStore:
    return SettingsStore(conn)


# ---------------------------------------------------------------------------
# What's the hub's to change


def locked(conn: sqlite3.Connection, hub_mode: bool) -> dict[str, str]:
    """Members's fields the hub has filled in, with where to change each: {"timezone": "/business"}."""
    s = store(conn)
    found: dict[str, str] = {}
    if s.locked("profile", hub_mode=hub_mode):
        profile: Profile = s.get("profile")
        if _business_name(profile):
            found["account_name"] = CHANGE_IN_HUB
    if s.locked("regional", hub_mode=hub_mode):
        regional: Regional = s.get("regional")
        for field in _regional_fields(regional):
            found[field] = CHANGE_IN_HUB
    if hub_mode:
        found["role_names"] = f"{CHANGE_IN_HUB}/roles"  # the hub's people, so the hub's role names
    return found


def refuse_locked(conn: sqlite3.Connection, hub_mode: bool, changed: set[str]) -> None:
    theirs = sorted(changed & set(locked(conn, hub_mode)))
    if theirs:
        raise ProblemError(
            409, "managed-by-studiohub", "Change it in StudioHub",
            "StudioHub looks after this for every app: " + ", ".join(f.replace("_", " ") for f in theirs) + ".",
        )  # fmt: skip


def _business_name(profile: Profile) -> str:
    return profile.trading_name or profile.business_name


def _regional_fields(regional: Regional) -> dict[str, Any]:
    """The section's filled-in fields, as Members's general settings have them."""
    found: dict[str, Any] = {}
    if regional.time_zone:
        found["timezone"] = regional.time_zone
    if regional.currency:
        found["currency"] = regional.currency
    if regional.week_starts:
        found["week_starts"] = _WEEK[regional.week_starts]
    if regional.date_format:
        found["date_format"] = regional.date_format
    return found


# ---------------------------------------------------------------------------
# Members → the hub


def offered(conn: sqlite3.Connection, account_name: str, hub_name: str) -> dict[str, dict[str, Any]]:
    """Members's own values as shared sections, for the hub to offer when Members joins (§5.4).
    What came from the hub, or was never set, isn't offered."""
    s = store(conn)
    found: dict[str, dict[str, Any]] = {}
    if account_name and account_name != hub_name and s.source("profile") != "hub":
        found["profile"] = {"business_name": account_name}
    saved = conn.execute("SELECT 1 FROM settings WHERE key = 'general'").fetchone()
    if saved and s.source("regional") != "hub":
        general = own.general(conn)
        week = {v: k for k, v in _WEEK.items()}
        found["regional"] = {
            "time_zone": general.timezone,
            "currency": general.currency,
            "week_starts": week.get(general.week_starts, ""),
            "date_format": general.date_format,
        }
    smtp = smtp_settings(conn)
    if smtp.configured and s.source("sending") != "hub":
        found["sending"] = {
            "method": "smtp",
            "from_name": smtp.from_name,
            "from_email": smtp.from_email,
            "smtp": {"host": smtp.host, "port": smtp.port, "security": smtp.security,
                     "username": smtp.username, "password": smtp.password},
        }  # fmt: skip
    user_role = own.role_names(conn).user
    if user_role and s.source("roles") != "hub":
        found["roles"] = {"names": {APP_FOLDER: {"member": user_role}}}
    return found


# ---------------------------------------------------------------------------
# The hub → Members


def apply(main: sqlite3.Connection, conn: sqlite3.Connection, account_id: str, document: dict[str, Any]) -> list[str]:
    """Store what the hub sent and copy it into Members's own settings. Returns the sections."""
    sections = {k: v for k, v in (document.get("settings") or {}).items() if k in USES}
    try:
        for name, value in sections.items():
            validate(name, value)
    except ValidationError as exc:
        raise ProblemError(422, "bad-settings", "Those settings aren't valid", str(exc)[:500]) from exc
    version = int(document["version"])
    s = store(conn)
    with transaction(conn):
        changed = s.apply_from_hub(sections, version)
        _put(conn, _THROUGH_HUB, bool(document.get("mail_through_hub", True)))
        if "regional" in changed:
            fields = _regional_fields(s.get("regional"))
            own.put_group(conn, "general", own.general(conn).model_copy(update=fields))
        if "roles" in changed:
            names: RoleNames = s.get("roles")
            own.put_group(conn, "roles", own.RoleNamesIn(user=names.name(APP_FOLDER, "member", "")))
        # The account's name is in the main database: set before this commits, so a failure
        # there leaves this version unseen and it's asked for again.
        name = _business_name(s.get("profile")) if "profile" in changed else ""
        if name:
            with transaction(main):
                main.execute("UPDATE accounts SET name = ? WHERE id = ?", (name, account_id))
    return changed


def _put(conn: sqlite3.Connection, key: str, value: Any) -> None:
    conn.execute(
        "INSERT INTO settings (key, value, updated_at) VALUES (?, ?, ?)"
        " ON CONFLICT (key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at",
        (key, json.dumps(value), now()),
    )


# ---------------------------------------------------------------------------
# Members's own email


def mail_through_hub(settings: Settings, conn: sqlite3.Connection) -> bool:
    """Is Members's own email (digests) handed to the hub? Yes behind the hub, unless the owner
    has said there that Members sends its own."""
    if not (settings.hub and settings.hub_url and settings.app_credential):
        return False
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (_THROUGH_HUB,)).fetchone()
    return bool(json.loads(row["value"])) if row else True


def sending_view(settings: Settings, conn: sqlite3.Connection) -> dict[str, Any]:
    """For Settings > Email: whether the hub sends Members's own email, and from what address."""
    through = mail_through_hub(settings, conn)
    sending: Sending = store(conn).get("sending")
    return {
        "through_hub": through,
        "change_url": f"{CHANGE_IN_HUB}/sending" if through else "",
        "from_name": sending.from_name if through else "",
        "from_email": str(sending.from_email or "") if through else "",
    }
