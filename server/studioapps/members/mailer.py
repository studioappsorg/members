"""Sending email over SMTP: the account's own mail server or sending service.

Used for daily digests (0.4) and one-to-one email (0.7). The settings live in the account's
database ("smtp"); the password is write-only through the API.
"""

from __future__ import annotations

import smtplib
import sqlite3
import ssl
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from typing import Annotated, Literal

from pydantic import Field

from .schemas import Strict

TIMEOUT_SECONDS = 20


class Smtp(Strict):
    host: Annotated[str, Field(max_length=200)] = ""
    port: Annotated[int, Field(ge=1, le=65535)] = 587
    username: Annotated[str, Field(max_length=200)] = ""
    password: Annotated[str, Field(max_length=500)] = ""
    security: Literal["starttls", "tls", "none"] = "starttls"
    from_name: Annotated[str, Field(max_length=200)] = ""
    from_email: Annotated[str, Field(max_length=200)] = ""
    """The address digests and notifications come from."""

    @property
    def configured(self) -> bool:
        return bool(self.host and self.from_email)

    def public(self) -> dict[str, object]:
        data = self.model_dump(exclude={"password"})
        data["password_set"] = bool(self.password)
        data["configured"] = self.configured
        return data


def smtp_settings(conn: sqlite3.Connection) -> Smtp:
    from .api.settings import get_group

    result: Smtp = get_group(conn, "smtp", Smtp)
    return result


@dataclass(frozen=True, slots=True)
class Message:
    to: str
    subject: str
    text: str
    html: str = ""
    from_name: str = ""
    from_email: str = ""
    reply_to: str = ""
    cc: tuple[str, ...] = ()
    in_reply_to: str = ""
    message_id: str = ""


def build(message: Message, config: Smtp) -> EmailMessage:
    email = EmailMessage()
    sender = message.from_email or config.from_email
    email["From"] = formataddr((message.from_name or config.from_name, sender))
    email["To"] = message.to
    if message.cc:
        email["Cc"] = ", ".join(message.cc)
    email["Subject"] = message.subject
    if message.reply_to:
        email["Reply-To"] = message.reply_to
    email["Message-ID"] = message.message_id or make_msgid(domain=sender.rpartition("@")[2] or None)
    if message.in_reply_to:
        email["In-Reply-To"] = message.in_reply_to
        email["References"] = message.in_reply_to
    email.set_content(message.text)
    if message.html:
        email.add_alternative(message.html, subtype="html")
    return email


class SendError(Exception):
    pass


def send(config: Smtp, emails: list[EmailMessage]) -> None:
    if not config.configured:
        raise SendError("Email sending isn't set up yet. Add your mail server in Settings.")
    try:
        if config.security == "tls":
            client: smtplib.SMTP = smtplib.SMTP_SSL(
                config.host, config.port, timeout=TIMEOUT_SECONDS, context=ssl.create_default_context()
            )
        else:
            client = smtplib.SMTP(config.host, config.port, timeout=TIMEOUT_SECONDS)
        with client:
            if config.security == "starttls":
                client.starttls(context=ssl.create_default_context())
            if config.username:
                client.login(config.username, config.password)
            for email in emails:
                client.send_message(email)
    except (smtplib.SMTPException, OSError) as exc:
        raise SendError(f"The mail server said: {exc}") from exc
