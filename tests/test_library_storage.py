import io
import pytest
from library.storage import LocalStorage, build_storage

def test_local_round_trip_and_range(tmp_path):
    store = LocalStorage(tmp_path)
    payload = bytes(range(256)) * 4
    store.put("thesis/files/aa/x.bin", io.BytesIO(payload), len(payload), "application/octet-stream")
    chunks, info = store.get("thesis/files/aa/x.bin")
    assert b"".join(chunks) == payload
    assert (info.size, info.content_type, info.key) == (1024, "application/octet-stream", "thesis/files/aa/x.bin")
    chunks, info = store.get("thesis/files/aa/x.bin", 10, 19)
    assert b"".join(chunks) == payload[10:20]
    assert info.size == 1024
    assert store.head("thesis/files/aa/x.bin").size == 1024
    store.delete("thesis/files/aa/x.bin")
    assert store.head("thesis/files/aa/x.bin") is None

@pytest.mark.parametrize("key", ["../escape.txt", "/abs.txt", "a/../../b.txt"])
def test_local_storage_refuses_escaping_keys(tmp_path, key):
    with pytest.raises(ValueError):
        LocalStorage(tmp_path).put(key, io.BytesIO(b"x"), 1, "text/plain")

def test_build_storage_prefers_r2(monkeypatch):
    for name in ("THESIS_R2_ACCOUNT_ID", "THESIS_R2_ACCESS_KEY_ID",
                 "THESIS_R2_SECRET_ACCESS_KEY", "THESIS_R2_BUCKET"):
        monkeypatch.setenv(name, "value")
    assert build_storage().kind == "r2"

def test_build_storage_falls_back_to_local(tmp_path, monkeypatch):
    for name in ("THESIS_R2_ACCOUNT_ID", "THESIS_R2_ACCESS_KEY_ID",
                 "THESIS_R2_SECRET_ACCESS_KEY", "THESIS_R2_BUCKET"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("THESIS_ARCHIVE_DIR", str(tmp_path))
    assert build_storage().kind == "local"

def test_build_storage_none_without_configuration(monkeypatch):
    for name in ("THESIS_R2_ACCOUNT_ID", "THESIS_R2_ACCESS_KEY_ID",
                 "THESIS_R2_SECRET_ACCESS_KEY", "THESIS_R2_BUCKET", "THESIS_ARCHIVE_DIR"):
        monkeypatch.delenv(name, raising=False)
    assert build_storage() is None
