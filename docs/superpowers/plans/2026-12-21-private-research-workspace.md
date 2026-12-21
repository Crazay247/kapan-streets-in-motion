# Private Research Workspace Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the login-only `/admin` into a private research workspace — library, figure gallery with three live charts, curated thesis page, showcases with presentation mode and expiring read-only share links — backed by Cloudflare R2 (local disk for tests/dev).

**Architecture:** One FastAPI app. A new `website/library/` package holds the storage interface (`R2Storage` | `LocalStorage`), a single cached `library.json` manifest, the library service (items, collections, thesis, showcases, shares), CSV chart payloads and safe markdown rendering. Two sibling routers — authenticated `/admin/api/*` and public `/s/{token}/*` — reuse `website/admin.py`'s existing session, CSRF and header guards. The browser never talks to R2; every byte is proxied. Fail-closed: no password hash plus one storage backend, no `/admin` and no `/s/*`.

**Tech Stack:** Python 3.12, FastAPI, boto3 (R2 S3 API, lazy import), Python-Markdown + stdlib `html.parser` sanitizer, vanilla ES modules (no build step), pytest, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-21-private-research-workspace-design.md`

## Global Constraints

- Single user. No accounts, roles or per-user libraries.
- Fail closed: `/admin` and `/s/*` answer 404 unless `THESIS_ADMIN_PASSWORD_HASH` is set and one storage backend is configured.
- Every authenticated route requires the session cookie; every mutation also requires `X-Thesis-Admin: 1` and passes the Origin check.
- The browser never receives R2 credentials, bucket URLs, storage keys or presigned links. Keys are server-generated only: `<prefix>/files/<sha256>/<safe-name>` and `<prefix>/meta/library.json`; `<prefix>` defaults to `thesis`.
- Share tokens are `secrets.token_urlsafe(32)`, stored only as SHA-256, expire in 1–90 days (default 14), are revocable, and expose only their own showcase.
- CSP stays `default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'`. No inline script, no inline style attributes, no `style=""` in markup.
- Uploads are capped by `THESIS_ADMIN_MAX_UPLOAD_MB` (default 200). Inline serving only for `%PDF`-verified PDFs and raster images (`.png .jpg .jpeg .webp .gif`); everything else downloads as `application/octet-stream`.
- Test command: `.\.venv\Scripts\python.exe -m pytest -o addopts='' -q` from the repo root.
- UI verified at 1440×900 and 390×844: zero console errors, no horizontal overflow.

## Review Focus

1. **Interrupted or oversized uploads** — a 300 MB file or a dropped connection must not fill disk/memory or leave a manifest entry without bytes (Task 3, Task 6).
2. **PDF viewer Range requests** — browsers request `bytes=0-` and suffix ranges; each must return a correct 206 `Content-Range`, an impossible range a clean 416, and a multi-range request the whole file with 200 (RFC 9110 lets a server ignore Range), never a truncated stream (Task 1, Task 6).
3. **Non-ASCII filenames** — Devanagari names, quotes and spaces must produce a valid `Content-Disposition` (RFC 5987) and never break headers (Task 6).
4. **Storage write failure during a mutation** — if the manifest PUT fails, the request must fail and the in-memory state must stay at the previous version; no item may appear saved while its bytes or entry are missing (Task 2, Task 3).
5. **Expired, revoked or guessed share tokens** — all must answer 404 identically, with no hint that a token existed, and no access to items outside the showcase (Task 8).

---

## File Structure

| Path | Responsibility |
|---|---|
| `website/library/__init__.py` | package marker |
| `website/library/storage.py` | `ObjectInfo`, `LocalStorage`, `R2Storage`, env detection, `build_storage()` |
| `website/library/manifest.py` | manifest defaults, load/save, `ManifestStore` (cache, lock, write-through, audit) |
| `website/library/service.py` | `Library` — upload, edit, delete, collections, thesis, showcases, shares |
| `website/library/charts.py` | three chart payloads from real CSVs |
| `website/library/render.py` | markdown → sanitized HTML |
| `website/library/api.py` | authenticated `/admin/api/*` router |
| `website/library/share.py` | public `/s/*` router |
| `website/static/admin.html` / `admin.css` / `admin.js` | workspace shell (rewrite of the file manager) |
| `website/static/views/*.js` | `api`, `dom`, `overview`, `library`, `figures`, `thesis`, `showcase`, `present` |
| `website/static/share/` | `index.html`, `share.css`, `share.js` |
| `scripts/library_import.py` | idempotent import of local folders into the library |
| `tests/conftest.py` | puts repo root and `website/` on `sys.path` |
| `tests/test_library_storage.py` … `test_share.py`, `test_admin_assets.py`, `test_library_import.py`, `test_admin_ui_playwright.py` | new tests |
| `tests/test_private_admin.py` | rewritten: auth kept, file manager replaced by library endpoints |

---

### Task 1: Storage backends

**Files:**
- Create: `website/library/__init__.py`
- Create: `website/library/storage.py`
- Create: `tests/conftest.py`
- Create: `tests/test_library_storage.py`
- Modify: `requirements.txt` (add `boto3>=1.34` and `markdown>=3.6`)
- Modify: `pyproject.toml` (add both to `[project].dependencies`; `markdown>=3.6` already sits under `[project.optional-dependencies].dev` — leave that entry, do not duplicate)

**Interfaces:**
- Consumes: nothing.
- Produces:
  - `@dataclass(frozen=True) class ObjectInfo(key: str, size: int, content_type: str, last_modified: str)`
  - `class LocalStorage: def __init__(self, root: Path)`; `kind = "local"`
  - `class R2Storage: def __init__(self, *, account_id: str, access_key_id: str, secret_access_key: str, bucket: str, prefix: str)`; `kind = "r2"`
  - both: `put(key, fileobj, size, content_type) -> None`, `get(key, start=None, end=None) -> tuple[Iterator[bytes], ObjectInfo]` (raises `KeyError` when absent), `head(key) -> ObjectInfo | None`, `delete(key) -> None`
  - `r2_configured() -> bool`, `local_root() -> Path | None`, `storage_configured() -> bool`, `storage_prefix() -> str`, `storage_signature() -> tuple`, `build_storage() -> Storage | None`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_library_storage.py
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
```

```python
# tests/conftest.py
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
for path in (str(REPO_ROOT / "website"), str(REPO_ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.\.venv\Scripts\python.exe -m pytest -o addopts='' -q tests/test_library_storage.py`
Expected: FAIL with `ModuleNotFoundError: No module named 'library'`.

- [ ] **Step 3: Install the two new dependencies**

Run: `uv pip install --python .\.venv\Scripts\python.exe "boto3>=1.34" "markdown>=3.6"`
Expected: both resolve and install.

- [ ] **Step 4: Implement `website/library/storage.py`**

`LocalStorage` maps a key to `root / key` after rejecting empty keys, empty segments, `..`, absolute keys, backslashes and NUL bytes (`ValueError`); writes go to `root/<key>.tmp-<hex>` then `os.replace`; `get` opens the file (`KeyError(key)` when missing), seeks to `start or 0`, and yields 64 KiB chunks to `end` inclusive. Modules inside `website/library/` import siblings relatively (`from .storage import ...`); `api.py` and `share.py` copy `server.py`'s try/except for admin: `from .. import admin as admin_module`, falling back to `import admin as admin_module`. `R2Storage` imports boto3 inside `__init__` (raises `RuntimeError("boto3 is required for R2 storage")` if missing), builds an S3 client with `endpoint_url=f"https://{account_id}.r2.cloudflarestorage.com"`, `region_name="auto"`, signature v4; `get` maps Range to `get_object(Bucket=..., Key=..., Range=f"bytes={start}-{end or ''}")` and yields `Body.iter_chunks(65536)`. `build_storage()` returns `R2Storage` when all four R2 vars are set, else `LocalStorage` when `THESIS_ARCHIVE_DIR` is an existing directory, else `None`. `storage_signature()` returns `("r2", account_id, bucket, prefix)` / `("local", str(root))` / `("none",)`.

- [ ] **Step 5: Run the tests to verify they pass**

Run: `.\.venv\Scripts\python.exe -m pytest -o addopts='' -q tests/test_library_storage.py`
Expected: 7 passed.

- [ ] **Step 6: Commit**

```bash
git add website/library/__init__.py website/library/storage.py tests/conftest.py tests/test_library_storage.py requirements.txt pyproject.toml
git commit -m "feat(library): storage backends for R2 and local disk"
```

---

### Task 2: Manifest store

**Files:**
- Create: `website/library/manifest.py`
- Create: `tests/test_library_manifest.py`

**Interfaces:**
- Consumes: `Storage`, `LocalStorage` from Task 1.
- Produces:
  - `MANIFEST_VERSION = 1`, `class ManifestError(Exception)`
  - `manifest_key() -> str` → `<prefix>/meta/library.json`
  - `default_manifest() -> dict` (shape from spec §6, with `v`, `updated_at`, `items`, `collections`, `showcases`, `thesis`, `audit`)
  - `load_manifest(storage) -> dict`, `save_manifest(storage, data) -> None` (one retry)
  - `strip_for_client(data, audit_limit=50) -> dict` (drops `key` and every `token_sha256`)
  - `class ManifestStore: def __init__(self, storage)`; `read() -> dict`; `mutate(fn) -> dict`; `audit(action, detail="", ok=True, ip="") -> None`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_library_manifest.py
import json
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
```

- [ ] **Step 2: Run to verify failure**

Run: `.\.venv\Scripts\python.exe -m pytest -o addopts='' -q tests/test_library_manifest.py`
Expected: FAIL with `ModuleNotFoundError: No module named 'library.manifest'`.

- [ ] **Step 3: Implement `website/library/manifest.py`**

`ManifestStore.read()` returns a deep copy of the cache (loads on first call). `mutate(fn)` takes an `RLock`, deep-copies the cache, applies `fn`, sets `updated_at`, saves, and only then swaps the cache; a save failure raises and leaves the old cache. `audit()` appends to the in-memory list, caps at 300, and writes through at most once per 15 s (`time.monotonic`), except that any `mutate()` flushes pending audit lines with its save. `strip_for_client` deep-copies and removes `key` from items and `token_sha256` from every share, truncating audit to `audit_limit`.

- [ ] **Step 4: Run to verify pass**

Run: `.\.venv\Scripts\python.exe -m pytest -o addopts='' -q tests/test_library_manifest.py`
Expected: 5 passed.

- [ ] **Step 5: Commit**

```bash
git add website/library/manifest.py tests/test_library_manifest.py
git commit -m "feat(library): cached write-through manifest with audit"
```

---

### Task 3: Library service

**Files:**
- Create: `website/library/service.py`
- Create: `tests/test_library_service.py`

**Interfaces:**
- Consumes: `Storage`, `build_storage`, `storage_signature` (Task 1); `ManifestStore`, `strip_for_client` (Task 2).
- Produces:
  - `class LibraryError(Exception): def __init__(self, status: int, detail: str)`
  - `UNFILED_ID = "col_unfiled"`, `DEFAULT_COLLECTIONS: list[dict]` with these exact ids: `col_refs` (References), `col_studypapers` (Study papers), `col_figures` (Figures), `col_demofigures` (Demo figures), `col_reports` (Reports), `col_extras` (Analysis extras), `col_notes` (Notes), `col_docs` (Docs), `col_data` (Data), `col_unfiled` (Unfiled)
  - item shape: `{id, title, description, tags, type, collection, filename, mime, size, sha256, source, added_at, pinned}`; `key` is stored in the manifest too but only server-side (`snapshot()` strips it)
  - `@dataclass class UploadSpec: filename: str; source_path: Path; collection: str; type: str; title: str = ""; description: str = ""`
  - `class Library:`
    - `__init__(self, storage)` sets `self.storage` and `self.manifest = ManifestStore(storage)`; `snapshot() -> dict`; `item(item_id) -> dict | None`; `item_by_filename(filename, source_contains="") -> dict | None`
    - `upload(filename, stream, content_type, *, max_bytes, collection=UNFILED_ID, title="", description="", type="") -> dict`
    - `upload_many(specs: list[UploadSpec]) -> dict` → `{"added": [...], "skipped": [...], "failed": [...]}`
    - `edit_item(item_id, patch) -> dict`; `delete_item(item_id) -> None`
    - `create_collection(name, description="") -> dict`; `update_collection(cid, patch) -> dict`; `delete_collection(cid) -> None`
    - `save_thesis(patch) -> dict`; `save_showcase(payload) -> dict`; `delete_showcase(sid) -> None`
    - `create_share(sid, days=14, allow_download=False) -> tuple[dict, str]`; `revoke_share(sid, share_id) -> None`
    - `find_share(token) -> tuple[dict, dict] | None`; `touch_share(sid, share_id) -> None`
    - `audit(action, detail="", ok=True, ip="") -> None`
  - `get_library() -> Library | None` (cached by `storage_signature()`); `reset_library_for_tests() -> None`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_library_service.py
import io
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
```

- [ ] **Step 2: Run to verify failure**

Run: `.\.venv\Scripts\python.exe -m pytest -o addopts='' -q tests/test_library_service.py`
Expected: FAIL, `ModuleNotFoundError: No module named 'library.service'`.

- [ ] **Step 3: Implement `website/library/service.py`**

Upload reads the stream in 1 MiB chunks (`stream.read`), spools into a `tempfile.SpooledTemporaryFile(max_size=8 * 1024 * 1024)`, hashes while writing, raises `LibraryError(413, ...)` past `max_bytes`, and `LibraryError(409, f"Already in the library as \"{existing['title']}\".")` on a duplicate hash. A read error mid-stream propagates before any manifest mutation, so no entry is created. `upload_many` turns a 409 into `skipped` (with the existing item id) and any other error into `failed`; one bad file never aborts the batch. `delete_collection(UNFILED_ID)` raises `LibraryError(400, ...)`; deleting any other collection moves its items to `UNFILED_ID`. Item ids are `itm_` + `secrets.token_hex(6)`; keys are `f"{prefix}/files/{sha}/{safe_filename(filename)}"`. Delete mutates the manifest first, then calls `storage.delete`, logging a warning if the object delete fails. Share tokens: raw `secrets.token_urlsafe(32)`, stored `hashlib.sha256(token.encode()).hexdigest()`, `expires_at` = now + days (clamped 1–90), `revoked_at = None`, `views = 0`. `find_share` iterates showcases/shares and compares hashes with `hmac.compare_digest`, skipping revoked or expired entries. `snapshot()` returns lists (`items` sorted by `added_at` desc, `collections` by `order` then name, `showcases` by `updated_at` desc) plus `storage: {"kind": ..., "target": ...}`.

- [ ] **Step 4: Run to verify pass**

Run: `.\.venv\Scripts\python.exe -m pytest -o addopts='' -q tests/test_library_service.py`
Expected: 7 passed.

- [ ] **Step 5: Commit**

```bash
git add website/library/service.py tests/test_library_service.py
git commit -m "feat(library): items, collections, thesis, showcases and shares"
```

---

### Task 4: Chart payloads

**Files:**
- Create: `website/library/charts.py`
- Create: `tests/test_library_charts.py`

**Interfaces:**
- Consumes: `Library.item_by_filename` (Task 3).
- Produces: `charts_payload(library) -> list[dict]`; `scenario_chart(rows: list[dict]) -> dict`; `unlit_chart(rows) -> dict`; `quake_chart(rows) -> dict`. Each payload: `{"id", "title", "source", "available", "labels", "series": [{"name", "values"}], "markers": [...], "notes": [...], "reason": ""}`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_library_charts.py
import io
from pathlib import Path
from library.charts import charts_payload, quake_chart, scenario_chart, unlit_chart
from library.service import Library
from library.storage import LocalStorage

REPO = Path(__file__).resolve().parents[1]

def read(rel):
    return (REPO / rel).read_text(encoding="utf-8")

def test_scenario_chart_reads_the_real_export():
    import csv
    rows = list(csv.DictReader(io.StringIO(read("outputs/demo/full/scenario_summary.csv"))))
    chart = scenario_chart(rows)
    assert chart["available"] is True
    assert chart["labels"][0] == "reference"
    assert abs(chart["series"][0]["values"][0] - 6.953) < 0.01

def test_unlit_chart_uses_mean_median_p90():
    import csv
    rows = list(csv.DictReader(io.StringIO(read(
        "outputs/analysis_extras/final_night/B_unlit_exposure.csv"))))
    chart = unlit_chart(rows)
    assert chart["labels"][0] == "P0_male"
    assert abs(chart["series"][0]["values"][0] - 0.7583) < 0.001
    assert {s["name"] for s in chart["series"]} >= {"mean", "median", "p90"}

def test_quake_chart_states_zero_stranded():
    import csv
    rows = list(csv.DictReader(io.StringIO(read(
        "outputs/analysis_extras/final_quake/quake_by_profile.csv"))))
    chart = quake_chart(rows)
    assert sum(int(r["stranded"]) for r in rows) == 0
    assert abs(chart["series"][0]["values"][0] - 3.9) < 0.01
    assert any("0" in note and "stranded" in note.lower() for note in chart["notes"])

def test_missing_source_is_an_honest_empty_state(tmp_path):
    payload = charts_payload(Library(LocalStorage(tmp_path)))
    assert [c["id"] for c in payload] == ["scenario", "unlit", "quake"]
    assert all(c["available"] is False for c in payload)
    assert all(c["reason"] for c in payload)
```

- [ ] **Step 2: Run to verify failure**

Run: `.\.venv\Scripts\python.exe -m pytest -o addopts='' -q tests/test_library_charts.py`
Expected: FAIL, module missing.

- [ ] **Step 3: Implement `website/library/charts.py`**

`charts_payload` looks up `scenario_summary.csv` (prefer `source` containing `demo/full`), `B_unlit_exposure.csv` (prefer `final_night`), `quake_by_profile.csv` (prefer `final_quake`) through `library.item_by_filename`; reads bytes via `b"".join(library.storage.get(item["key"])[0])`, decodes `utf-8-sig`, parses with `csv.DictReader`. A missing item or a `KeyError` from storage yields `available: False` with its reason, never a 500. Numeric conversion is per-chart and skips blank cells. Notes state the real result: scenario unlit share and stranded total; unlit sample size; quake "All N walkers arrived; 0 stranded." Reason strings: `"scenario_summary.csv has not been imported yet."` etc.

- [ ] **Step 4: Run to verify pass**

Run: `.\.venv\Scripts\python.exe -m pytest -o addopts='' -q tests/test_library_charts.py`
Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
git add website/library/charts.py tests/test_library_charts.py
git commit -m "feat(library): chart payloads from the real analysis CSVs"
```

---

### Task 5: Safe markdown rendering

**Files:**
- Create: `website/library/render.py`
- Create: `tests/test_library_render.py`

**Interfaces:**
- Consumes: `markdown` (Task 1 dependency).
- Produces: `render_markdown(text: str) -> str`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_library_render.py
from library.render import render_markdown

def test_raw_html_is_removed():
    html = render_markdown("# Title\n\n<script>alert(1)</script>\n\nHello **world**")
    assert "<script" not in html.lower()
    assert "alert(1)" not in html
    assert "<h1>Title</h1>" in html and "<strong>world</strong>" in html

def test_dangerous_links_are_dropped():
    html = render_markdown("[x](javascript:alert(1)) [ok](https://example.org)")
    assert "javascript:" not in html
    assert 'href="https://example.org"' in html

def test_tables_and_code_survive():
    html = render_markdown("| a | b |\n|---|---|\n| 1 | 2 |\n\n```\ncode\n```")
    assert "<table>" in html and "<td>1</td>" in html
    assert "<pre><code>code" in html

def test_images_and_event_attributes_are_stripped():
    html = render_markdown('<img src=x onerror="alert(1)"> [t](https://e.org "x")')
    assert "onerror" not in html and "<img" not in html
```

- [ ] **Step 2: Run to verify failure**

Run: `.\.venv\Scripts\python.exe -m pytest -o addopts='' -q tests/test_library_render.py`
Expected: FAIL, module missing.

- [ ] **Step 3: Implement `website/library/render.py`**

`markdown.markdown(text, extensions=["tables", "fenced_code", "sane_lists"])`, then a `html.parser.HTMLParser` subclass that re-emits only whitelisted tags (`p h1-h6 ul ol li strong em code pre blockquote a hr br table thead tbody tr th td`) and only `href` on `a`, accepting `http:`, `https:` and `mailto:`; everything else is dropped, text is escaped with `html.escape`. Output is the sanitized string.

- [ ] **Step 4: Run to verify pass**

Run: `.\.venv\Scripts\python.exe -m pytest -o addopts='' -q tests/test_library_render.py`
Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
git add website/library/render.py tests/test_library_render.py
git commit -m "feat(library): sanitized markdown rendering"
```

---

### Task 6: Library API — items, files, collections

**Files:**
- Create: `website/library/api.py`
- Modify: `website/admin.py` — `archive_root()` delegates to `storage.local_root()`; `enabled()` becomes `bool(password_hash()) and storage_configured()` (imported from `library.storage` with the same try/except fallback as `admin`); `audit()` keeps the file log and additionally writes to the manifest; expose `security_headers = _security_headers` and `json_response = _json`; delete the file-manager routes and helpers (`list_files`, `make_dir`, `upload`, `download`, `view`, `delete`, `_serve`, `_entry`, `resolve_path`, `_clean_rel` if unreferenced)
- Modify: `website/server.py` (include both library routers next to the admin router, with the same try/except import pattern)
- Create: `tests/test_library_api.py`
- Modify: `tests/conftest.py` (append the shared `api` fixture)
- Modify: `tests/test_private_admin.py` (keep/rewrite/remove table in Step 4)

**Interfaces:**
- Consumes: `Library`, `get_library`, `LibraryError` (Task 3); `render_markdown` (Task 5); `admin_module.require_session`, `admin_module.require_csrf`, `admin_module.security_headers`, `admin_module.json_response`, `admin_module.max_upload_bytes`, `admin_module.audit` (imported with the `from .. import admin` fallback described in Task 1).
- Produces endpoints: `GET /admin/api/library`, `POST /admin/api/upload?collection=&name=`, `POST /admin/api/items/{id}`, `POST /admin/api/items/{id}/delete`, `GET /admin/api/items/{id}/file?inline=1`, `GET /admin/api/items/{id}/csv?rows=20`, `GET /admin/api/items/{id}/render`, `POST /admin/api/collections`, `POST /admin/api/collections/{id}`, `POST /admin/api/collections/{id}/delete`.

- [ ] **Step 1: Write the failing tests**

```python
# appends to tests/conftest.py (the shared, logged-in TestClient)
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

# tests/test_library_api.py
# `api` comes from tests/conftest.py.
CSRF = {"X-Thesis-Admin": "1"}

def upload(client, name="chapter 3.pdf", data=b"%PDF-1.7\nx\n", collection="col_reports"):
    return client.post("/admin/api/upload", params={"name": name, "collection": collection},
                       content=data, headers={**CSRF, "Content-Type": "application/pdf"})

def test_upload_list_and_delete(api):
    client, _ = api
    res = upload(client)
    assert res.status_code == 200
    item = res.json()["item"]
    library = client.get("/admin/api/library").json()
    assert [i["id"] for i in library["items"]] == [item["id"]]
    assert "key" not in library["items"][0]
    assert client.post(f"/admin/api/items/{item['id']}/delete", headers=CSRF).status_code == 200
    assert client.get("/admin/api/library").json()["items"] == []

def test_pdf_streams_inline_and_with_range(api):
    client, _ = api
    pdf = b"%PDF-1.7\n" + b"x" * 100
    item = upload(client, data=pdf).json()["item"]
    url = f"/admin/api/items/{item['id']}/file"
    full = client.get(url, params={"inline": 1})
    assert full.status_code == 200 and full.content == pdf
    assert full.headers["content-type"] == "application/pdf"
    part = client.get(url, headers={"Range": "bytes=0-3"})
    assert part.status_code == 206 and part.content == b"%PDF"
    assert part.headers["content-range"] == f"bytes 0-3/{len(pdf)}"
    assert client.get(url, headers={"Range": "bytes=999999-"}).status_code == 416

def test_html_upload_can_never_run_inline(api):
    client, _ = api
    item = upload(client, name="evil.html", data=b"<script>alert(1)</script>").json()["item"]
    url = f"/admin/api/items/{item['id']}/file"
    assert client.get(url, params={"inline": 1}).status_code == 400
    got = client.get(url)
    assert got.headers["content-type"].startswith("application/octet-stream")
    assert got.headers["content-disposition"].startswith("attachment")

def test_non_ascii_filename_header(api):
    client, _ = api
    item = upload(client, name="अध्याय ३.pdf").json()["item"]
    got = client.get(f"/admin/api/items/{item['id']}/file")
    assert "filename*=UTF-8''" in got.headers["content-disposition"]

def test_duplicate_bytes_are_refused_by_hash(api):
    client, _ = api
    first = upload(client).json()["item"]
    res = upload(client, name="renamed.pdf")
    assert res.status_code == 409
    assert first["title"] in res.json()["detail"]

def test_upload_cap_leaves_no_entry(api, monkeypatch):
    client, _ = api
    monkeypatch.setenv("THESIS_ADMIN_MAX_UPLOAD_MB", "0.001")
    assert upload(client, data=b"x" * 4096).status_code == 413
    assert client.get("/admin/api/library").json()["items"] == []

def test_mutations_require_csrf(api):
    client, _ = api
    assert client.post("/admin/api/upload", params={"name": "a.pdf"},
                       content=b"%PDF-1.7").status_code == 403

def test_collections_and_csv_preview(api):
    client, _ = api
    col = client.post("/admin/api/collections", json={"name": "Reading"}, headers=CSRF).json()["collection"]
    item = client.post("/admin/api/upload", params={"name": "t.csv", "collection": col["id"]},
                       content=b"a,b\n1,2\n3,4\n", headers=CSRF).json()["item"]
    preview = client.get(f"/admin/api/items/{item['id']}/csv").json()
    assert preview["columns"] == ["a", "b"] and preview["rows"][0] == ["1", "2"]
    assert preview["total_rows"] == 2
```

- [ ] **Step 2: Run to verify failure**

Run: `.\.venv\Scripts\python.exe -m pytest -o addopts='' -q tests/test_library_api.py`
Expected: FAIL — `/admin/api/library` 404 (route missing).

- [ ] **Step 3: Implement the API and rewire `admin.py`**

`admin.archive_root()` returns `storage.local_root()`; `admin.enabled()` returns `bool(password_hash()) and storage_configured()`. `admin.audit()` keeps the file log when a local root exists and additionally calls `get_library().audit(action, detail, ok, _client_ip(request))` inside `try/except` (never recursing into `admin.audit`). Delete the file-manager endpoints and the helpers that become unused (`_entry`, `_serve`, `resolve_path`, `_clean_rel` only if no longer referenced — `safe_filename` stays). In `api.py`, guard every route with `Depends(admin_module.require_session)` and every mutation with `Depends(admin_module.require_csrf)`. `POST /admin/api/upload` spools the request body, calls `Library.upload(..., max_bytes=admin.max_upload_bytes())`, maps `LibraryError` to its status, and audits. Factor the file response into `stream_item(storage, item, inline: bool, range_header: str | None) -> Response` so Task 8 can reuse it. It parses a single `Range: bytes=start-end` (including `bytes=N-` and `bytes=-N`); an unsatisfiable range returns 416 with `Content-Range: bytes */<size>`, a malformed or multi-range header is ignored and the whole file is served with 200 (RFC 9110), otherwise `StreamingResponse` with 200/206, `Accept-Ranges: bytes`, `Content-Length`, `Content-Range`, and RFC 5987 `Content-Disposition` (`filename*=UTF-8''<quoted>` always plus an ASCII `filename="..."` fallback). Inline is allowed only for `%PDF` magic (read first 4 bytes) and raster extensions, else 400. `GET .../csv` reads at most 2 MB, decodes `utf-8-sig` then `latin-1`, and returns at most `min(rows, 100)` rows plus `total_rows`.

- [ ] **Step 4: Run the API tests and the auth tests**

Run: `.\.venv\Scripts\python.exe -m pytest -o addopts='' -q tests/test_library_api.py tests/test_private_admin.py`
Expected: all pass. `test_private_admin.py` mapping — **keep** `test_fails_closed_without_configuration` (also delete the four `THESIS_R2_*` vars and point the last assertion at `/admin/api/library`), `test_login_rejects_wrong_password_and_locks_out`, `test_login_sets_a_hardened_cookie`, `test_logout_revokes_the_session`, `test_admin_page_carries_security_headers`, `test_audit_log_records_actions_outside_the_archive`; **rewrite** `test_mutations_require_the_csrf_header` and `test_unauthenticated_requests_are_refused` against `/admin/api/collections` (unauth 401, no-CSRF 403, wrong Origin 403, valid 200), and the upload/download/delete, HTML, size-cap and duplicate tests against the library endpoints (same payloads and assertions); **remove** `test_folders_and_nested_uploads`, `test_path_traversal_and_hidden_entries_are_refused` and `test_symlinks_are_refused` — folders no longer exist and object keys are server-generated, so containment is pinned by `test_library_storage.py::test_local_storage_refuses_escaping_keys`.

- [ ] **Step 5: Commit**

```bash
git add website/library/api.py website/admin.py website/server.py tests/test_library_api.py tests/test_private_admin.py
git commit -m "feat(library): authenticated library API with range streaming"
```

---

### Task 7: Library API — thesis, showcases, shares, charts

**Files:**
- Modify: `website/library/api.py`
- Create: `tests/test_library_showcase_api.py`

**Interfaces:**
- Consumes: `Library.save_thesis`, `save_showcase`, `delete_showcase`, `create_share`, `revoke_share` (Task 3); `charts_payload` (Task 4).
- Produces endpoints: `GET|POST /admin/api/thesis`, `POST /admin/api/showcases`, `POST /admin/api/showcases/{id}/delete`, `POST /admin/api/showcases/{id}/share`, `POST /admin/api/showcases/{id}/shares/{share_id}/revoke`, `GET /admin/api/charts`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_library_showcase_api.py
# `api` comes from tests/conftest.py.
CSRF = {"X-Thesis-Admin": "1"}

def upload(client, name="chapter.pdf", data=b"%PDF-1.7\nx\n"):
    return client.post("/admin/api/upload", params={"name": name},
                       content=data, headers={**CSRF, "Content-Type": "application/pdf"})

def test_thesis_round_trip(api):
    client, _ = api
    saved = client.post("/admin/api/thesis", headers=CSRF, json={
        "title": "Kapan", "overview_md": "# Hi",
        "chapters": [{"title": "Introduction", "status": "drafting", "notes": "", "item_ids": []}]})
    assert saved.status_code == 200
    assert saved.json()["thesis"]["chapters"][0]["title"] == "Introduction"
    assert client.get("/admin/api/thesis").json()["thesis"]["title"] == "Kapan"

def test_showcase_share_returns_token_once_and_revokes(api):
    client, _ = api
    item = upload(client).json()["item"]
    shw = client.post("/admin/api/showcases", headers=CSRF, json={
        "title": "Review", "subtitle": "",
        "sections": [{"heading": "Study area", "note": "", "item_ids": [item["id"]]}]}).json()["showcase"]
    share = client.post(f"/admin/api/showcases/{shw['id']}/share", headers=CSRF,
                        json={"days": 7, "allow_download": False}).json()
    assert share["token"] and share["url"].startswith("/s/")
    lib = client.get("/admin/api/library").json()
    assert share["token"] not in str(lib)
    assert client.post(f"/admin/api/showcases/{shw['id']}/shares/{share['id']}/revoke",
                       headers=CSRF).status_code == 200

def test_charts_endpoint_returns_three_payloads(api):
    client, _ = api
    payload = client.get("/admin/api/charts").json()["charts"]
    assert [c["id"] for c in payload] == ["scenario", "unlit", "quake"]
    assert all(c["available"] is False for c in payload)
```

- [ ] **Step 2: Run to verify failure**

Run: `.\.venv\Scripts\python.exe -m pytest -o addopts='' -q tests/test_library_showcase_api.py`
Expected: FAIL — 404 on `/admin/api/thesis`.

- [ ] **Step 3: Implement the endpoints**

`POST /admin/api/thesis` accepts `title`, `subtitle`, `overview_md`, `chapters`, `pinned` and passes only present keys to `save_thesis`. `POST /admin/api/showcases` accepts `id` (update) or none (create), `title`, `subtitle`, `sections`; unknown item ids in sections are rejected with 400. Share creation clamps `days` to 1–90 and returns `{"id", "token", "url", "expires_at"}` — the token is returned exactly once. `GET /admin/api/charts` calls `charts_payload(get_library())`.

- [ ] **Step 4: Run to verify pass**

Run: `.\.venv\Scripts\python.exe -m pytest -o addopts='' -q tests/test_library_showcase_api.py`
Expected: 3 passed.

- [ ] **Step 5: Commit**

```bash
git add website/library/api.py tests/test_library_showcase_api.py
git commit -m "feat(library): thesis, showcase and share management API"
```

---

### Task 8: Public share router

**Files:**
- Create: `website/library/share.py`
- Modify: `website/server.py` (include the share router beside the admin router)
- Create: `tests/test_share.py`

**Interfaces:**
- Consumes: `get_library`, `find_share`, `touch_share` (Task 3); `render_markdown` (Task 5); `admin_module.security_headers`, `admin_module.json_response`, `admin_module.audit`, `stream_item` (Task 6).
- Produces endpoints: `GET /s/{token}`, `GET /s/{token}/data`, `GET /s/{token}/items/{item_id}?inline=1`, `GET /s/assets/share.css`, `GET /s/assets/share.js`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_share.py
# `api` comes from tests/conftest.py.
CSRF = {"X-Thesis-Admin": "1"}

def upload(client, name="chapter.pdf", data=b"%PDF-1.7\nx\n"):
    return client.post("/admin/api/upload", params={"name": name},
                       content=data, headers={**CSRF, "Content-Type": "application/pdf"})

def make_share(client, item_ids, days=7, allow_download=False):
    shw = client.post("/admin/api/showcases", headers=CSRF, json={
        "title": "Review", "subtitle": "S", "sections": [
            {"heading": "One", "note": "n", "item_ids": item_ids}]}).json()["showcase"]
    return shw, client.post(f"/admin/api/showcases/{shw['id']}/share", headers=CSRF,
                            json={"days": days, "allow_download": allow_download}).json()

def test_share_page_and_data_are_scoped(api):
    client, _ = api
    inside = upload(client, name="inside.pdf").json()["item"]
    outside = upload(client, name="outside.pdf", data=b"%PDF-1.7\nother\n").json()["item"]
    shw, share = make_share(client, [inside["id"]])
    assert client.get(f"/s/{share['token']}").status_code == 200
    data = client.get(f"/s/{share['token']}/data").json()
    assert [i["id"] for i in data["sections"][0]["items"]] == [inside["id"]]
    assert "key" not in str(data)
    assert client.get(f"/s/{share['token']}/items/{outside['id']}").status_code == 404

def test_expired_and_revoked_tokens_are_404(api):
    client, _ = api
    item = upload(client).json()["item"]
    shw, share = make_share(client, [item["id"]])
    client.post(f"/admin/api/showcases/{shw['id']}/shares/{share['id']}/revoke", headers=CSRF)
    assert client.get(f"/s/{share['token']}").status_code == 404
    assert client.get(f"/s/{share['token']}/data").status_code == 404

def test_share_headers_and_download_gate(api):
    client, _ = api
    item = upload(client).json()["item"]
    shw, share = make_share(client, [item["id"]], allow_download=False)
    page = client.get(f"/s/{share['token']}")
    assert page.headers["x-robots-tag"].startswith("noindex")
    assert page.headers["referrer-policy"] == "no-referrer"
    assert page.headers["cache-control"] == "no-store"
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    got = client.get(f"/s/{share['token']}/items/{item['id']}")
    assert got.headers["content-disposition"].startswith("attachment")
    assert client.get(f"/s/{share['token']}/items/{item['id']}",
                      params={"inline": 1}).status_code == 200

def test_views_increment(api):
    client, _ = api
    item = upload(client).json()["item"]
    shw, share = make_share(client, [item["id"]])
    client.get(f"/s/{share['token']}/data")
    client.get(f"/s/{share['token']}/data")
    lib = client.get("/admin/api/library").json()
    views = [s for x in lib["showcases"] for s in x["shares"] if s["id"] == share["id"]][0]["views"]
    assert views == 2
```

- [ ] **Step 2: Run to verify failure**

Run: `.\.venv\Scripts\python.exe -m pytest -o addopts='' -q tests/test_share.py`
Expected: FAIL — 404 on `/s/...`.

- [ ] **Step 3: Implement `website/library/share.py`**

Declare `/s/assets/share.css` and `/s/assets/share.js` **before** `/s/{token}` so FastAPI cannot match an asset name as a token. Every handler resolves the token first; `find_share` returning `None` raises `HTTPException(404)` with no detail. `/s/{token}` serves `website/static/share/index.html` with `admin_module.security_headers` (already sets CSP, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`) plus `X-Robots-Tag: noindex, nofollow`. `/data` builds sections with items resolved to `{id, title, type, mime, size, inline_ok}`; markdown items also carry `html` from `render_markdown` (Task 5) so the share page never calls admin routes; views increment via `touch_share`. Item streaming reuses `stream_item` from Task 6. If `allow_download` is false, a non-inline request is forced to attachment; inline still works for PDFs and images. Assets are served from `website/static/share/`.

- [ ] **Step 4: Run to verify pass**

Run: `.\.venv\Scripts\python.exe -m pytest -o addopts='' -q tests/test_share.py`
Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
git add website/library/share.py website/library/api.py website/server.py tests/test_share.py
git commit -m "feat(library): expiring scoped share links"
```

---

### Task 9: Workspace shell, overview and library views

**Files:**
- Modify: `website/static/admin.html` (rewrite)
- Modify: `website/static/admin.css` (rewrite)
- Modify: `website/static/admin.js` (rewrite)
- Create: `website/static/views/api.js`, `dom.js`, `overview.js`, `library.js`
- Modify: `website/admin.py` (add `GET /admin/views/{name}.js` served from a fixed whitelist; keep the existing `/admin/app.js` and `/admin/app.css` routes that serve `static/admin.js` and `static/admin.css`)
- Create: `tests/test_admin_assets.py`

**Interfaces:**
- Consumes: `GET /admin/api/library`, upload/edit/delete endpoints (Task 6).
- Produces: shell with `#loginView`, `#appView`, `#viewRoot`, `#drawer`, `#toast` and the existing login ids `#username`, `#password`, `#loginBtn` (Task 15 selects them); `api.request(path, opts)`; `dom.el(tag, attrs, children)`; `renderOverview(root, state)`, `renderLibrary(root, state)`. `admin.html` links `/admin/app.css` and loads `<script type="module" src="/admin/app.js">`; view modules are fetched from `/admin/views/<name>.js` (whitelist `api, dom, overview, library, figures, thesis, showcase, present`).

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_admin_assets.py
import subprocess
import sys
from pathlib import Path
import pytest

REPO = Path(__file__).resolve().parents[1]
STATIC = REPO / "website" / "static"

def test_shell_has_no_inline_script_or_style():
    html = (STATIC / "admin.html").read_text(encoding="utf-8")
    assert "<script>" not in html and "<style>" not in html
    assert 'style="' not in html
    assert 'type="module"' in html and "/admin/app.js" in html

def test_view_modules_exist_and_parse(tmp_path):
    import shutil
    if shutil.which("node") is None:
        pytest.skip("node is not installed")
    names = ["api", "dom", "overview", "library"]
    for name in names:
        src = STATIC / "views" / f"{name}.js"
        assert src.is_file(), name
        copy = tmp_path / f"{name}.mjs"
        copy.write_text(src.read_text(encoding="utf-8"), encoding="utf-8")
        subprocess.run(["node", "--check", str(copy)], check=True)

def test_library_view_uses_the_api():
    js = (STATIC / "views" / "library.js").read_text(encoding="utf-8")
    assert "/admin/api/library" in js and "/admin/api/upload" in js
```

- [ ] **Step 2: Run to verify failure**

Run: `.\.venv\Scripts\python.exe -m pytest -o addopts='' -q tests/test_admin_assets.py`
Expected: FAIL — the current `admin.html` has inline script and no view modules.

- [ ] **Step 3: Build the shell and the two views**

`admin.html` holds only markup and `<script type="module" src="/admin/app.js">`. Tokens: `--paper:#f3efe6`, `--ink:#1b1712`, `--brick:#b3402a`, `--line:#d8d2c4`, `--muted:#655f55`, cards 14 px radius. Layout: 240 px sidebar (Overview, Library, Figures, Thesis, Showcase) + content; ≤760 px the sidebar becomes a top bar with a Menu button and the views stack. `app.js` checks `/admin/api/session`, shows the login form or the app, routes on `location.hash` (`#/overview` default), and refreshes `state.library` after every mutation. `overview.js` shows counts by type, total size, storage backend, recently added (8) and pinned items. `library.js` renders search (title/tags/description), collection/type filters, a list, a preview drawer (PDF iframe with `?inline=1`, images, markdown via `/render`, CSV via `/csv`), a metadata editor, drag-and-drop upload and delete with confirmation. No inline styles: set properties through `element.style` in JS only where unavoidable (progress width).

- [ ] **Step 4: Run to verify pass**

Run: `.\.venv\Scripts\python.exe -m pytest -o addopts='' -q tests/test_admin_assets.py`
Expected: 3 passed (skip cleanly if `node` is unavailable).

- [ ] **Step 5: Commit**

```bash
git add website/static/admin.html website/static/admin.css website/static/admin.js website/static/views website/admin.py tests/test_admin_assets.py
git commit -m "feat(admin): workspace shell with overview and library views"
```

---

### Task 10: Figures and thesis views

**Files:**
- Create: `website/static/views/figures.js`, `thesis.js`
- Modify: `website/static/admin.js` (register the views)
- Modify: `website/static/admin.css` (gallery, chart and editor styles)
- Modify: `tests/test_admin_assets.py` (add the two modules to the parse list)

**Interfaces:**
- Consumes: `GET /admin/api/charts` (Task 7), `GET|POST /admin/api/thesis` (Task 7), `/render` (Task 6).
- Produces: `renderFigures(root, state)`, `renderThesis(root, state)`.

- [ ] **Step 1: Write the failing tests**

```python
def test_figures_view_draws_the_three_charts():
    js = (STATIC / "views" / "figures.js").read_text(encoding="utf-8")
    assert "/admin/api/charts" in js
    assert "scenario" in js and "unlit" in js and "quake" in js
    assert "createElementNS" in js  # inline SVG, no chart library

def test_thesis_view_edits_and_saves():
    js = (STATIC / "views" / "thesis.js").read_text(encoding="utf-8")
    assert "/admin/api/thesis" in js and "chapters" in js and "overview_md" in js
```

- [ ] **Step 2: Run to verify failure**

Run: `.\.venv\Scripts\python.exe -m pytest -o addopts='' -q tests/test_admin_assets.py`
Expected: FAIL — `figures.js` missing.

- [ ] **Step 3: Implement both views**

`figures.js`: gallery of `type in ("figure","image")` items with captions and a lightbox (Esc closes), then three cards drawn as inline SVG — scenario bars (mean travel per scenario, unlit share and stranded in the caption), unlit mean bars with median/p90 markers, quake mean bars with p90 markers and the "all arrived, 0 stranded" note. Each card names its source item; when `available` is false it shows the reason. `thesis.js`: editable title/subtitle/overview (textarea + preview using `/render`), chapter rows (title, status select `planned|drafting|review|done`, notes, pinned item picker), save via `POST /admin/api/thesis`; below, the auto-indexed `note`/`doc` items with a search box and a rendered page drawer.

- [ ] **Step 4: Run to verify pass**

Run: `.\.venv\Scripts\python.exe -m pytest -o addopts='' -q tests/test_admin_assets.py`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add website/static/views/figures.js website/static/views/thesis.js website/static/admin.js website/static/admin.css tests/test_admin_assets.py
git commit -m "feat(admin): figure gallery with live charts and thesis page"
```

---

### Task 11: Showcase editor and presentation mode

**Files:**
- Create: `website/static/views/showcase.js`, `present.js`
- Modify: `website/static/admin.js` (register the view)
- Modify: `website/static/admin.css` (showcase editor, presentation overlay)
- Modify: `tests/test_admin_assets.py`

**Interfaces:**
- Consumes: showcase/share endpoints (Task 7); `GET /admin/api/library`.
- Produces: `renderShowcase(root, state)`, `openPresentation(showcase, items)`.

- [ ] **Step 1: Write the failing tests**

```python
def test_showcase_view_manages_sections_and_shares():
    js = (STATIC / "views" / "showcase.js").read_text(encoding="utf-8")
    assert "/admin/api/showcases" in js and "/share" in js and "revoke" in js
    assert "openPresentation" in js

def test_presentation_is_keyboard_driven_and_fullscreen():
    js = (STATIC / "views" / "present.js").read_text(encoding="utf-8")
    assert "ArrowRight" in js and "ArrowLeft" in js and "Escape" in js
    assert "requestFullscreen" in js
```

- [ ] **Step 2: Run to verify failure**

Run: `.\.venv\Scripts\python.exe -m pytest -o addopts='' -q tests/test_admin_assets.py`
Expected: FAIL — `showcase.js` missing.

- [ ] **Step 3: Implement the editor and the overlay**

`showcase.js`: list of showcases; editor with title, subtitle, sections (heading, note, ordered item picker with up/down); Save, Delete, Present, Share (days input 1–90, allow-download checkbox), and a shares table showing expiry, views, last viewed and Revoke. The newly created link is shown once in a copyable field. `present.js`: full-screen overlay (requestFullscreen with a graceful fallback), one item per screen — figures large, PDFs in an iframe, markdown rendered, CSV preview — arrow keys/space page, Esc exits, progress `n / total`, section headings as dividers.

- [ ] **Step 4: Run to verify pass**

Run: `.\.venv\Scripts\python.exe -m pytest -o addopts='' -q tests/test_admin_assets.py`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add website/static/views/showcase.js website/static/views/present.js website/static/admin.js website/static/admin.css tests/test_admin_assets.py
git commit -m "feat(admin): showcase editor and presentation mode"
```

---

### Task 12: Share page assets

**Files:**
- Create: `website/static/share/index.html`, `share.css`, `share.js`
- Modify: `tests/test_admin_assets.py`

**Interfaces:**
- Consumes: `GET /s/{token}/data`, `/s/{token}/items/{id}` (Task 8).
- Produces: a read-only page with `#shareRoot`, an expiry notice and download buttons gated by `allow_download`.

- [ ] **Step 1: Write the failing tests**

```python
def test_share_page_is_script_and_style_free_markup():
    html = (STATIC / "share" / "index.html").read_text(encoding="utf-8")
    assert "<script>" not in html and "<style>" not in html and 'style="' not in html
    assert "/s/assets/share.js" in html and "/s/assets/share.css" in html

def test_share_script_reads_the_token_from_the_path():
    js = (STATIC / "share" / "share.js").read_text(encoding="utf-8")
    assert "location.pathname" in js and "/data" in js and "allow_download" in js
```

- [ ] **Step 2: Run to verify failure**

Run: `.\.venv\Scripts\python.exe -m pytest -o addopts='' -q tests/test_admin_assets.py`
Expected: FAIL — share assets missing.

- [ ] **Step 3: Implement the share page**

`index.html` is a shell with a header (title/subtitle), `#shareRoot`, and the two asset links. `share.js` extracts the token from `/s/<token>`, fetches `/data`, renders sections and items (figures with captions, PDFs in an iframe, markdown from the server-rendered `html` field produced by `share.py` using `render_markdown` — so the page never calls admin routes), and shows `Expires on <date>`; download buttons only when `allow_download` is true. Expired/revoked responses render "This link is no longer available."

- [ ] **Step 4: Run to verify pass**

Run: `.\.venv\Scripts\python.exe -m pytest -o addopts='' -q tests/test_admin_assets.py`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add website/static/share tests/test_admin_assets.py
git commit -m "feat(share): read-only showcase page"
```

---

### Task 13: Import script

**Files:**
- Create: `scripts/library_import.py`
- Create: `tests/test_library_import.py`

**Interfaces:**
- Consumes: `Library`, `UploadSpec`, `build_storage` (Tasks 1, 3).
- Produces: `collect_sources(repo_root: Path, references_dir: Path, papers_dir: Path, figures_dir: Path) -> list[UploadSpec]`; `run_import(library, specs, dry_run=False) -> dict`; CLI `--dry-run`, `--r2-env`, `--archive`, `--references-dir`, `--papers-dir`, `--figures-dir`.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_library_import.py
import importlib.util
from pathlib import Path
from library.service import Library
from library.storage import LocalStorage

REPO = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "kapan_library_import", REPO / "scripts" / "library_import.py")
library_import = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(library_import)
collect_sources = library_import.collect_sources
run_import = library_import.run_import
prettify_title = library_import.prettify_title

def build_tree(root: Path):
    refs = root / "Kapan Thesis References"; (refs / "PDFs").mkdir(parents=True)
    (refs / "PDFs" / "mesa_paper.pdf").write_bytes(b"%PDF-1.7\nmesa")
    (refs / "references.md").write_text("# refs", encoding="utf-8")
    papers = root / "Study Papers"; papers.mkdir()
    (papers / "study.pdf").write_bytes(b"%PDF-1.7\nstudy")
    figs = root / "figures"; figs.mkdir()
    (figs / "fig01_study_area.png").write_bytes(b"\x89PNG\r\n\x1a\nx")
    repo = root / "repo"
    (repo / "outputs" / "demo" / "full").mkdir(parents=True)
    (repo / "outputs" / "demo" / "full" / "scenario_summary.csv").write_text("scenario\nreference\n", encoding="utf-8")
    (repo / "notes").mkdir(); (repo / "notes" / "impl_x.md").write_text("# x", encoding="utf-8")
    (repo / "website" / "docs-src").mkdir(parents=True)
    (repo / "website" / "docs-src" / "index.md").write_text("# docs", encoding="utf-8")
    (repo / "data").mkdir(); (repo / "data" / "README.md").write_text("# data", encoding="utf-8")
    return repo, refs, papers, figs

def test_collect_sources_maps_collections(tmp_path):
    repo, refs, papers, figs = build_tree(tmp_path)
    specs = collect_sources(repo, refs, papers, figs)
    by_name = {s.filename: s for s in specs}
    assert by_name["mesa_paper.pdf"].collection == "col_refs"
    assert by_name["study.pdf"].collection == "col_studypapers"
    assert by_name["fig01_study_area.png"].collection == "col_figures"
    assert by_name["scenario_summary.csv"].collection == "col_data"
    assert by_name["impl_x.md"].collection == "col_notes"
    assert by_name["index.md"].collection == "col_docs"

def test_import_twice_is_idempotent(tmp_path):
    repo, refs, papers, figs = build_tree(tmp_path)
    lib = Library(LocalStorage(tmp_path / "archive"))
    specs = collect_sources(repo, refs, papers, figs)
    first = run_import(lib, specs)
    second = run_import(lib, specs)
    assert len(first["added"]) == len(specs)
    assert second["added"] == [] and len(second["skipped"]) == len(specs)

def test_dry_run_writes_nothing(tmp_path):
    repo, refs, papers, figs = build_tree(tmp_path)
    lib = Library(LocalStorage(tmp_path / "archive"))
    result = run_import(lib, collect_sources(repo, refs, papers, figs), dry_run=True)
    assert result["added"] and lib.snapshot()["items"] == []

def test_prettify_title():
    assert prettify_title("fig01_study_area") == "fig01 study area"
```

- [ ] **Step 2: Run to verify failure**

Run: `.\.venv\Scripts\python.exe -m pytest -o addopts='' -q tests/test_library_import.py`
Expected: FAIL — module missing.

- [ ] **Step 3: Implement `scripts/library_import.py`**

Insert `website/` on `sys.path`, then `from library.service import Library, UploadSpec`, `from library.storage import build_storage`. `collect_sources` walks the table from spec §10 (plus `outputs/analysis_extras/*/manifest.json` → `col_extras`/`doc`; skip `*-export.zip`, hidden files and files >200 MB). `run_import` calls `library.upload_many`, prints a per-collection summary, and returns the result. The CLI loads `--r2-env` (default `thesis-r2.env`, git-ignored) into `os.environ`, builds storage, exits 1 with a clear message when none is configured, and prints "Dry run — nothing written." when `--dry-run`.

- [ ] **Step 4: Run to verify pass**

Run: `.\.venv\Scripts\python.exe -m pytest -o addopts='' -q tests/test_library_import.py`
Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
git add scripts/library_import.py tests/test_library_import.py
git commit -m "feat(library): idempotent import of the local thesis folders"
```

---

### Task 14: Deployment config and docs

**Files:**
- Modify: `render.yaml` (drop the `disk:` block; add four R2 env slots with `sync: false`; keep admin vars)
- Modify: `.gitignore` (add `thesis-r2.env` beside `thesis-admin.env`)
- Modify: `notes/impl_private_admin.md` (workspace + R2 sections, honest limits)
- Modify: `scripts/private_admin.py` (print a pointer to `library_import.py` and R2 setup after `init`)

**Interfaces:**
- Consumes: everything above.
- Produces: no code interface.

- [ ] **Step 1: Edit the deployment config**

Remove the `disk:` block from `render.yaml`; add `THESIS_R2_ACCOUNT_ID`, `THESIS_R2_ACCESS_KEY_ID`, `THESIS_R2_SECRET_ACCESS_KEY`, `THESIS_R2_BUCKET`, `THESIS_R2_PREFIX` (value `thesis`) with `sync: false` except the prefix. Keep `THESIS_ADMIN_USER`, `THESIS_ADMIN_PASSWORD_HASH`, `THESIS_ADMIN_MAX_UPLOAD_MB`; remove `THESIS_ARCHIVE_DIR` from the deployed env (local-only fallback).

- [ ] **Step 2: Update the docs**

`notes/impl_private_admin.md`: add the library architecture, the R2 setup steps (bucket, API token, Render env, `thesis-r2.env`, import command), the manifest/audit behaviour, and the honest limits from spec §16. `scripts/private_admin.py`: after `init`, print the import command and the R2 variable names.

- [ ] **Step 3: Verify nothing broke**

Run: `.\.venv\Scripts\python.exe -m pytest -o addopts='' -q tests/test_private_admin.py tests/test_library_api.py tests/test_share.py`
Expected: all pass.

- [ ] **Step 4: Commit**

```bash
git add render.yaml .gitignore notes/impl_private_admin.md scripts/private_admin.py
git commit -m "chore(admin): R2 deployment config and operator docs"
```

---

### Task 15: Browser verification

**Files:**
- Create: `tests/test_admin_ui_playwright.py`

**Interfaces:**
- Consumes: the running app and every endpoint above.
- Produces: browser-level proof of the success criteria.

- [ ] **Step 1: Write the failing browser test**

```python
# tests/test_admin_ui_playwright.py
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
import pytest

playwright = pytest.importorskip("playwright.sync_api")
REPO = Path(__file__).resolve().parents[1]
PORT = 8198
BASE = f"http://127.0.0.1:{PORT}"

@pytest.fixture(scope="module")
def server(tmp_path_factory):
    root = tmp_path_factory.mktemp("archive")
    sys.path.insert(0, str(REPO / "website"))
    from admin import hash_password
    env = dict(os.environ)
    env.update({
        "THESIS_ARCHIVE_DIR": str(root),
        "THESIS_ADMIN_USER": "rajay",
        "THESIS_ADMIN_PASSWORD_HASH": hash_password("correct horse", iterations=200_000),
        "THESIS_ADMIN_MAX_UPLOAD_MB": "200",
    })
    for name in ("THESIS_R2_ACCOUNT_ID", "THESIS_R2_ACCESS_KEY_ID",
                 "THESIS_R2_SECRET_ACCESS_KEY", "THESIS_R2_BUCKET"):
        env.pop(name, None)
    proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "website.server:app",
                             "--port", str(PORT)], cwd=REPO, env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.time() + 60
        while time.time() < deadline:
            try:
                with urllib.request.urlopen(BASE + "/health", timeout=5):
                    break
            except Exception:
                time.sleep(0.5)
        else:
            pytest.skip("uvicorn test server did not come up")
        yield BASE
    finally:
        proc.terminate(); proc.wait(timeout=10)

def test_login_overview_and_library(server):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        errors = []
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.goto(server + "/admin")
        page.fill("#username", "rajay"); page.fill("#password", "correct horse")
        page.click("#loginBtn")
        page.wait_for_selector("#appView:not([hidden])")
        page.click("text=Library")
        assert page.locator("#viewRoot").inner_text().strip() != ""
        assert errors == []
        browser.close()

def test_phone_has_no_horizontal_overflow(server):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True)
        page.goto(server + "/admin")
        page.fill("#username", "rajay"); page.fill("#password", "correct horse")
        page.click("#loginBtn")
        page.wait_for_selector("#appView:not([hidden])")
        assert page.evaluate("document.documentElement.scrollWidth <= 390")
        browser.close()
```

- [ ] **Step 2: Run to verify failure, then implement what it exposes**

Run: `.\.venv\Scripts\python.exe -m pytest -o addopts='' -q tests/test_admin_ui_playwright.py`
Expected: FAIL on a missing selector or layout issue; fix the shell/view code, not the test's intent.

- [ ] **Step 3: Add the showcase/share and mobile-drawer tests**

Cover: create a showcase with one item, open presentation (ArrowRight advances, Esc exits), create a share link, open it in a fresh context (no cookie) and see the item, revoke it and see "no longer available"; at 390 open the library preview drawer and close it. Each test asserts `errors == []`.

- [ ] **Step 4: Run the full suite**

Run: `.\.venv\Scripts\python.exe -m pytest -o addopts='' -q`
Expected: all pass (browser tests skip cleanly where no browser exists).

- [ ] **Step 5: Commit**

```bash
git add tests/test_admin_ui_playwright.py
git commit -m "test(admin): browser coverage for the workspace and share links"
```

---

## Self-Review Notes

- Spec §1–§16 are covered: storage (§5 → Task 1), manifest (§6 → Task 2), service (§6 → Task 3), charts (§8 → Task 4), render (§11 → Task 5), API (§7 → Tasks 6–7), share (§9 → Task 8), frontend (§8 → Tasks 9–12), import (§10 → Task 13), config/deploy (§12 → Task 14), testing (§14 → every task + Task 15).
- Type consistency: `ObjectInfo`, `ManifestStore`, `Library`, `UploadSpec`, `LibraryError`, `charts_payload`, `render_markdown`, `stream_item` are each defined once and referenced by the same names later.
- Review Focus lines map to tests: oversized/interrupted upload → Task 3 + Task 6; Range → Task 1 + Task 6; non-ASCII names → Task 6; failed manifest write → Task 2 + Task 3; expired/revoked/guessed tokens → Task 8.
