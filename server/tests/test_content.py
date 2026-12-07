"""0.4 and 0.5: pages and previews, files and downloads."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from studioapps.members import content, storage
from studioapps.members.config import Settings

from .conftest import account_db, give, sign_in


def made(r: Any) -> dict[str, Any]:
    assert r.status_code in (200, 201), r.text
    result: dict[str, Any] = r.json()
    return result


def upload(
    client: TestClient, auth: dict[str, str], name: str = "book.pdf", data: bytes = b"%PDF-1", **extra: Any
) -> Any:
    up = made(client.post("/api/v1/files/uploads", json={"filename": name, "size": len(data), **extra}, headers=auth))
    assert client.put(f"/api/v1{up['url']}", content=data, headers=auth).status_code == 204
    return made(client.post(f"/api/v1/files/uploads/{up['id']}/complete", headers=auth))


def unlock(client: TestClient, auth: dict[str, str], product: dict[str, Any], *things: tuple[str, str]) -> None:
    body = {"unlocks": [{"kind": k, "target_id": t} for k, t in things]}
    made(client.put(f"/api/v1/products/{product['id']}/unlocks", json=body, headers=auth))


@pytest.fixture
def course(client: TestClient, auth: dict[str, str], product: Any) -> dict[str, Any]:
    circle = product("The Circle", type="membership")
    col = made(client.post("/api/v1/collections", json={"title": "Starting out"}, headers=auth))
    pages = []
    for n in range(1, 6):
        body = {
            "title": f"Page {n}",
            "body": f"Words of page **{n}** <script>x</script>",
            "preview": n == 1,
            "status": "published",
        }
        pages.append(made(client.post(f"/api/v1/collections/{col['id']}/items", json=body, headers=auth)))
    unlock(client, auth, circle, ("collection", col["id"]))
    return {"product": circle, "collection": col, "pages": pages}


def test_pages_open_for_those_who_have_them(
    client: TestClient, settings: Settings, auth: dict[str, str], member: Any, course: Any
) -> None:
    sam, _ = member(), member("pat@example.com")
    give(client, auth, sam, course["product"])
    first, second = course["pages"][:2]
    # Logged out: page 1 is a preview; page 2 asks them to sign in.
    page = client.get(f"/my/preview/{first['id']}").text
    assert "page <strong>1</strong>" in page and "Join The Circle to continue" in page and "<script>x" not in page
    assert "/signin" in client.get(f"/my/preview/{second['id']}", follow_redirects=True).url.path
    # Sam has it.
    sign_in(client, settings)
    assert "Page 5" in client.get("/my/p/the-circle").text
    page = client.get(f"/my/read/{second['id']}").text
    assert "page <strong>2</strong>" in page and f"/my/read/{first['id']}" in page
    # Pat doesn't.
    client.cookies.clear()
    sign_in(client, settings, "pat@example.com")
    locked = client.get(f"/my/read/{second['id']}")
    assert locked.status_code == 403 and "Included in The Circle" in locked.text and "Words of" not in locked.text
    assert client.get("/my/p/the-circle").status_code == 404
    # A draft is nobody's.
    client.put(f"/api/v1/items/{second['id']}", json={"title": "Page 2", "status": "draft"}, headers=auth)
    assert client.get(f"/my/read/{second['id']}").status_code == 404


def test_ordering_pages(client: TestClient, auth: dict[str, str], course: Any) -> None:
    ids = [p["id"] for p in course["pages"]]
    url = f"/api/v1/collections/{course['collection']['id']}"
    assert client.put(f"{url}/order", json={"ids": ids[::-1]}, headers=auth).status_code == 204
    assert [i["id"] for i in client.get(url, headers=auth).json()["items"]] == ids[::-1]
    assert client.put(f"{url}/order", json={"ids": ids[:2]}, headers=auth).status_code == 409


@pytest.mark.parametrize(
    ("url", "player"),
    [
        ("https://vimeo.com/123456", "https://player.vimeo.com/video/123456"),
        ("https://vimeo.com/123456/abc9f", "https://player.vimeo.com/video/123456?h=abc9f"),
        ("https://player.vimeo.com/video/99?h=aa11&x=1", "https://player.vimeo.com/video/99?h=aa11"),
        ("https://vimeo.com/channels/staff/123", "https://player.vimeo.com/video/123"),
        ("https://www.youtube.com/watch?v=dQw4w9WgXcQ", "https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ"),
        ("https://youtu.be/dQw4w9WgXcQ?t=3", "https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ"),
        ("https://iframe.mediadelivery.net/play/12/0a1b2c3d-0000-4000-8000-123456789abc",
         "https://iframe.mediadelivery.net/embed/12/0a1b2c3d-0000-4000-8000-123456789abc"),
        ("https://evil.example/123", None),
        ("javascript:alert(1)//vimeo.com/1", None),
        ('https://vimeo.com/1/"onload=x', "https://player.vimeo.com/video/1"),
    ],
)  # fmt: skip
def test_video_links(url: str, player: str | None) -> None:
    assert content.embed(url) == player


def test_files_are_downloaded_by_those_who_have_them(
    client: TestClient, settings: Settings, auth: dict[str, str], member: Any, product: Any, monkeypatch: Any
) -> None:
    book = upload(client, auth, "The book (é).pdf", b"%PDF-" + b"x" * 5000)
    handbook = product("Handbook")
    unlock(client, auth, handbook, ("file", book["id"]))
    sam = member()
    sign_in(client, settings)
    assert client.get(f"/my/download/{book['id']}").status_code == 403
    give(client, auth, sam, handbook)
    assert "The book" in client.get("/my/p/handbook").text
    r = client.get(f"/my/download/{book['id']}", follow_redirects=False)
    link = r.headers["location"]
    got = client.get(link)
    assert got.content.startswith(b"%PDF-") and "attachment" in got.headers["content-disposition"]
    assert "inline" in client.get(f"/my/download/{book['id']}?view=1").headers["content-disposition"]
    # A changed link, or one over 15 minutes old, is no use.
    assert client.get(link[:-2] + "xx").status_code == 410
    import time

    later = time.time() + 16 * 60
    monkeypatch.setattr(storage.time, "time", lambda: later)
    assert client.get(link).status_code == 410
    monkeypatch.undo()
    # A new version replaces it for everyone.
    again = upload(client, auth, "book2.pdf", b"%PDF-two", file_id=book["id"])
    assert again["id"] == book["id"] and again["versions"] == 2
    assert client.get(f"/my/download/{book['id']}").content == b"%PDF-two"
    # Limits.
    client.patch(f"/api/v1/products/{handbook['id']}", json={"max_downloads": 3}, headers=auth)
    assert client.get(f"/my/download/{book['id']}").status_code == 403
    client.patch(f"/api/v1/products/{handbook['id']}", json={"max_downloads": 0, "download_days": 5}, headers=auth)
    assert client.get(f"/my/download/{book['id']}").status_code == 200
    account_db(settings).execute("UPDATE grants SET starts_at = '2020-01-01T00:00:00Z'")
    assert client.get(f"/my/download/{book['id']}").status_code == 403
    # Deleted: gone from disk too.
    assert client.delete(f"/api/v1/files/{book['id']}", headers=auth).status_code == 204
    assert client.get(f"/my/download/{book['id']}").status_code == 403
    assert not [p for p in settings.data_dir.rglob("files/**/*") if p.is_file()]


def test_files_attached_to_pages(
    client: TestClient, settings: Settings, auth: dict[str, str], member: Any, course: Any
) -> None:
    sheet = upload(client, auth, "sheet.pdf")
    page = course["pages"][0]  # the preview
    body = {"title": "Page 1", "preview": True, "status": "published", "file_ids": [sheet["id"]]}
    made(client.put(f"/api/v1/items/{page['id']}", json=body, headers=auth))
    assert "sheet.pdf" not in client.get(f"/my/preview/{page['id']}").text
    give(client, auth, member(), course["product"])
    sign_in(client, settings)
    assert "sheet.pdf" in client.get(f"/my/read/{page['id']}").text
    assert client.get(f"/my/download/{sheet['id']}").status_code == 200


def test_pictures_in_pages(client: TestClient, auth: dict[str, str], course: Any) -> None:
    bad = client.post("/api/v1/files/uploads", json={"filename": "x.svg", "size": 3, "picture": True}, headers=auth)
    assert bad.status_code == 422
    pic = upload(client, auth, "cat.png", b"\x89PNG", picture=True)
    page = course["pages"][0]
    body = {"title": "P", "body": f"![Cat](pic/{pic['id']})", "preview": True, "status": "published"}
    client.put(f"/api/v1/items/{page['id']}", json=body, headers=auth)
    assert f'src="/my/pic/{pic["id"]}"' in client.get(f"/my/preview/{page['id']}").text
    assert client.get(f"/my/pic/{pic['id']}").headers["content-type"] == "image/png"
    private = upload(client, auth, "private.png", b"\x89PNG")
    assert client.get(f"/my/pic/{private['id']}").status_code == 404


def test_uploads_must_arrive_whole(client: TestClient, auth: dict[str, str]) -> None:
    up = made(client.post("/api/v1/files/uploads", json={"filename": "a.zip", "size": 10}, headers=auth))
    assert client.post(f"/api/v1/files/uploads/{up['id']}/complete", headers=auth).status_code == 409
    assert client.put(f"/api/v1{up['url']}", content=b"x" * 11, headers=auth).status_code == 413
    client.put(f"/api/v1{up['url']}", content=b"x" * 9, headers=auth)
    assert client.post(f"/api/v1/files/uploads/{up['id']}/complete", headers=auth).status_code == 409
    assert client.post("/api/v1/files/uploads", json={"filename": "../x", "size": 1}, headers=auth).status_code == 422


S3 = {"endpoint": "https://abc.r2.cloudflarestorage.com", "bucket": "members", "access_key": "AK", "secret_key": "SK"}


class PretendS3:
    """Just enough of S3, and it notes what it's asked."""

    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        assert "X-Amz-Signature" in str(request.url)
        key = request.url.path
        if request.method == "PUT":
            self.objects[key] = request.read()
        elif request.method == "DELETE":
            self.objects.pop(key, None)
            return httpx.Response(204)
        elif key not in self.objects:
            return httpx.Response(404)
        return httpx.Response(200, headers={"content-length": str(len(self.objects[key]))})


@pytest.fixture
def s3(monkeypatch: Any) -> PretendS3:
    pretend = PretendS3()
    monkeypatch.setattr(storage, "transport", httpx.MockTransport(pretend))
    return pretend


def test_files_on_r2(
    client: TestClient, settings: Settings, auth: dict[str, str], member: Any, product: Any, s3: PretendS3
) -> None:
    assert client.post("/api/v1/settings/files/test", json=S3, headers=auth).json()["ok"] is True
    saved = made(client.put("/api/v1/settings/files", json=S3, headers=auth))
    assert saved["configured"] and "SK" not in str(saved)
    up = made(client.post("/api/v1/files/uploads", json={"filename": "big.zip", "size": 4}, headers=auth))
    assert up["direct"] and up["url"].startswith(S3["endpoint"] + "/members/acc_")
    assert httpx.Client(transport=httpx.MockTransport(s3)).put(up["url"], content=b"1234").status_code == 200
    big = made(client.post(f"/api/v1/files/uploads/{up['id']}/complete", headers=auth))
    p = product()
    unlock(client, auth, p, ("file", big["id"]))
    give(client, auth, member(), p)
    sign_in(client, settings)
    r = client.get(f"/my/download/{big['id']}", follow_redirects=False)
    assert "X-Amz-Expires=900" in r.headers["location"] and "big.zip" in r.headers["location"]
    client.delete(f"/api/v1/files/{big['id']}", headers=auth)
    assert not s3.objects


def test_signed_links_match_amazons_own() -> None:
    """The same link, signed by Amazon's library."""
    from unittest import mock

    from botocore.auth import S3SigV4QueryAuth
    from botocore.awsrequest import AWSRequest
    from botocore.credentials import Credentials

    at = datetime(2026, 12, 7, 1, 2, 3, tzinfo=UTC)
    params = {"response-content-disposition": "attachment; filename=\"a b.pdf\"; filename*=UTF-8''%C3%A9.pdf"}
    ours = storage.presign(storage.S3Settings(**S3), "GET", "acc_1/fvr 1é", 900, params, at)
    request = AWSRequest("GET", S3["endpoint"] + "/members/acc_1/fvr%201%C3%A9", params=params)
    target = "botocore.auth.get_current_datetime"
    with mock.patch(target, lambda remove_tzinfo=True: at.replace(tzinfo=None) if remove_tzinfo else at):
        S3SigV4QueryAuth(Credentials("AK", "SK"), "s3", "auto", expires=900).add_auth(request)
    assert ours.rpartition("=")[2] == request.url.rpartition("=")[2]
