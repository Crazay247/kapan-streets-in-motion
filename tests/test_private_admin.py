"""Security tests for the private thesis archive (/admin, website/admin.py).

Every test pins one promise of the security model: fail-closed without
configuration, lockout, cookie flags, CSRF, safe serving of uploads, and a
working upload/download/delete round trip through the library API.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


def load_server():
    spec = importlib.util.spec_from_file_location(
        "kapan_website_server_admin_test", REPO_ROOT / "website" / "server.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def server():
    return load_server()


@pytest.fixture()
def admin(server):
    return server.thesis_admin


@pytest.fixture()
def archive(tmp_path, admin, monkeypatch):
    root = tmp_path / "thesis-archive"
    root.mkdir()
    monkeypatch.setenv("THESIS_ARCHIVE_DIR", str(root))
    monkeypatch.setenv("THESIS_ADMIN_USER", "rajay")
    # 200k iterations keep the tests quick; verify() honours the stored count.
    monkeypatch.setenv("THESIS_ADMIN_PASSWORD_HASH", admin.hash_password("correct horse", iterations=200_000))
    admin.reset_state_for_tests()
    return root


@pytest.fixture()
def client(server):
    from fastapi.testclient import TestClient
    return TestClient(server.app)


CSRF = {"X-Thesis-Admin": "1"}


def login(client, password="correct horse", username="rajay"):
    return client.post("/admin/api/login", json={"username": username, "password": password})


def upload(client, name="chapter 3.pdf", data=b"%PDF-1.7\nprivate thesis chapter\n",
           content_type="application/pdf"):
    return client.post("/admin/api/upload", params={"name": name},
                       content=data, headers={**CSRF, "Content-Type": content_type})


def test_fails_closed_without_configuration(client, admin, monkeypatch):
    monkeypatch.delenv("THESIS_ADMIN_PASSWORD_HASH", raising=False)
    monkeypatch.delenv("THESIS_ARCHIVE_DIR", raising=False)
    for name in ("THESIS_R2_ACCOUNT_ID", "THESIS_R2_ACCESS_KEY_ID",
                 "THESIS_R2_SECRET_ACCESS_KEY", "THESIS_R2_BUCKET"):
        monkeypatch.delenv(name, raising=False)
    assert client.get("/admin").status_code == 404
    assert login(client).status_code == 404
    assert client.get("/admin/api/library").status_code == 404


def test_login_rejects_wrong_password_and_locks_out(archive, admin, client):
    for _ in range(admin.LOCKOUT_AFTER):
        assert login(client, password="wrong").status_code == 401
    # Locked out now: even the right password waits.
    res = login(client)
    assert res.status_code == 429
    assert res.json()["detail"].startswith("Too many attempts")
    assert client.get("/admin/api/session").json()["authenticated"] is False
    admin.reset_state_for_tests()


def test_login_sets_a_hardened_cookie(archive, client):
    res = login(client)
    assert res.status_code == 200
    cookie = res.headers["set-cookie"]
    assert "HttpOnly" in cookie
    assert "SameSite=strict" in cookie or "SameSite=Strict" in cookie
    assert "Path=/admin" in cookie
    # Secure is added behind HTTPS (the deploy terminates TLS upstream).
    assert "Secure" not in cookie
    assert client.get("/admin/api/session").json()["authenticated"] is True
    https = client.post("/admin/api/login", headers={"X-Forwarded-Proto": "https"},
                        json={"username": "rajay", "password": "correct horse"})
    assert https.status_code == 200
    assert "Secure" in https.headers["set-cookie"]


def test_logout_revokes_the_session(archive, client):
    login(client)
    assert client.post("/admin/api/logout", headers=CSRF).status_code == 200
    assert client.get("/admin/api/session").json()["authenticated"] is False


def test_mutations_require_the_csrf_header(archive, client):
    login(client)
    res = client.post("/admin/api/collections", json={"name": "notes"})
    assert res.status_code == 403
    res = client.post("/admin/api/collections", json={"name": "notes"},
                      headers={"X-Thesis-Admin": "1", "Origin": "https://evil.example"})
    assert res.status_code == 403
    res = client.post("/admin/api/collections", json={"name": "notes"}, headers=CSRF)
    assert res.status_code == 200


def test_unauthenticated_requests_are_refused(archive, client):
    assert client.get("/admin/api/library").status_code == 401
    assert client.post("/admin/api/collections", json={"name": "x"}, headers=CSRF).status_code == 401


def test_upload_download_delete_round_trip(archive, client):
    login(client)
    payload = b"%PDF-1.7\nprivate thesis chapter\n"
    res = upload(client, data=payload)
    assert res.status_code == 200, res.text
    item = res.json()["item"]
    listing = client.get("/admin/api/library").json()["items"]
    assert [e["filename"] for e in listing] == ["chapter 3.pdf"]
    got = client.get(f"/admin/api/items/{item['id']}/file")
    assert got.status_code == 200
    assert got.content == payload
    assert got.headers["content-disposition"].startswith("attachment")
    # A verified PDF can be shown inline.
    view = client.get(f"/admin/api/items/{item['id']}/file", params={"inline": 1})
    assert view.status_code == 200 and view.headers["content-type"] == "application/pdf"
    assert client.post(f"/admin/api/items/{item['id']}/delete", headers=CSRF).status_code == 200
    assert client.get("/admin/api/library").json()["items"] == []


def test_html_uploads_can_never_run_as_a_page(archive, client):
    login(client)
    evil = b"<script>alert(1)</script>"
    assert upload(client, name="evil.html", data=evil, content_type="text/html").status_code == 200
    item = client.get("/admin/api/library").json()["items"][0]
    got = client.get(f"/admin/api/items/{item['id']}/file")
    assert got.headers["content-type"].startswith("application/octet-stream")
    assert got.headers["content-disposition"].startswith("attachment")
    # Inline view is refused for it...
    assert client.get(f"/admin/api/items/{item['id']}/file", params={"inline": 1}).status_code == 400
    # ...and a fake PDF (wrong magic bytes) is demoted to a download.
    fake_bytes = evil + b"<!-- not a pdf -->"
    assert upload(client, name="fake.pdf", data=fake_bytes, content_type="application/pdf").status_code == 200
    fake = [e for e in client.get("/admin/api/library").json()["items"] if e["filename"] == "fake.pdf"][0]
    fake_res = client.get(f"/admin/api/items/{fake['id']}/file", params={"inline": 1})
    assert fake_res.headers["content-type"].startswith("application/octet-stream")
    assert fake_res.headers["content-disposition"].startswith("attachment")


def test_upload_size_cap(archive, client, monkeypatch):
    monkeypatch.setenv("THESIS_ADMIN_MAX_UPLOAD_MB", "0.001")
    login(client)
    res = upload(client, name="big.bin", data=b"x" * 4096)
    assert res.status_code == 413
    assert client.get("/admin/api/library").json()["items"] == []


def test_duplicate_upload_is_refused(archive, client):
    login(client)
    assert upload(client, name="same.txt", data=b"one").status_code == 200
    assert upload(client, name="same.txt", data=b"one").status_code == 409


def test_admin_page_carries_security_headers(archive, client):
    res = client.get("/admin")
    assert res.status_code == 200
    csp = res.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in csp
    assert "script-src 'self'" in csp and "unsafe-inline" not in csp
    assert "font-src 'self'" in csp
    assert res.headers["x-frame-options"] == "DENY"
    assert res.headers["x-content-type-options"] == "nosniff"
    assert res.headers["cache-control"] == "no-store"


def test_gallery_view_and_lightbox_markers(archive, client):
    """Image items render as a thumbnail gallery with a CSP-safe lightbox."""
    res = client.get("/admin")
    page = res.text
    js = client.get("/admin/app.js").text
    css = client.get("/admin/app.css").text
    # Markup: gallery container, mixed-collection files heading and the viewer.
    for token in ('id="galleryWrap"', 'id="gallery"', 'id="filesHead"',
                  'id="lightbox"', 'id="lbImg"', 'id="lbClose"',
                  'id="lbPrev"', 'id="lbNext"', 'id="lbOpen"',
                  'id="lbDownload"', 'id="lbEdit"', 'id="lbDelete"'):
        assert token in page, token
    assert 'style="' not in page  # strict CSP: no inline styles
    # JS: image detection, thumbnail tiles, lazy loading and viewer controls.
    for token in ("isImage", "renderGallery", "openLightbox", "closeLightbox",
                  "stepLightbox", 'setAttribute("loading", "lazy")',
                  "?inline=1", "&thumb=1", "itemUrl(item, true, true)",
                  "ArrowLeft", "ArrowRight", "Escape"):
        assert token in js, token
    # The gallery grid asks for small thumbnails; the lightbox keeps the original.
    assert "img.src = itemUrl(item, true, true);" in js
    assert "img.src = itemUrl(item, true);" in js
    assert ".style" not in js  # CSP: no inline style writes
    # CSS: whole figures stay visible in tiles; the viewer fits the viewport.
    for token in (".gallery", ".g-card", ".g-thumb", "object-fit: contain",
                  ".lightbox", ".lb-shell", ".lb-stage", ".lb-img"):
        assert token in css, token
    # The viewer is fixed to the viewport, so the app column's max-width cap
    # must not clamp it to the sidebar-offset column.
    assert ".appwrap > :not(.lightbox)" in css
    assert ".appwrap > * {" not in css
    assert "max-width: none;" in css.split(".lightbox {", 1)[1].split("}", 1)[0]
    assert "img-src 'self'" in res.headers["content-security-policy"]


def test_admin_fonts_are_self_hosted_and_allowlisted(archive, client):
    res = client.get("/admin/fonts/league-spartan-latin-var.woff2")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("font/woff2")
    assert res.headers["x-content-type-options"] == "nosniff"
    # Retired faces are gone from disk, the allowlist and the CSS.
    for name in ("inter-latin-var.woff2", "poppins-latin-600.woff2",
                 "poppins-latin-700.woff2", "poppins-latin-800.woff2"):
        assert client.get(f"/admin/fonts/{name}").status_code == 404
    # Only the explicit allowlist resolves; nothing outside static/fonts/ leaks.
    assert client.get("/admin/fonts/..%2f..%2fserver.py").status_code == 404
    assert client.get("/admin/fonts/nope.woff2").status_code == 404
    css = client.get("/admin/app.css")
    assert css.status_code == 200
    assert "/admin/fonts/league-spartan-latin-var.woff2" in css.text
    assert "League Spartan" in css.text
    assert "Inter" not in css.text and "Times New Roman" not in css.text
    assert "Poppins" not in css.text and "poppins" not in css.text


def test_audit_log_records_actions_outside_the_archive(archive, client):
    login(client)
    client.post("/admin/api/collections", json={"name": "evidence"}, headers=CSRF)
    log = archive.parent / (archive.name + "_audit.log")
    assert log.is_file()
    text = log.read_text(encoding="utf-8")
    assert '"action": "login"' in text
    assert '"action": "collection_create"' in text
    # The log is never inside the browsable archive.
    assert not any(p.name.endswith("_audit.log") for p in archive.rglob("*"))
