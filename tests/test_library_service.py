import hashlib
import io
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import pytest
from library.service import Library, LibraryError, UNFILED_ID
from library.storage import LocalStorage

@pytest.fixture()
def lib(tmp_path):
    return Library(LocalStorage(tmp_path))

def upload(lib, name="chapter.pdf", data=b"%PDF-1.7\nx\n"):
    return lib.upload(name, io.BytesIO(data), "application/pdf", max_bytes=10_000_000)

def test_upload_hashes_and_deduplicates(lib):
    item = upload(lib)
    assert item["sha256"] and item["key"].startswith("thesis/files/")
    with pytest.raises(LibraryError) as err:
        upload(lib, name="copy.pdf")
    assert err.value.status == 409 and item["title"] in err.value.detail

def test_edit_and_delete(lib):
    item = upload(lib)
    edited = lib.edit_item(item["id"], {"title": "Chapter 3", "tags": ["draft"]})
    assert edited["title"] == "Chapter 3" and edited["tags"] == ["draft"]
    lib.delete_item(item["id"])
    assert lib.item(item["id"]) is None
    assert lib.storage.head(item["key"]) is None

def test_delete_collection_moves_items_to_unfiled(lib):
    col = lib.create_collection("Reading")
    item = lib.upload("a.pdf", io.BytesIO(b"%PDF-1.7\na"), "application/pdf",
                      max_bytes=1000, collection=col["id"])
    lib.delete_collection(col["id"])
    assert lib.item(item["id"])["collection"] == UNFILED_ID

def test_share_token_is_stored_hashed_and_revocable(lib):
    shw = lib.save_showcase({"title": "Review", "subtitle": "",
                             "sections": [{"heading": "One", "note": "", "item_ids": []}]})
    meta, token = lib.create_share(shw["id"], days=7, allow_download=True)
    assert meta["token_sha256"] not in str(lib.snapshot())
    assert lib.find_share(token)[1]["id"] == meta["id"]
    lib.revoke_share(shw["id"], meta["id"])
    assert lib.find_share(token) is None

def test_expired_share_is_not_found(lib):
    shw = lib.save_showcase({"title": "Review", "sections": []})
    meta, token = lib.create_share(shw["id"], days=1)
    lib.manifest.mutate(lambda d: d["showcases"][shw["id"]]["shares"][0].update(
        {"expires_at": "2000-01-01T00:00:00+00:00"}))
    assert lib.find_share(token) is None

def test_upload_many_is_idempotent(lib, tmp_path):
    from library.service import UploadSpec
    src = tmp_path / "a.pdf"
    src.write_bytes(b"%PDF-1.7\na")
    spec = [UploadSpec(filename="a.pdf", source_path=src,
                       collection="col_reports", type="report")]
    assert lib.upload_many(spec)["added"]
    assert lib.upload_many(spec)["added"] == []
    assert lib.upload_many(spec)["skipped"]

def test_stream_failure_leaves_no_entry(lib):
    class Boom:
        def read(self, n=-1):
            raise OSError("connection dropped")
    with pytest.raises(OSError):
        lib.upload("broken.pdf", Boom(), "application/pdf", max_bytes=1000)
    assert lib.snapshot()["items"] == []


# --- Extra coverage for the review focus ---


def _stored_files(root):
    return [p for p in root.rglob("*") if p.is_file() and p.name != "library.json"]


def test_oversized_upload_is_refused_and_leaves_nothing(lib, tmp_path):
    with pytest.raises(LibraryError) as err:
        lib.upload("big.pdf", io.BytesIO(b"x" * 64), "application/pdf", max_bytes=10)
    assert err.value.status == 413
    assert lib.snapshot()["items"] == []
    assert _stored_files(tmp_path) == []


def test_interrupted_stream_leaves_no_storage_object(lib, tmp_path):
    class HalfThenBoom:
        def __init__(self):
            self.calls = 0

        def read(self, n=-1):
            self.calls += 1
            if self.calls == 1:
                return b"%PDF-1.7\npartial"
            raise OSError("connection dropped")

    with pytest.raises(OSError):
        lib.upload("broken.pdf", HalfThenBoom(), "application/pdf", max_bytes=1000)
    assert lib.snapshot()["items"] == []
    assert _stored_files(tmp_path) == []


def test_failed_manifest_write_removes_the_uploaded_object(lib, tmp_path, monkeypatch):
    def boom(fn):
        raise OSError("manifest storage down")

    monkeypatch.setattr(lib.manifest, "mutate", boom)
    with pytest.raises(OSError):
        lib.upload("x.pdf", io.BytesIO(b"%PDF-1.7\nx"), "application/pdf", max_bytes=1000)
    sha = hashlib.sha256(b"%PDF-1.7\nx").hexdigest()
    assert lib.storage.head(f"thesis/files/{sha}/x.pdf") is None
    assert _stored_files(tmp_path) == []


def test_upload_many_never_aborts_the_batch(lib, tmp_path):
    from library.service import UploadSpec

    good = tmp_path / "good.pdf"
    good.write_bytes(b"%PDF-1.7\ngood")
    missing = tmp_path / "missing.pdf"
    specs = [
        UploadSpec(filename="missing.pdf", source_path=missing,
                   collection="col_reports", type="report"),
        UploadSpec(filename="good.pdf", source_path=good,
                   collection="col_reports", type="report"),
        UploadSpec(filename="good-again.pdf", source_path=good,
                   collection="col_reports", type="report"),
    ]
    result = lib.upload_many(specs)
    assert [item["filename"] for item in result["added"]] == ["good.pdf"]
    assert len(result["failed"]) == 1 and result["failed"][0]["filename"] == "missing.pdf"
    assert len(result["skipped"]) == 1
    assert result["skipped"][0]["id"] == result["added"][0]["id"]
    assert len(lib.snapshot()["items"]) == 1


def test_upload_many_records_the_source_and_collection(lib, tmp_path):
    from library.service import UploadSpec

    src = tmp_path / "notes.txt"
    src.write_bytes(b"hello notes")
    added = lib.upload_many(
        [UploadSpec(filename="notes.txt", source_path=src, collection="col_notes", type="note")]
    )["added"]
    assert added[0]["collection"] == "col_notes" and added[0]["type"] == "note"
    assert str(src) in added[0]["source"]


def test_unfiled_collection_cannot_be_deleted(lib):
    with pytest.raises(LibraryError) as err:
        lib.delete_collection(UNFILED_ID)
    assert err.value.status == 400
    assert "Unfiled" in err.value.detail


def test_unknown_ids_raise_not_found(lib):
    for call in (
        lambda: lib.edit_item("itm_nope", {"title": "x"}),
        lambda: lib.delete_item("itm_nope"),
        lambda: lib.update_collection("col_nope", {"name": "x"}),
        lambda: lib.delete_collection("col_nope"),
        lambda: lib.delete_showcase("shw_nope"),
        lambda: lib.create_share("shw_nope"),
        lambda: lib.revoke_share("shw_nope", "shr_nope"),
    ):
        with pytest.raises(LibraryError) as err:
            call()
        assert err.value.status == 404


def test_share_expiry_is_clamped_and_unknown_token_is_none(lib):
    shw = lib.save_showcase({"title": "Review", "sections": []})
    short, _ = lib.create_share(shw["id"], days=0)
    long, _ = lib.create_share(shw["id"], days=500)
    created = datetime.fromisoformat(short["created_at"])
    assert datetime.fromisoformat(short["expires_at"]) - created <= timedelta(days=1)
    assert datetime.fromisoformat(long["expires_at"]) - created <= timedelta(days=90)
    assert datetime.fromisoformat(long["expires_at"]) - created > timedelta(days=89)
    assert lib.find_share("not-a-real-token") is None
    assert lib.find_share("") is None


def test_touch_share_counts_views(lib):
    shw = lib.save_showcase({"title": "Review", "sections": []})
    meta, token = lib.create_share(shw["id"])
    lib.touch_share(shw["id"], meta["id"])
    lib.touch_share(shw["id"], meta["id"])
    found = lib.find_share(token)[1]
    assert found["views"] == 2 and found["last_viewed_at"]


def test_snapshot_lists_are_sorted_and_stripped(lib):
    first = upload(lib, name="a.pdf", data=b"%PDF-1.7\na")
    second = upload(lib, name="b.pdf", data=b"%PDF-1.7\nb")
    lib.manifest.mutate(lambda d: (
        d["items"][first["id"]].update({"added_at": "2026-01-01T00:00:00+00:00"}),
        d["items"][second["id"]].update({"added_at": "2026-02-01T00:00:00+00:00"}),
    ))
    snap = lib.snapshot()
    assert [item["id"] for item in snap["items"]] == [second["id"], first["id"]]
    assert all("key" not in item for item in snap["items"])
    ids = [col["id"] for col in snap["collections"]]
    assert UNFILED_ID in ids
    assert ids.index("col_refs") < ids.index(UNFILED_ID)
    assert snap["storage"]["kind"] == "local"
    assert "target" in snap["storage"]


def test_default_collections_are_seeded_once_and_deletable(lib):
    snap = lib.snapshot()
    assert [col["id"] for col in snap["collections"]] == [
        "col_refs", "col_studypapers", "col_figures", "col_demofigures",
        "col_reports", "col_extras", "col_notes", "col_docs", "col_data",
        "col_unfiled",
    ]
    lib.delete_collection("col_refs")
    assert "col_refs" not in [col["id"] for col in lib.snapshot()["collections"]]


def test_create_and_update_collection(lib):
    col = lib.create_collection("Reading", "papers to read")
    assert col["id"].startswith("col_")
    renamed = lib.update_collection(col["id"], {"name": "Read later", "description": "x"})
    assert renamed["name"] == "Read later" and renamed["description"] == "x"
    # order is respected by the snapshot
    ordered = [c["id"] for c in lib.snapshot()["collections"]]
    assert ordered.index(col["id"]) == len(ordered) - 2  # just before Unfiled


def test_thesis_round_trip(lib):
    saved = lib.save_thesis({"subtitle": "One street, six walkers",
                             "chapters": [{"id": "ch_1", "title": "Intro"}],
                             "pinned": []})
    assert saved["subtitle"] == "One street, six walkers"
    assert saved["chapters"][0]["title"] == "Intro"
    assert lib.snapshot()["thesis"]["chapters"][0]["id"] == "ch_1"
    with pytest.raises(LibraryError) as err:
        lib.save_thesis({"chapters": "not a list"})
    assert err.value.status == 400


def test_showcase_create_update_and_delete(lib):
    shw = lib.save_showcase({"title": "Review", "sections": [
        {"heading": "One", "item_ids": ["itm_1"]}]})
    assert shw["id"].startswith("shw_") and shw["shares"] == []
    updated = lib.save_showcase({"id": shw["id"], "title": "Review 2", "sections": []})
    assert updated["id"] == shw["id"] and updated["title"] == "Review 2"
    assert lib.snapshot()["showcases"][0]["id"] == shw["id"]
    lib.delete_showcase(shw["id"])
    assert lib.snapshot()["showcases"] == []


def test_concurrent_uploads_are_serialised(lib):
    def do(n):
        return lib.upload(f"f{n}.pdf", io.BytesIO(b"%PDF-1.7\n" + str(n).encode() * 40),
                          "application/pdf", max_bytes=10_000)

    with ThreadPoolExecutor(max_workers=6) as pool:
        items = list(pool.map(do, range(8)))
    assert len({item["id"] for item in items}) == 8
    assert len(lib.snapshot()["items"]) == 8


def test_get_library_is_cached_by_storage_signature(tmp_path, monkeypatch):
    from library.service import get_library, reset_library_for_tests

    for name in ("THESIS_R2_ACCOUNT_ID", "THESIS_R2_ACCESS_KEY_ID",
                 "THESIS_R2_SECRET_ACCESS_KEY", "THESIS_R2_BUCKET",
                 "THESIS_ARCHIVE_DIR"):
        monkeypatch.delenv(name, raising=False)
    reset_library_for_tests()
    try:
        assert get_library() is None
        monkeypatch.setenv("THESIS_ARCHIVE_DIR", str(tmp_path))
        first = get_library()
        assert first is not None and get_library() is first
        reset_library_for_tests()
        second = get_library()
        assert second is not None and second is not first
    finally:
        reset_library_for_tests()


def test_audit_lines_reach_the_manifest(lib):
    lib.audit("upload", "chapter.pdf")
    assert lib.snapshot()["audit"][-1]["action"] == "upload"


def test_keys_are_safe_for_hostile_filenames(lib):
    item = lib.upload("../../etc/passwd.pdf", io.BytesIO(b"%PDF-1.7\nz"),
                      "application/pdf", max_bytes=1000)
    assert item["key"].startswith("thesis/files/")
    assert ".." not in item["key"].split("/")
    assert item["filename"] == "passwd.pdf"
    con = lib.upload("CON.pdf", io.BytesIO(b"%PDF-1.7\nc"),
                     "application/pdf", max_bytes=1000)
    assert con["key"].endswith("/_CON.pdf")
