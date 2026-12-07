"""Email to members: plain text, queued in the account's database and sent by the worker, which
tries again for about a day if the mail server can't be reached.

Behind StudioHub it goes out through the hub, with the business's sending settings. On its own,
through the mail server in Settings > Email.
"""

from __future__ import annotations

import logging
import sqlite3

from studioapps import mail

from . import access, mailer, shared
from .config import APP_FOLDER, Settings
from .db import connect, now
from .worker import JOBS, Job

log = logging.getLogger("members.mail")


def queue(conn: sqlite3.Connection, to: str, subject: str, text: str, reply_to: str = "", html: str = "") -> None:
    message = mail.Message(
        to=to,
        subject=" ".join(subject.split())[:200],
        text=text,
        html=html or None,
        from_email="noreply@localhost",  # replaced as it's sent
        reply_to=" ".join(reply_to.split()),
    )
    mail.MailQueue(conn).add(message)


def sender(settings: Settings, conn: sqlite3.Connection, hub_name: str) -> mail.Sender | None:
    if shared.mail_through_hub(settings, conn):  # the hub fills in who it's from
        return _From(mail.HubSender(settings.hub_url, APP_FOLDER, hub_name, settings.app_credential), "", "")
    config = mailer.smtp_settings(conn)
    if not config.configured:
        return None
    server = mail.SmtpSender(config.host, config.port, config.security, config.username, config.password)
    return _From(server, " ".join(config.from_name.split()), config.from_email)


class _From:
    """Who a message is from is settled as it's sent, so it's always today's settings."""

    def __init__(self, inner: mail.Sender, name: str, email: str) -> None:
        self.inner, self.name, self.email = inner, name, email

    def send(self, message: mail.Message) -> None:
        message.from_name, message.from_email = self.name, self.email
        self.inner.send(message)


def ready(settings: Settings, conn: sqlite3.Connection) -> bool:
    return shared.mail_through_hub(settings, conn) or mailer.smtp_settings(conn).configured


def send_account(settings: Settings, conn: sqlite3.Connection, hub_name: str) -> int:
    way = sender(settings, conn, hub_name)
    # Old messages go: they can hold sign-in codes, and a code that waited a day is no use.
    conn.execute(
        "DELETE FROM mail_queue WHERE created_at < ? AND status != 'failed' OR created_at < ?",
        (access.utc_in(days=-2), access.utc_in(days=-30)),
    )
    return mail.MailQueue(conn).send_due(way) if way else 0


def run(settings: Settings) -> None:
    for where, row in access.each_account(settings):
        conn = connect(where.database_path)
        try:
            due = conn.execute(
                "SELECT 1 FROM mail_queue WHERE status = 'waiting' AND next_attempt_at <= ?", (now(),)
            ).fetchone()
            if due:
                send_account(settings, conn, row["hub_name"] or "")
        except Exception:
            log.exception("Couldn't send %s's email", where.account_id)
        finally:
            conn.close()


JOBS.append(Job("mail", 2, run))
