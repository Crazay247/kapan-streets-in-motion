import json

import library.manifest as manifest_module
from library.manifest import (ManifestStore, default_manifest, manifest_key,
                              save_manifest, strip_for_client)
from library.storage import LocalStorage


def test_default_manifest_shape():
    data = default_manifest()
    assert data["v"] == 1 and data["items"] == {} and data["showcases"] == {}
    assert data["thesis"]["chapters"] == [] and data["audit"] == []


def test_manifest_round_trip_and_key(tmp_path):
    store = LocalStorage(tmp_path)
    data = default_manifest()
    data["items"]["itm_1"] = {"id": "itm_1", "title": "One"}
    save_manifest(store, data)
    assert manifest_key().endswith("/meta/library.json")
    assert ManifestStore(store).read()["items"]["itm_1"]["title"] == "One"


def test_client_payload_hides_keys_and_share_hashes(tmp_path):
    data = default_manifest()
    data["items"]["itm_1"] = {"id": "itm_1", "key": "thesis/files/x", "title": "One"}
    data["showcases"]["shw_1"] = {"id": "shw_1", "shares": [{"id": "shr_1", "token_sha256": "abc"}]}
    clean = strip_for_client(data)
    assert "key" not in clean["items"]["itm_1"]
    assert "token_sha256" not in clean["showcases"]["shw_1"]["shares"][0]


def test_audit_is_capped_at_300(tmp_path):
    store = ManifestStore(LocalStorage(tmp_path))
    for n in range(305):
        store.audit("login", f"n={n}")
    assert len(store.read()["audit"]) == 300
    assert store.read()["audit"][-1]["detail"] == "n=304"


def test_failed_save_keeps_the_previous_state(tmp_path, monkeypatch):
    storage = LocalStorage(tmp_path)
    store = ManifestStore(storage)
    store.mutate(lambda d: d["items"].update({"itm_1": {"id": "itm_1"}}))
    def boom(*args, **kwargs):
        raise OSError("storage down")
    monkeypatch.setattr(storage, "put", boom)
    try:
        store.mutate(lambda d: d["items"].update({"itm_2": {"id": "itm_2"}}))
    except OSError:
        pass
    assert list(store.read()["items"]) == ["itm_1"]


# --- Extra coverage for the review focus and the cache/audit contract ---


def test_read_returns_a_deep_copy(tmp_path):
    store = ManifestStore(LocalStorage(tmp_path))
    store.read()["items"]["itm_x"] = {"id": "itm_x"}
    assert store.read()["items"] == {}


def test_mutate_persists_updates_timestamp_and_returns_the_new_state(tmp_path):
    storage = LocalStorage(tmp_path)
    store = ManifestStore(storage)
    assert store.read()["updated_at"] == ""
    result = store.mutate(lambda d: d["collections"].update({"col_1": {"id": "col_1"}}))
    assert result["updated_at"]
    assert result["collections"]["col_1"]["id"] == "col_1"
    assert ManifestStore(storage).read()["collections"]["col_1"]["id"] == "col_1"


def test_failed_save_is_never_written_through(tmp_path, monkeypatch):
    """The failed mutation must not reach storage either: a reload of the
    stored manifest still shows the previous version."""
    storage = LocalStorage(tmp_path)
    store = ManifestStore(storage)
    store.mutate(lambda d: d["items"].update({"itm_1": {"id": "itm_1"}}))
    real_put = storage.put
    attempts = []

    def failing(key, fileobj, size, content_type):
        attempts.append(key)
        raise OSError("storage down")

    monkeypatch.setattr(storage, "put", failing)
    try:
        store.mutate(lambda d: d["items"].update({"itm_2": {"id": "itm_2"}}))
    except OSError:
        pass
    assert len(attempts) == 2  # one try + one retry, then the request fails
    monkeypatch.setattr(storage, "put", real_put)
    assert list(ManifestStore(storage).read()["items"]) == ["itm_1"]
    assert list(store.read()["items"]) == ["itm_1"]


def test_save_manifest_retries_once_then_succeeds(tmp_path, monkeypatch):
    storage = LocalStorage(tmp_path)
    real_put = storage.put
    calls = []

    def flaky(key, fileobj, size, content_type):
        calls.append(key)
        if len(calls) == 1:
            raise OSError("transient")
        real_put(key, fileobj, size, content_type)

    monkeypatch.setattr(storage, "put", flaky)
    save_manifest(storage, default_manifest())
    assert len(calls) == 2
    assert ManifestStore(storage).read()["v"] == 1


def test_audit_write_through_is_throttled_and_mutate_flushes(tmp_path, monkeypatch):
    storage = LocalStorage(tmp_path)
    store = ManifestStore(storage)
    writes = []
    real_put = storage.put

    def counting_put(key, fileobj, size, content_type):
        writes.append(key)
        real_put(key, fileobj, size, content_type)

    monkeypatch.setattr(storage, "put", counting_put)
    now = [1000.0]
    monkeypatch.setattr(manifest_module.time, "monotonic", lambda: now[0])

    store.audit("login")          # first audit writes through
    assert len(writes) == 1
    store.audit("login")          # inside the 15 s window: memory only
    assert len(writes) == 1
    now[0] += 16
    store.audit("login")          # window elapsed: writes again
    assert len(writes) == 2
    store.audit("login")          # throttled again
    assert len(writes) == 2
    store.mutate(lambda d: d["collections"].update({"col_1": {"id": "col_1"}}))
    assert len(writes) == 3       # the mutation flushes the pending audit line
    reloaded = ManifestStore(storage).read()
    assert len(reloaded["audit"]) == 4
    assert reloaded["collections"]["col_1"]["id"] == "col_1"


def test_client_payload_truncates_audit_and_leaves_source_intact():
    data = default_manifest()
    data["audit"] = [{"action": str(n)} for n in range(60)]
    data["items"]["itm_1"] = {"id": "itm_1", "key": "thesis/files/x"}
    clean = strip_for_client(data, audit_limit=5)
    assert [entry["action"] for entry in clean["audit"]] == ["55", "56", "57", "58", "59"]
    assert data["items"]["itm_1"]["key"] == "thesis/files/x"
    assert len(data["audit"]) == 60


def test_saved_manifest_is_utf8_json_with_a_non_ascii_title(tmp_path):
    storage = LocalStorage(tmp_path)
    data = default_manifest()
    data["items"]["itm_1"] = {"id": "itm_1", "title": "नेपाली शीर्षक"}
    save_manifest(storage, data)
    raw = (tmp_path / manifest_key()).read_bytes()
    assert json.loads(raw.decode("utf-8"))["items"]["itm_1"]["title"] == "नेपाली शीर्षक"
    assert "\\u" not in raw.decode("utf-8")  # ensure_ascii=False keeps real UTF-8
