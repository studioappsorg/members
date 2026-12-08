"""Backups: one account from Settings, or the whole install from the command line.

An account backup is a .tar.gz made while the app keeps running:

    MANIFEST.json      {"format": "members-account", "version": 1, "account_id", "app_version", "schema"}
    members.db    the account's database (products, members, access, content, settings)

An install backup (`members backup`) holds the main database (logins, accounts, API
keys) and, under accounts/<account id>/, every account's database and the files it keeps on this
server. (An account's own backup is its database; files on R2 are in neither.)

Databases are copied with SQLite's online backup, so each copy is consistent. Restoring an
account copies the backup into the live database the same way (no file swapping under open
connections), after saving what was there to the backups folder; an older backup is then
brought up to date by the usual migrations.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import tarfile
import tempfile
from datetime import UTC, datetime
from pathlib import Path

from . import __version__, tenancy
from .config import Settings
from .db import ACCOUNT, connect, migrate_account, migrations

ACCOUNT_FORMAT = "members-account"
INSTALL_FORMAT = "members-install"
VERSION = 1


class BackupProblem(ValueError):
    pass


def _stamp() -> str:
    return datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def _copy_database(source: Path | sqlite3.Connection, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(source) if isinstance(source, Path) else source
    destination = sqlite3.connect(target)  # plain journal mode: one self-contained file
    try:
        conn.backup(destination)
    finally:
        destination.close()
        if isinstance(source, Path):
            conn.close()


def _schema(path: Path) -> int:
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        row = conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
        return int(row[0] or 0)
    except sqlite3.DatabaseError as exc:
        raise BackupProblem("The database in it can't be read.") from exc
    finally:
        conn.close()


def _tar(stage: Path, target: Path) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_name(target.name + ".partial")
    with tarfile.open(partial, "w:gz") as archive:
        for item in sorted(stage.iterdir()):
            archive.add(item, arcname=item.name)
    partial.replace(target)
    target.chmod(0o600)
    return target


def _extract(archive: Path, into: Path, limit: int = 4 << 30) -> dict[str, object]:
    try:
        with tarfile.open(archive, "r:gz") as tar:
            if sum(m.size for m in tar.getmembers()) > limit:
                raise BackupProblem("It's too big to be a Members backup.")
            tar.extractall(into, filter="data")
    except (tarfile.TarError, OSError, EOFError) as exc:
        raise BackupProblem("That isn't a Members backup (it should be a .tar.gz file).") from exc
    try:
        info = json.loads((into / "MANIFEST.json").read_text())
    except (OSError, ValueError) as exc:
        raise BackupProblem("That isn't a Members backup (it has no manifest).") from exc
    if not isinstance(info, dict):
        raise BackupProblem("That isn't a Members backup.")
    return info


def _link(source: str, target: str) -> None:
    """The same file again without copying it, where the disk allows."""
    try:
        os.link(source, target)
    except OSError:
        shutil.copy2(source, target)


# ---------------------------------------------------------------------------
# One account


def account_archive(settings: Settings, account_id: str, folder: Path) -> Path:
    """A backup of one account, written into `folder`. Returns its path."""
    with tempfile.TemporaryDirectory(dir=folder) as work:
        stage = Path(work)
        _copy_database(tenancy.place(settings, account_id).database_path, stage / "members.db")
        manifest = {
            "format": ACCOUNT_FORMAT,
            "version": VERSION,
            "account_id": account_id,
            "app_version": __version__,
            "schema": _schema(stage / "members.db"),
            "made_at": datetime.now(UTC).isoformat(timespec="seconds"),
        }
        (stage / "MANIFEST.json").write_text(json.dumps(manifest, indent=2))
        return _tar(stage, folder / f"members-{account_id}-{_stamp()}.tar.gz")


def restore_account(settings: Settings, account_id: str, archive: Path, live: sqlite3.Connection) -> Path:
    """Replace one account's data with a backup of it. Returns where the data it replaced
    was saved. `live` is an open connection to the account's database."""
    latest = max(m[0] for m in migrations(ACCOUNT))
    with tempfile.TemporaryDirectory() as work:
        stage = Path(work)
        info = _extract(archive, stage)
        if info.get("format") != ACCOUNT_FORMAT:
            if info.get("format") == INSTALL_FORMAT:
                raise BackupProblem("That's a backup of the whole install: restore it from the command line.")
            raise BackupProblem("That isn't a Members account backup.")
        if info.get("account_id") != account_id:
            raise BackupProblem("That backup is of a different account.")
        db = stage / "members.db"
        if not db.is_file():
            raise BackupProblem("The backup has no database in it.")
        schema = _schema(db)
        if schema > latest:
            raise BackupProblem(f"It was made by a newer Members ({info.get('app_version')}): update this one first.")
        check = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        try:
            if check.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise BackupProblem("The database in the backup is damaged.")
            if check.execute("SELECT 1 FROM sqlite_master WHERE name = 'grants'").fetchone() is None:
                raise BackupProblem("That isn't a Members account backup.")
            if check.execute("PRAGMA page_size").fetchone()[0] != live.execute("PRAGMA page_size").fetchone()[0]:
                raise BackupProblem("The backup's database is laid out differently; restore it from the command line.")
            where = tenancy.place(settings, account_id)
            saved = (where.backup_dir or settings.backup_dir) / f"before-restore-{account_id}-{_stamp()}.db"
            _copy_database(live, saved)
            check.backup(live)
        finally:
            check.close()
    migrate_account(settings, where.database_path, account_id)
    return saved


# ---------------------------------------------------------------------------
# The whole install (command line)


def install_archive(settings: Settings, target: Path) -> Path:
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target.parent) as work:
        stage = Path(work)
        (stage / "MANIFEST.json").write_text(
            json.dumps({"format": INSTALL_FORMAT, "version": VERSION, "app_version": __version__})
        )
        if settings.database_path.exists():
            _copy_database(settings.database_path, stage / "members.db")
        if settings.accounts_dir.is_dir():
            for folder in sorted(p for p in settings.accounts_dir.iterdir() if p.is_dir()):
                if (folder / "members.db").exists():
                    _copy_database(folder / "members.db", stage / "accounts" / folder.name / "members.db")
                if (folder / "files").is_dir():
                    shutil.copytree(folder / "files", stage / "accounts" / folder.name / "files", copy_function=_link)
        return _tar(stage, target)


def restore_install(settings: Settings, archive: Path) -> None:
    """Replace everything with an install backup. Stop the app first."""
    with tempfile.TemporaryDirectory() as work:
        stage = Path(work)
        info = _extract(archive, stage)
        if info.get("format") != INSTALL_FORMAT:
            raise BackupProblem("That isn't a backup of a whole Members install.")
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        for name in ("members.db", "members.db-wal", "members.db-shm"):
            (settings.data_dir / name).unlink(missing_ok=True)
        shutil.rmtree(settings.accounts_dir, ignore_errors=True)
        if (stage / "members.db").exists():
            shutil.copyfile(stage / "members.db", settings.database_path)
        if (stage / "accounts").is_dir():
            shutil.copytree(stage / "accounts", settings.accounts_dir)
