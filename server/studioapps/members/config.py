"""Runtime configuration.

Every setting has a working default so `docker run` needs no environment variables.
Override with MEMBERS_* variables where needed.

On its own, an install keeps everything in its data folder: the main database (logins,
accounts, API keys), backups, and each account's folder, accounts/<account id>/.

Behind StudioHub (STUDIO_HUB=on, set by the hub with the other STUDIO_* variables) the data
folder is the hub's. Each hub account's own data is in that account's folder,
`<data>/<account>/members/` (its database and backups), so the hub can back it up, move it or
delete it with the rest of the account. What belongs to no one account (people as Members
knows them, their sessions, API keys) is in the app's folder, `<data>/_apps/members/`.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

_REPO_WEB = Path(__file__).resolve().parents[3] / "web" / "dist"
APP_FOLDER = "members"
"""The app's name in StudioHub: its path, its folder in each account, its tokens' audience."""

ACCOUNT_NAME = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
"""A hub account's username: lower case and DNS-safe, and its folder's name."""


@dataclass(frozen=True, slots=True)
class Place:
    """Where one account's data lives: data/accounts/<account id>/, holding its database,
    so it can be backed up, moved or deleted as a whole."""

    account_id: str
    folder: Path
    public_base: str
    """The member area's address, without a / at the end."""
    app_url: str = ""
    """The account's address for the app, ending in /: links in emails."""
    backup_dir: Path | None = None
    """Where this account's own copies go (before a migration or a restore). Behind StudioHub
    it's inside the account's folder; on its own install, the install's backups folder."""

    @property
    def database_path(self) -> Path:
        return self.folder / "members.db"


def valid_account_id(value: str) -> str:
    if not (value.startswith("acc_") and value[4:].isalnum() and len(value) <= 40):
        raise ValueError(f"Not an account id: {value!r}")
    return value


def normalise_base_path(value: str) -> str:
    """ "" or "/" → "/"; "clients" or "/members/" → "/members/"."""
    parts = [p for p in value.strip().split("/") if p]
    return "/" + "".join(f"{p}/" for p in parts)


@dataclass(frozen=True, slots=True)
class Settings:
    data_dir: Path
    """Holds the databases and backups. Mounted as a volume in Docker."""

    base_url: str = "http://localhost:8080"
    """Public address of the server (scheme and host), e.g. https://studio.mydomain.com."""

    base_path: str = "/"
    """Where the app lives on that host: "/" standalone, "/members/" beside StudioHub."""

    web_dir: Path = field(default=_REPO_WEB)
    """The built web app (`web/dist`); the Docker image copies it to /app/web."""

    run_worker: bool = False
    """Run the background worker (email, reminders, access that ends) inside the web process."""

    frame_ancestors: str = "'self'"
    """Who may show the app in a frame: StudioHub on the same host."""

    hub: bool = False
    """Behind StudioHub: it signs people in and names the account on every request (hub.py)."""

    gateway_ips: tuple[str, ...] = ()
    """Behind StudioHub: the gateway's addresses, the only ones whose X-Studio-* headers count."""

    hub_url: str = ""
    """Behind StudioHub: its internal address, for its keys and its list of people."""

    app_credential: str = ""
    """Behind StudioHub: this install's credential for the hub's API."""

    @property
    def prefix(self) -> str:
        """The path prefix for routes: "" or "/members"."""
        return self.base_path.rstrip("/")

    @property
    def app_url(self) -> str:
        """The app's own public address, ending in /. On a hosted hub, where each account has
        its own address, use `app_url_for` instead."""
        return self.app_url_for("")

    def app_url_for(self, account: str) -> str:
        """The app's address for one hub account (its username fills in {account} on a hosted
        hub), ending in /. The base URL may already end in the base path."""
        address = self.base_url.replace("{account}", account).rstrip("/")
        if self.prefix and address.endswith(self.prefix):
            address = address.removesuffix(self.prefix)
        return address + self.base_path

    @property
    def secure_cookies(self) -> bool:
        return self.base_url.startswith("https://")

    @property
    def app_dir(self) -> Path:
        """What belongs to no one account: the data folder itself, or behind StudioHub the
        app's own folder in the hub's data, `_apps/members/`."""
        return self.data_dir / "_apps" / APP_FOLDER if self.hub else self.data_dir

    @property
    def database_path(self) -> Path:
        """The main database: logins, sessions, accounts and their people, API keys."""
        return self.app_dir / "members.db"

    @property
    def accounts_dir(self) -> Path:
        """On its own install: where each account's folder is (behind StudioHub, see place)."""
        return self.data_dir / "accounts"

    @property
    def backup_dir(self) -> Path:
        return self.app_dir / "backups"

    def place(self, account_id: str, hub_name: str = "") -> Place:
        """Where an account's data is. Behind StudioHub that's the hub account's folder, by its
        username (`hub_name`, which tenancy.place looks up), never by anything in a request."""
        valid_account_id(account_id)
        if not self.hub:
            return Place(
                account_id=account_id,
                folder=self.accounts_dir / account_id,
                public_base=f"{self.app_url}a/{account_id}/my",
                app_url=self.app_url,
                backup_dir=self.backup_dir,
            )
        if not ACCOUNT_NAME.match(hub_name):
            raise ValueError(f"Not a StudioHub account name: {hub_name!r}")
        folder = self.data_dir / hub_name / APP_FOLDER
        address = self.app_url_for(hub_name)
        return Place(
            account_id=account_id,
            folder=folder,
            public_base=f"{address}my",
            app_url=address,
            backup_dir=folder / "backups",
        )

    @classmethod
    def from_env(cls) -> Settings:
        hub = _flag("STUDIO_HUB")
        base_path = (
            os.environ.get("STUDIO_BASE_PATH", f"/{APP_FOLDER}") if hub else os.environ.get("MEMBERS_BASE_PATH", "/")
        )
        return cls(
            data_dir=Path(os.environ.get("MEMBERS_DATA_DIR", "./data")).resolve(),
            base_url=os.environ.get("MEMBERS_BASE_URL", "http://localhost:8080").rstrip("/"),
            base_path=normalise_base_path(base_path),
            web_dir=Path(os.environ.get("MEMBERS_WEB_DIR", str(_REPO_WEB))).resolve(),
            run_worker=os.environ.get("MEMBERS_WORKER", "1") == "1",
            frame_ancestors=os.environ.get("MEMBERS_FRAME_ANCESTORS", "'self'").strip() or "'self'",
            hub=hub,
            gateway_ips=tuple(ip.strip() for ip in os.environ.get("STUDIO_GATEWAY_IPS", "").split(",") if ip.strip()),
            hub_url=os.environ.get("STUDIO_HUB_URL", "").strip().rstrip("/"),
            app_credential=os.environ.get("STUDIO_APP_CREDENTIAL", "").strip(),
        )


def _flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")
