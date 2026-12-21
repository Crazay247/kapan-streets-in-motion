import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
for path in (str(REPO_ROOT / "website"), str(REPO_ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)

import importlib.util
import pytest

@pytest.fixture()
def api(tmp_path, monkeypatch):
    """Logged-in TestClient over a temporary local archive (no R2)."""
    root = tmp_path / "archive"
    root.mkdir()
    monkeypatch.setenv("THESIS_ARCHIVE_DIR", str(root))
    monkeypatch.setenv("THESIS_ADMIN_USER", "rajay")
    for name in ("THESIS_R2_ACCOUNT_ID", "THESIS_R2_ACCESS_KEY_ID",
                 "THESIS_R2_SECRET_ACCESS_KEY", "THESIS_R2_BUCKET"):
        monkeypatch.delenv(name, raising=False)
    spec = importlib.util.spec_from_file_location(
        "kapan_library_api_server", REPO_ROOT / "website" / "server.py")
    server = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = server
    spec.loader.exec_module(server)
    admin = server.thesis_admin
    monkeypatch.setenv("THESIS_ADMIN_PASSWORD_HASH",
                       admin.hash_password("correct horse", iterations=200_000))
    admin.reset_state_for_tests()
    from library.service import reset_library_for_tests
    reset_library_for_tests()
    from fastapi.testclient import TestClient
    client = TestClient(server.app)
    assert client.post("/admin/api/login",
                       json={"username": "rajay", "password": "correct horse"}).status_code == 200
    yield client, root
