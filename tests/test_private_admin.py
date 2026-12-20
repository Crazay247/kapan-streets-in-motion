"""Security tests for the private thesis archive (/admin, website/admin.py).

Every test pins one promise of the security model: fail-closed without
configuration, lockout, cookie flags, CSRF, path containment, safe serving
of uploads, and a working upload/download/delete round trip.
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


def test_fails_closed_without_configuration(client, admin, monkeypatch):
    monkeypatch.delenv("THESIS_ADMIN_PASSWORD_HASH", raising=False)
    monkeypatch.delenv("THESIS_ARCHIVE_DIR", raising=False)
    assert client.get("/admin").status_code == 404
    assert login(client).status_code == 404
    assert client.get("/admin/api/files").status_code == 404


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
    res = client.post("/admin/api/mkdir", json={"path": "notes"})
    assert res.status_code == 403
    res = client.post("/admin/api/mkdir", json={"path": "notes"},
                      headers={"X-Thesis-Admin": "1", "Origin": "https://evil.example"})
    assert res.status_code == 403
    res = client.post("/admin/api/mkdir", json={"path": "notes"}, headers=CSRF)
    assert res.status_code == 200


def test_unauthenticated_requests_are_refused(archive, client):
    assert client.get("/admin/api/files").status_code == 401
    assert client.post("/admin/api/mkdir", json={"path": "x"}, headers=CSRF).status_code == 401


def test_upload_download_delete_round_trip(archive, client):
    login(client)
    payload = b"%PDF-1.7\nprivate thesis chapter\n"
    res = client.post("/admin/api/upload?path=&name=chapter 3.pdf",
                      content=payload, headers={**CSRF, "Content-Type": "application/pdf"})
    assert res.status_code == 200, res.text
    listing = client.get("/admin/api/files").json()["entries"]
    assert [e["name"] for e in listing] == ["chapter 3.pdf"]
    got = client.get("/admin/api/download", params={"path": "chapter 3.pdf"})
    assert got.status_code == 200
    assert got.content == payload
    assert got.headers["content-disposition"].startswith("attachment")
    # A verified PDF can be shown inline.
    view = client.get("/admin/api/view", params={"path": "chapter 3.pdf"})
    assert view.status_code == 200 and view.headers["content-type"] == "application/pdf"
    assert client.post("/admin/api/delete", json={"path": "chapter 3.pdf"}, headers=CSRF).status_code == 200
    assert client.get("/admin/api/files").json()["entries"] == []


def test_folders_and_nested_uploads(archive, client):
    login(client)
    assert client.post("/admin/api/mkdir", json={"path": "data"}, headers=CSRF).status_code == 200
    res = client.post("/admin/api/upload?path=data&name=counts.csv",
                      content=b"a,b\n1,2\n", headers={**CSRF, "Content-Type": "text/csv"})
    assert res.status_code == 200
    entries = client.get("/admin/api/files", params={"path": "data"}).json()["entries"]
    assert [e["name"] for e in entries] == ["counts.csv"]


@pytest.mark.parametrize("bad", ["../outside.txt", "..\\outside.txt", "/etc/passwd",
                                "data/../../outside.txt", ".secret", "data/.hidden"])
def test_path_traversal_and_hidden_entries_are_refused(archive, client, bad):
    (archive.parent / "outside.txt").write_text("secret", encoding="utf-8")
    login(client)
    assert client.get("/admin/api/download", params={"path": bad}).status_code in (400, 404)
    assert client.get("/admin/api/files", params={"path": bad}).status_code in (400, 404)


def test_symlinks_are_refused(archive, client):
    outside = archive.parent / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    link = archive / "sneaky.txt"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("symlinks need developer mode on this Windows account")
    login(client)
    assert client.get("/admin/api/download", params={"path": "sneaky.txt"}).status_code == 400
    assert client.get("/admin/api/files").json()["entries"] == []


def test_html_uploads_can_never_run_as_a_page(archive, client):
    login(client)
    evil = b"<script>alert(1)</script>"
    assert client.post("/admin/api/upload?path=&name=evil.html",
                       content=evil, headers={**CSRF, "Content-Type": "text/html"}).status_code == 200
    got = client.get("/admin/api/download", params={"path": "evil.html"})
    assert got.headers["content-type"].startswith("application/octet-stream")
    assert got.headers["content-disposition"].startswith("attachment")
    # Inline view is refused for it...
    assert client.get("/admin/api/view", params={"path": "evil.html"}).status_code == 400
    # ...and a fake PDF (wrong magic bytes) is demoted to a download.
    assert client.post("/admin/api/upload?path=&name=fake.pdf",
                       content=evil, headers={**CSRF, "Content-Type": "application/pdf"}).status_code == 200
    fake = client.get("/admin/api/view", params={"path": "fake.pdf"})
    assert fake.headers["content-type"].startswith("application/octet-stream")
    assert fake.headers["content-disposition"].startswith("attachment")


def test_upload_size_cap(archive, client, monkeypatch):
    monkeypatch.setenv("THESIS_ADMIN_MAX_UPLOAD_MB", "0.001")
    login(client)
    res = client.post("/admin/api/upload?path=&name=big.bin",
                      content=b"x" * 4096, headers=CSRF)
    assert res.status_code == 413
    assert client.get("/admin/api/files").json()["entries"] == []


def test_duplicate_upload_is_refused(archive, client):
    login(client)
    assert client.post("/admin/api/upload?path=&name=same.txt", content=b"one", headers=CSRF).status_code == 200
    assert client.post("/admin/api/upload?path=&name=same.txt", content=b"one", headers=CSRF).status_code == 409


def test_admin_page_carries_security_headers(archive, client):
    res = client.get("/admin")
    assert res.status_code == 200
    csp = res.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in csp
    assert "script-src 'self'" in csp and "unsafe-inline" not in csp
    assert res.headers["x-frame-options"] == "DENY"
    assert res.headers["x-content-type-options"] == "nosniff"
    assert res.headers["cache-control"] == "no-store"


def test_audit_log_records_actions_outside_the_archive(archive, client):
    login(client)
    client.post("/admin/api/mkdir", json={"path": "evidence"}, headers=CSRF)
    log = archive.parent / (archive.name + "_audit.log")
    assert log.is_file()
    text = log.read_text(encoding="utf-8")
    assert '"action": "login"' in text
    assert '"action": "mkdir"' in text
    # The log is never inside the browsable archive.
    assert not any(p.name.endswith("_audit.log") for p in archive.rglob("*"))
