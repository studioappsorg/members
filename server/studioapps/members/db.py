"""SQLite access, transactions and schema migrations (the shared studioapps.common.db).

Repositories never open transactions themselves. Each API write runs inside a
single `transaction()`, so a request either fully applies or not at all.

Two sets of migrations: `migrations_main` for the main database (logins and accounts) and
`migrations` for each account's own.
"""

from __future__ import annotations

from pathlib import Path

from studioapps.common.db import connect, migrate_database, migrations, now, statements, transaction

from .config import Settings

__all__ = ["connect", "migrate", "migrate_account", "migrate_main", "migrations", "now", "statements", "transaction"]

MAIN = "studioapps.members.migrations_main"
ACCOUNT = "studioapps.members.migrations"


def migrate_main(settings: Settings) -> list[str]:
    return migrate_database(settings.database_path, MAIN, settings.backup_dir, "main")


def migrate_account(settings: Settings, database_path: Path, account_id: str) -> list[str]:
    """An account's database. Behind StudioHub its copy before a migration stays in the
    account's own folder."""
    backups = database_path.parent / "backups" if settings.hub else settings.backup_dir
    return migrate_database(database_path, ACCOUNT, backups, account_id)


def migrate(settings: Settings) -> list[str]:
    """Bring the install up to date: the main database, then every account's.
    Returns what was applied, for the log."""
    from . import tenancy

    settings.app_dir.mkdir(parents=True, exist_ok=True)
    done = migrate_main(settings)
    for place in tenancy.places(settings):
        done += [
            f"{place.account_id}: {name}" for name in migrate_account(settings, place.database_path, place.account_id)
        ]
    return done
