from __future__ import annotations

import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path

from fastapi.testclient import TestClient

from studioapps.members.config import Settings

from .conftest import login


def _names(client: TestClient) -> list[str]:
    return sorted(p["name"] for p in client.get("/api/v1/products").json()["data"])


def test_account_backup_and_restore(client: TestClient, settings: Settings) -> None:
    csrf = {"X-CSRF-Token": login(client)}
    client.post("/api/v1/products", json={"name": "Ann"}, headers=csrf)
    r = client.get("/api/v1/backup")
    assert r.status_code == 200 and r.headers["content-type"] == "application/gzip"
    archive = r.content
    with tarfile.open(fileobj=io.BytesIO(archive)) as tar:
        manifest = json.loads(tar.extractfile("MANIFEST.json").read())  # type: ignore[union-attr]
    assert manifest["format"] == "members-account" and manifest["schema"] >= 2
    client.post("/api/v1/products", json={"name": "Bob"}, headers=csrf)
    assert _names(client) == ["Ann", "Bob"]

    done = client.post("/api/v1/restore", files={"file": ("b.tar.gz", archive)}, headers=csrf)
    assert done.status_code == 200, done.text
    assert _names(client) == ["Ann"]
    assert (settings.backup_dir / done.json()["saved_as"]).is_file()
    # Not a backup, or someone else's
    bad = client.post("/api/v1/restore", files={"file": ("x.tar.gz", b"nope")}, headers=csrf)
    assert bad.status_code == 422 and "isn't a Members backup" in bad.json()["detail"]
    other = io.BytesIO()
    with tarfile.open(fileobj=other, mode="w:gz") as tar, tarfile.open(fileobj=io.BytesIO(archive)) as src:
        for m in src.getmembers():
            data = src.extractfile(m).read()  # type: ignore[union-attr]
            if m.name == "MANIFEST.json":
                data = json.dumps(json.loads(data) | {"account_id": "acc_SOMEONEELSE"}).encode()
            m.size = len(data)
            tar.addfile(m, io.BytesIO(data))
    wrong = client.post("/api/v1/restore", files={"file": ("o.tar.gz", other.getvalue())}, headers=csrf)
    assert wrong.status_code == 422 and "different account" in wrong.json()["detail"]
    assert _names(client) == ["Ann"]


def test_restore_older_backup_is_brought_up_to_date(client: TestClient, settings: Settings) -> None:
    """A backup made before later migrations restores, then gets them applied."""
    import sqlite3

    from studioapps.members.db import ACCOUNT, migrations, statements

    csrf = {"X-CSRF-Token": login(client)}
    client.post("/api/v1/products", json={"name": "Ann"}, headers=csrf)
    archive = client.get("/api/v1/backup").content
    version, name, script = migrations(ACCOUNT)[0]
    old = settings.data_dir / "old.db"
    db = sqlite3.connect(old)
    db.execute("CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT)")
    for statement in statements(script):
        db.execute(statement)
    db.execute("INSERT INTO schema_migrations VALUES (?, ?, '')", (version, name))
    db.execute(
        "INSERT INTO products (id, name, slug, type, created_at, updated_at) VALUES ('p', 'Old', 'old', 'digital', '', '')"
    )
    db.commit()
    db.close()
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar, tarfile.open(fileobj=io.BytesIO(archive)) as src:
        for m in src.getmembers():
            data = src.extractfile(m).read()  # type: ignore[union-attr]
            if m.name == "members.db":
                data = old.read_bytes()
            m.size = len(data)
            tar.addfile(m, io.BytesIO(data))
    r = client.post("/api/v1/restore", files={"file": ("old.tar.gz", out.getvalue())}, headers=csrf)
    assert r.status_code == 200, r.text
    assert _names(client) == ["Old"]


def test_install_backup_command(client: TestClient, settings: Settings, tmp_path: Path) -> None:
    csrf = {"X-CSRF-Token": login(client)}
    client.post("/api/v1/products", json={"name": "Ann"}, headers=csrf)
    env = {"MEMBERS_DATA_DIR": str(settings.data_dir), "PATH": "/usr/bin:/bin"}
    target = tmp_path / "all.tar.gz"
    run = subprocess.run(
        [sys.executable, "-m", "studioapps.members.cli", "backup", str(target)], env=env, capture_output=True, text=True
    )
    assert run.returncode == 0, run.stderr
    with tarfile.open(target) as tar:
        names = tar.getnames()
    assert "members.db" in names and any(n.endswith("/members.db") and n.startswith("accounts/") for n in names)
    fresh = tmp_path / "fresh"
    run = subprocess.run(
        [sys.executable, "-m", "studioapps.members.cli", "restore", str(target)],
        env=env | {"MEMBERS_DATA_DIR": str(fresh)},
        capture_output=True,
        text=True,
    )
    assert run.returncode == 0, run.stderr
    with TestClient(
        __import__("studioapps.members.app", fromlist=["create_app"]).create_app(Settings(data_dir=fresh))
    ) as again:
        r = again.post("/api/v1/auth/login", json={"email": "owner@example.com", "password": "correct horse battery"})
        assert r.status_code == 200, r.text
        assert _names(again) == ["Ann"]


def test_reset_password_command(client: TestClient, settings: Settings) -> None:
    login(client)
    env = {"MEMBERS_DATA_DIR": str(settings.data_dir), "PATH": "/usr/bin:/bin"}
    run = subprocess.run(
        [sys.executable, "-m", "studioapps.members.cli", "reset-password", "--email", "Owner@Example.com"],
        env=env,
        capture_output=True,
        text=True,
    )
    assert run.returncode == 0, run.stderr
    password = run.stdout.split("\n\n")[1].strip()
    assert client.get("/api/v1/auth/me").status_code == 401
    r = client.post("/api/v1/auth/login", json={"email": "owner@example.com", "password": password})
    assert r.status_code == 200
