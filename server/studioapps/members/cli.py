"""Command line: `members serve | migrate | create-api-key | list-accounts`."""

from __future__ import annotations

import argparse
import logging
import os
import re
import sys

from .auth import SCOPES, create_key, parse_scopes
from .config import Settings
from .db import connect, migrate, transaction


class _Redact(logging.Filter):
    """The access log never shows what's as good as a key: sign-in, file and calendar links."""

    secret = re.compile(r"(/my/(?:link|view|f|calendar)/)[^\s?/]+")

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(self.secret.sub(r"\1…", a) if isinstance(a, str) else a for a in record.args)
        return True


def _serve(args: argparse.Namespace) -> int:
    import uvicorn

    logging.getLogger("uvicorn.access").addFilter(_Redact())
    logging.getLogger("httpx").setLevel(logging.WARNING)  # its log lines hold signed file links

    if os.environ.get("MEMBERS_WEB_WATCH") == "1":
        from .devweb import start_watch

        start_watch()
    if os.environ.get("MEMBERS_EXIT_WITH_LAUNCHER") == "1":
        _exit_with_launcher()
    trusted = os.environ.get("MEMBERS_TRUSTED_PROXIES", "127.0.0.1")
    uvicorn.run(
        "studioapps.members.app:create_app",
        factory=True,
        host=args.host,
        port=args.port,
        proxy_headers=True,
        forwarded_allow_ips=trusted,
    )
    return 0


def _exit_with_launcher() -> None:
    """Shut down when the launcher that started us goes (scripts/dev.mjs, used by VS Code's F5).

    The launcher holds our stdin open; when it stops, however it stops, stdin reaches its end
    and we shut down as if Ctrl+C had been pressed, so the port is free for the next F5.
    """
    import _thread
    import signal
    import threading

    def watch() -> None:
        while sys.stdin.read(4096):
            pass
        _thread.interrupt_main(signal.SIGINT)

    threading.Thread(target=watch, name="exit-with-launcher", daemon=True).start()


def _migrate(_: argparse.Namespace) -> int:
    applied = migrate(Settings.from_env())
    print("Applied: " + ", ".join(applied) if applied else "Databases are up to date.")
    return 0


def _backup(args: argparse.Namespace) -> int:
    """Everything (logins, accounts, their data) in one archive, while the app keeps running."""
    from datetime import UTC, datetime
    from pathlib import Path

    from .backup import install_archive

    settings = Settings.from_env()
    if settings.hub:
        print("Behind StudioHub, StudioHub backs up each account's folder (its Backups page).", file=sys.stderr)
        return 1
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    target = Path(args.path) if args.path else settings.backup_dir / f"members-install-{stamp}.tar.gz"
    print(install_archive(settings, target))
    return 0


def _restore(args: argparse.Namespace) -> int:
    """Replace all data with an install backup. Stop the app first."""
    from pathlib import Path

    from .backup import BackupProblem, restore_install

    settings = Settings.from_env()
    if settings.hub:
        print("Behind StudioHub, restore an account from StudioHub's backups.", file=sys.stderr)
        return 1
    try:
        restore_install(settings, Path(args.path))
    except (BackupProblem, OSError) as exc:
        print(f"Couldn't restore: {exc}", file=sys.stderr)
        return 1
    print("Restored. Start Members again; older data is brought up to date as it starts.")
    return 0


def _list_accounts(_: argparse.Namespace) -> int:
    from . import tenancy

    settings = Settings.from_env()
    migrate(settings)
    conn = connect(settings.database_path)
    try:
        rows = conn.execute("SELECT * FROM accounts ORDER BY created_at").fetchall()
        for r in rows:
            info = tenancy.summary(settings, conn, r)
            print(f"{r['id']}  {info['name']}  ({r['status']}; {info['members']} members)")
    finally:
        conn.close()
    if not rows:
        print("No accounts yet: set the install up in the web app.")
    return 0


def _create_key(args: argparse.Namespace) -> int:
    try:
        scopes = parse_scopes(args.scopes)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 2
    settings = Settings.from_env()
    migrate(settings)
    conn = connect(settings.database_path)
    try:
        rows = conn.execute("SELECT id, name FROM accounts ORDER BY created_at").fetchall()
        wanted = [r for r in rows if not args.account or args.account in (r["id"], r["name"])]
        if len(wanted) != 1:
            print("Say which account with --account (id or name). Accounts:", file=sys.stderr)
            for r in rows:
                print(f"  {r['id']}  {r['name']}", file=sys.stderr)
            return 2
        with transaction(conn):
            key = create_key(conn, wanted[0]["id"], args.name, scopes)
    finally:
        conn.close()
    print(key.token)
    return 0


def _reset_password(args: argparse.Namespace) -> int:
    """For someone who's locked out: a new random password, and they're logged out everywhere."""
    import secrets

    from .accounts import end_other_sessions, hash_password
    from .schemas import normalise_email

    settings = Settings.from_env()
    if settings.hub:
        print("Behind StudioHub, people sign in and reset passwords in StudioHub.", file=sys.stderr)
        return 1
    migrate(settings)
    conn = connect(settings.database_path)
    password = secrets.token_urlsafe(12)
    try:
        with transaction(conn):
            row = conn.execute(
                "SELECT id FROM users WHERE email = ? AND hub_user_id IS NULL", (normalise_email(args.email),)
            ).fetchone()
            if row:
                conn.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(password), row["id"]))
                end_other_sessions(conn, row["id"], None)
    finally:
        conn.close()
    if not row:
        print("No one logs in with that email address.", file=sys.stderr)
        return 1
    print(
        f"New password for {args.email}:\n\n    {password}\n\n"
        "They've been logged out everywhere. Ask them to change it."
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="members", description="Members: memberships, courses and downloads.")
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="Run the web app, API and worker")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8080)
    serve.set_defaults(func=_serve)
    sub.add_parser("migrate", help="Bring the databases up to date").set_defaults(func=_migrate)
    back = sub.add_parser("backup", help="Back up everything to a .tar.gz (the app can keep running)")
    back.add_argument("path", nargs="?", help="Where to write it (default: the data folder's backups/)")
    back.set_defaults(func=_backup)
    rest = sub.add_parser("restore", help="Replace all data with a backup (stop the app first)")
    rest.add_argument("path")
    rest.set_defaults(func=_restore)
    sub.add_parser("list-accounts", help="List the accounts on this install").set_defaults(func=_list_accounts)
    reset = sub.add_parser("reset-password", help="Give someone who's locked out a new password")
    reset.add_argument("--email", required=True)
    reset.set_defaults(func=_reset_password)
    key = sub.add_parser("create-api-key", help="Make an API key and print it")
    key.add_argument("--name", required=True)
    key.add_argument("--account", default="")
    key.add_argument("--scopes", default="read write", help=f"Any of: {' '.join(SCOPES)}")
    key.set_defaults(func=_create_key)
    args = parser.parse_args(argv)
    result: int = args.func(args)
    return result


if __name__ == "__main__":
    raise SystemExit(main())
