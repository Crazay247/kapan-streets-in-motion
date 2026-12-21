import io
import pytest
from library.storage import LocalStorage, R2Storage, build_storage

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

@pytest.mark.parametrize("key", ["../escape.txt", "/abs.txt", "a/../../b.txt", "a/C:x.txt", "C:/x.txt"])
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

class _FakeBody:
    def __init__(self, data):
        self._data = data

    def iter_chunks(self, size):
        yield self._data[:size]

    def close(self):
        pass


class _FakeS3:
    """Minimal S3 stand-in that answers 416 for out-of-bounds ranges."""

    def __init__(self, data):
        self._data = data
        self.ranges = []

    def head_object(self, Bucket, Key):
        return {"ContentLength": len(self._data), "ContentType": "text/plain",
                "LastModified": "2026-01-01T00:00:00+00:00"}

    def get_object(self, Bucket, Key, Range=None):
        self.ranges.append(Range)
        data = self._data
        if Range:
            start, end = Range[6:].split("-")
            if int(start) >= len(data):
                raise AssertionError(f"416 InvalidRange would occur for {Range}")
            data = data[int(start):(int(end) + 1 if end else None)]
        return {"Body": _FakeBody(data)}


def test_r2_range_is_clamped_like_local():
    store = R2Storage(account_id="acc", access_key_id="k", secret_access_key="s",
                      bucket="bkt", prefix="thesis")
    store._client = _FakeS3(b"0123456789")
    chunks, info = store.get("thesis/files/x.txt", 2, 99)
    assert b"".join(chunks) == b"23456789"
    assert info.size == 10
    assert store._client.ranges[-1] == "bytes=2-9"
    chunks, info = store.get("thesis/files/x.txt", 10, None)
    assert b"".join(chunks) == b""
    assert info.size == 10
    chunks, info = store.get("thesis/files/x.txt", 99, 100)
    assert b"".join(chunks) == b""
    assert info.size == 10


def test_build_storage_none_without_configuration(monkeypatch):
    for name in ("THESIS_R2_ACCOUNT_ID", "THESIS_R2_ACCESS_KEY_ID",
                 "THESIS_R2_SECRET_ACCESS_KEY", "THESIS_R2_BUCKET", "THESIS_ARCHIVE_DIR"):
        monkeypatch.delenv(name, raising=False)
    assert build_storage() is None
