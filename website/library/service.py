"""The thesis library service: items, collections, thesis, showcases, shares.

Every mutation goes through :class:`~library.manifest.ManifestStore`, so the
in-memory manifest is written through before it is swapped into the cache.
File bytes and the manifest are kept consistent as far as they can be:

- an upload is fully received, hashed and size-checked *before* anything is
  stored or recorded, so an interrupted or oversized upload leaves neither a
  manifest entry nor a stored object;
- the object is written before its manifest entry, and removed again if the
  manifest write fails (best effort - a failure there is logged);
- a delete removes the manifest entry first, so a failed object delete can
  only leave an orphan in storage, never a listed item with no bytes.

Keys are server-generated: ``<prefix>/files/<sha256>/<safe-name>``.
"""

from __future__ import annotations

import copy
import hashlib
import hmac
import logging
import mimetypes
import os
import re
import secrets
import tempfile
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import BinaryIO

from .manifest import ManifestStore, strip_for_client
from .storage import Storage, build_storage, storage_prefix, storage_signature
from .thumbs import thumb_key_for

log = logging.getLogger(__name__)

UNFILED_ID = "col_unfiled"

DEFAULT_COLLECTIONS: list[dict] = [
    {"id": "col_refs", "name": "References", "order": 10, "description": ""},
    {"id": "col_studypapers", "name": "Study papers", "order": 20, "description": ""},
    {"id": "col_figures", "name": "Figures", "order": 30, "description": ""},
    {"id": "col_demofigures", "name": "Demo figures", "order": 40, "description": ""},
    {"id": "col_reports", "name": "Reports", "order": 50, "description": ""},
    {"id": "col_extras", "name": "Analysis extras", "order": 60, "description": ""},
    {"id": "col_notes", "name": "Notes", "order": 70, "description": ""},
    {"id": "col_docs", "name": "Docs", "order": 80, "description": ""},
    {"id": "col_data", "name": "Data", "order": 90, "description": ""},
    {
        "id": UNFILED_ID,
        "name": "Unfiled",
        "order": 1000,
        "description": "Items not filed in a collection.",
    },
]

_ITEM_FIELDS = ("title", "description", "tags", "type", "collection", "pinned")
_COLLECTION_FIELDS = ("name", "description", "order")
_THESIS_FIELDS = ("title", "subtitle", "overview_md", "chapters", "pinned")
_SHARE_MIN_DAYS = 1
_SHARE_MAX_DAYS = 90
_UPLOAD_CHUNK = 1024 * 1024
_SPOOL_MAX = 8 * 1024 * 1024
_DEFAULT_MAX_UPLOAD_MB = 200
_UNSAFE_NAME = re.compile(r"[^\w.\- ]+", re.UNICODE)
_WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{n}" for n in range(1, 10)),
    *(f"LPT{n}" for n in range(1, 10)),
}


class LibraryError(Exception):
    """A refused library operation, carrying the HTTP status to answer."""

    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status = status
        self.detail = detail


@dataclass
class UploadSpec:
    filename: str
    source_path: Path
    collection: str
    type: str
    title: str = ""
    description: str = ""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _now_iso() -> str:
    return _now().strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _new_id(prefix: str) -> str:
    return f"{prefix}{secrets.token_hex(6)}"


def safe_filename(filename: str) -> str:
    """A display-safe file name for a storage key (never a path)."""
    base = str(filename or "").replace("\\", "/").rsplit("/", 1)[-1].strip()
    base = _UNSAFE_NAME.sub("-", base)
    base = re.sub(r"-{2,}", "-", base).strip(" .-")
    if base.split(".")[0].upper() in _WINDOWS_RESERVED:
        # "CON.pdf" is still the CON device on Windows, whatever the extension.
        base = f"_{base}"
    return base[:150] or "file"


def _basename(filename: str) -> str:
    return str(filename or "").replace("\\", "/").rsplit("/", 1)[-1]


def _default_title(filename: str) -> str:
    stem = Path(_basename(filename)).stem
    return stem or _basename(filename) or "Untitled"


def _guess_mime(filename: str) -> str:
    return mimetypes.guess_type(filename)[0] or "application/octet-stream"


def _max_upload_bytes() -> int:
    raw = os.environ.get("THESIS_ADMIN_MAX_UPLOAD_MB")
    try:
        mb = int(raw) if raw not in (None, "") else _DEFAULT_MAX_UPLOAD_MB
    except ValueError:
        mb = _DEFAULT_MAX_UPLOAD_MB
    return max(0, mb) * 1024 * 1024


def _require_dict(value: object, what: str) -> dict:
    if not isinstance(value, dict):
        raise LibraryError(400, f"{what} must be an object.")
    return value


def _clean_item_field(field: str, value: object) -> object:
    if field == "tags":
        if not isinstance(value, list):
            raise LibraryError(400, "tags must be a list.")
        return [str(tag) for tag in value]
    if field == "pinned":
        return bool(value)
    if field == "title":
        if not isinstance(value, str):
            raise LibraryError(400, "title must be text.")
        return value.strip()
    if field in ("description", "type", "collection"):
        if not isinstance(value, str):
            raise LibraryError(400, f"{field} must be text.")
        return value
    raise LibraryError(400, f"{field} cannot be edited.")


def _normalize_chapters(value: object) -> list[dict]:
    if not isinstance(value, list):
        raise LibraryError(400, "chapters must be a list.")
    chapters = []
    for raw in value:
        chapter = _require_dict(raw, "each chapter")
        item_ids = chapter.get("item_ids") or []
        if not isinstance(item_ids, list):
            raise LibraryError(400, "chapter item_ids must be a list.")
        chapters.append(
            {
                "id": str(chapter.get("id") or _new_id("ch_")),
                "title": str(chapter.get("title") or ""),
                "status": str(chapter.get("status") or "drafting"),
                "notes": str(chapter.get("notes") or ""),
                "item_ids": [str(item_id) for item_id in item_ids],
            }
        )
    return chapters


def _clean_thesis_field(field: str, value: object) -> object:
    if field == "chapters":
        return _normalize_chapters(value)
    if field == "pinned":
        if not isinstance(value, list):
            raise LibraryError(400, "pinned must be a list.")
        return [str(item_id) for item_id in value]
    if not isinstance(value, str):
        raise LibraryError(400, f"{field} must be text.")
    return value


def _normalize_sections(value: object) -> list[dict]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise LibraryError(400, "sections must be a list.")
    sections = []
    for raw in value:
        section = _require_dict(raw, "each section")
        item_ids = section.get("item_ids") or []
        if not isinstance(item_ids, list):
            raise LibraryError(400, "section item_ids must be a list.")
        sections.append(
            {
                "heading": str(section.get("heading") or ""),
                "note": str(section.get("note") or ""),
                "item_ids": [str(item_id) for item_id in item_ids],
            }
        )
    return sections


class Library:
    """The single-user research library, backed by storage + manifest."""

    def __init__(self, storage: Storage):
        self.storage = storage
        self.manifest = ManifestStore(storage)

    # -- read -------------------------------------------------------------

    def snapshot(self) -> dict:
        """The client payload: lists sorted for display, no keys or hashes."""
        self._ensure_defaults()
        data = strip_for_client(self.manifest.read())
        items = sorted(
            data.get("items", {}).values(),
            key=lambda item: item.get("added_at") or "",
            reverse=True,
        )
        collections = sorted(
            data.get("collections", {}).values(),
            key=lambda col: (
                col.get("order") if isinstance(col.get("order"), int) else 0,
                str(col.get("name") or "").casefold(),
            ),
        )
        showcases = sorted(
            data.get("showcases", {}).values(),
            key=lambda shw: shw.get("updated_at") or "",
            reverse=True,
        )
        return {
            "v": data.get("v"),
            "updated_at": data.get("updated_at") or "",
            "items": items,
            "collections": collections,
            "showcases": showcases,
            "thesis": data.get("thesis") or {},
            "audit": data.get("audit") or [],
            "storage": self._storage_info(),
        }

    def item(self, item_id: str) -> dict | None:
        value = self.manifest.read()["items"].get(item_id)
        return copy.deepcopy(value) if value is not None else None

    def item_by_filename(
        self, filename: str, source_contains: str = ""
    ) -> dict | None:
        wanted = _basename(filename).casefold()
        needle = (source_contains or "").casefold()
        matches = [
            item
            for item in self.manifest.read()["items"].values()
            if str(item.get("filename") or "").casefold() == wanted
            and (not needle or needle in str(item.get("source") or "").casefold())
        ]
        if not matches:
            return None
        matches.sort(key=lambda item: item.get("added_at") or "", reverse=True)
        return copy.deepcopy(matches[0])

    # -- defaults ---------------------------------------------------------

    def _ensure_defaults(self) -> None:
        """Seed the default collections the first time the library is used.

        Only an *empty* collection set is seeded, so a collection the owner
        deletes stays deleted.
        """
        if self.manifest.read().get("collections"):
            return

        def apply(data: dict) -> None:
            collections = data.setdefault("collections", {})
            for spec in DEFAULT_COLLECTIONS:
                collections.setdefault(spec["id"], copy.deepcopy(spec))

        self.manifest.mutate(apply)

    # -- uploads ----------------------------------------------------------

    def _find_by_sha(self, data: dict, sha: str) -> dict | None:
        for item in data.get("items", {}).values():
            if item.get("sha256") == sha:
                return item
        return None

    def _delete_object(self, key: str) -> None:
        try:
            self.storage.delete(key)
        except Exception:  # noqa: BLE001 - an orphan is logged, never fatal
            log.warning("could not delete library object %s", key, exc_info=True)

    def _item_record(
        self,
        *,
        filename: str,
        sha: str,
        size: int,
        content_type: str,
        key: str,
        collection: str,
        title: str,
        description: str,
        type: str,
        source: str,
    ) -> dict:
        now = _now_iso()
        display_name = _basename(filename) or "file"
        return {
            "id": _new_id("itm_"),
            "title": (title or "").strip() or _default_title(display_name),
            "description": description or "",
            "tags": [],
            "type": type or "other",
            "collection": collection or UNFILED_ID,
            "filename": display_name,
            "mime": content_type or "application/octet-stream",
            "size": size,
            "sha256": sha,
            "key": key,
            "source": source or "",
            "added_at": now,
            "updated_at": now,
            "pinned": False,
        }

    def _ingest(
        self,
        filename: str,
        stream: BinaryIO,
        content_type: str,
        *,
        max_bytes: int,
        collection: str,
        title: str,
        description: str,
        type: str,
        source: str,
    ) -> tuple[dict | None, dict | None]:
        """Receive one upload; return ``(item, existing)``.

        Exactly one is set: ``existing`` when the hash is already in the
        library, ``item`` when it was added. Read errors, oversized bodies
        and storage failures propagate before any manifest entry exists.
        """
        spool = tempfile.SpooledTemporaryFile(max_size=_SPOOL_MAX)
        try:
            digest = hashlib.sha256()
            size = 0
            while True:
                chunk = stream.read(_UPLOAD_CHUNK)
                if not chunk:
                    break
                size += len(chunk)
                if size > max_bytes:
                    raise LibraryError(
                        413, f"File is larger than the {max_bytes}-byte upload limit."
                    )
                digest.update(chunk)
                spool.write(chunk)
            sha = digest.hexdigest()

            existing = self._find_by_sha(self.manifest.read(), sha)
            if existing is not None:
                return None, copy.deepcopy(existing)

            key = f"{storage_prefix()}/files/{sha}/{safe_filename(filename)}"
            spool.seek(0)
            self.storage.put(
                key, spool, size, content_type or "application/octet-stream"
            )
            item = self._item_record(
                filename=filename,
                sha=sha,
                size=size,
                content_type=content_type,
                key=key,
                collection=collection,
                title=title,
                description=description,
                type=type,
                source=source,
            )
            duplicated: list[dict] = []

            def add(data: dict) -> None:
                # Re-check under the manifest lock: two concurrent uploads of
                # the same bytes must still produce exactly one entry.
                winner = self._find_by_sha(data, sha)
                if winner is not None:
                    duplicated.append(copy.deepcopy(winner))
                    return
                data["items"][item["id"]] = item

            try:
                self.manifest.mutate(add)
            except Exception:
                self._delete_object(key)
                raise
            if duplicated:
                if duplicated[0].get("key") != key:
                    self._delete_object(key)
                return None, duplicated[0]
            return copy.deepcopy(item), None
        finally:
            spool.close()

    def upload(
        self,
        filename: str,
        stream: BinaryIO,
        content_type: str,
        *,
        max_bytes: int,
        collection: str = UNFILED_ID,
        title: str = "",
        description: str = "",
        type: str = "",
    ) -> dict:
        item, existing = self._ingest(
            filename,
            stream,
            content_type,
            max_bytes=max_bytes,
            collection=collection,
            title=title,
            description=description,
            type=type,
            source="",
        )
        if existing is not None:
            raise LibraryError(
                409, f'Already in the library as "{existing["title"]}".'
            )
        if item is None:  # _ingest returns exactly one of item / existing
            raise LibraryError(500, "Upload produced no item.")
        return item

    def upload_many(self, specs: list[UploadSpec]) -> dict:
        """Import many files; one bad file never aborts the batch."""
        result: dict = {"added": [], "skipped": [], "failed": []}
        max_bytes = _max_upload_bytes()
        for spec in specs:
            try:
                with open(Path(spec.source_path), "rb") as handle:
                    item, existing = self._ingest(
                        spec.filename,
                        handle,
                        _guess_mime(spec.filename),
                        max_bytes=max_bytes,
                        collection=spec.collection,
                        title=spec.title,
                        description=spec.description,
                        type=spec.type,
                        source=str(spec.source_path),
                    )
            except LibraryError as exc:
                result["failed"].append(
                    {
                        "filename": spec.filename,
                        "error": exc.detail,
                        "status": exc.status,
                    }
                )
                continue
            except Exception as exc:  # noqa: BLE001 - reported, batch continues
                result["failed"].append(
                    {"filename": spec.filename, "error": str(exc) or type(exc).__name__}
                )
                continue
            if existing is not None:
                result["skipped"].append(
                    {
                        "filename": spec.filename,
                        "id": existing["id"],
                        "title": existing["title"],
                        "reason": "duplicate",
                    }
                )
            else:
                result["added"].append(item)
        return result

    # -- items ------------------------------------------------------------

    def edit_item(self, item_id: str, patch: dict) -> dict:
        patch = _require_dict(patch, "patch")
        updated: dict = {}

        def apply(data: dict) -> None:
            item = data["items"].get(item_id)
            if item is None:
                raise LibraryError(404, "Item not found.")
            for field in _ITEM_FIELDS:
                if field in patch:
                    item[field] = _clean_item_field(field, patch[field])
            item["updated_at"] = _now_iso()
            updated.update(copy.deepcopy(item))

        self.manifest.mutate(apply)
        return updated

    def delete_item(self, item_id: str) -> None:
        removed: dict = {}

        def apply(data: dict) -> None:
            item = data["items"].pop(item_id, None)
            if item is None:
                raise LibraryError(404, "Item not found.")
            removed.update(item)

        self.manifest.mutate(apply)
        key = removed.get("key")
        if key:
            self._delete_object(key)
            # The persisted gallery preview (if one was ever generated) lives
            # under a derived key; remove it with the original.
            thumb_key = thumb_key_for(key)
            if thumb_key:
                self._delete_object(thumb_key)

    # -- collections ------------------------------------------------------

    def create_collection(self, name: str, description: str = "") -> dict:
        name = (name or "").strip()
        if not name:
            raise LibraryError(400, "Collection name is required.")
        self._ensure_defaults()
        created: dict = {}

        def apply(data: dict) -> None:
            collections = data["collections"]
            order = (
                max(
                    [
                        col.get("order", 0)
                        for col in collections.values()
                        if col.get("id") != UNFILED_ID
                    ]
                    or [0]
                )
                + 10
            )
            col = {
                "id": _new_id("col_"),
                "name": name,
                "order": order,
                "description": description or "",
            }
            collections[col["id"]] = col
            created.update(copy.deepcopy(col))

        self.manifest.mutate(apply)
        return created

    def update_collection(self, cid: str, patch: dict) -> dict:
        patch = _require_dict(patch, "patch")
        updated: dict = {}

        def apply(data: dict) -> None:
            col = data["collections"].get(cid)
            if col is None:
                raise LibraryError(404, "Collection not found.")
            for field in _COLLECTION_FIELDS:
                if field not in patch:
                    continue
                value = patch[field]
                if field == "order":
                    if isinstance(value, bool) or not isinstance(value, int):
                        raise LibraryError(400, "order must be an integer.")
                    col["order"] = value
                else:
                    if not isinstance(value, str):
                        raise LibraryError(400, f"{field} must be text.")
                    if field == "name":
                        value = value.strip()
                        if not value:
                            raise LibraryError(400, "Collection name is required.")
                    col[field] = value
            updated.update(copy.deepcopy(col))

        self.manifest.mutate(apply)
        return updated

    def delete_collection(self, cid: str) -> None:
        if cid == UNFILED_ID:
            raise LibraryError(400, "The Unfiled collection cannot be deleted.")

        def apply(data: dict) -> None:
            collections = data["collections"]
            if cid not in collections:
                raise LibraryError(404, "Collection not found.")
            del collections[cid]
            collections.setdefault(UNFILED_ID, copy.deepcopy(DEFAULT_COLLECTIONS[-1]))
            now = _now_iso()
            for item in data["items"].values():
                if item.get("collection") == cid:
                    item["collection"] = UNFILED_ID
                    item["updated_at"] = now

        self.manifest.mutate(apply)

    # -- thesis -----------------------------------------------------------

    def save_thesis(self, patch: dict) -> dict:
        patch = _require_dict(patch, "patch")
        saved: dict = {}

        def apply(data: dict) -> None:
            thesis = data.setdefault("thesis", {})
            for field in _THESIS_FIELDS:
                if field in patch:
                    thesis[field] = _clean_thesis_field(field, patch[field])
            saved.update(copy.deepcopy(thesis))

        self.manifest.mutate(apply)
        return saved

    # -- showcases --------------------------------------------------------

    def save_showcase(self, payload: dict) -> dict:
        payload = _require_dict(payload, "showcase")
        sid = payload.get("id") or None
        saved: dict = {}

        def apply(data: dict) -> None:
            showcases = data["showcases"]
            if sid:
                showcase = showcases.get(sid)
                if showcase is None:
                    raise LibraryError(404, "Showcase not found.")
            else:
                showcase = {
                    "id": _new_id("shw_"),
                    "created_at": _now_iso(),
                    "shares": [],
                    "sections": [],
                }
                showcases[showcase["id"]] = showcase
            if "title" in payload or not sid:
                showcase["title"] = str(payload.get("title") or "").strip()
            if not showcase.get("title"):
                raise LibraryError(400, "Showcase title is required.")
            if "subtitle" in payload:
                showcase["subtitle"] = str(payload.get("subtitle") or "")
            if "sections" in payload:
                showcase["sections"] = _normalize_sections(payload.get("sections"))
            showcase["updated_at"] = _now_iso()
            saved.update(copy.deepcopy(showcase))

        self.manifest.mutate(apply)
        return saved

    def delete_showcase(self, sid: str) -> None:
        def apply(data: dict) -> None:
            if data["showcases"].pop(sid, None) is None:
                raise LibraryError(404, "Showcase not found.")

        self.manifest.mutate(apply)

    # -- shares -----------------------------------------------------------

    def create_share(
        self, sid: str, days: int = 14, allow_download: bool = False
    ) -> tuple[dict, str]:
        try:
            days = int(days)
        except (TypeError, ValueError):
            raise LibraryError(400, "days must be a number.") from None
        days = max(_SHARE_MIN_DAYS, min(_SHARE_MAX_DAYS, days))
        token = secrets.token_urlsafe(32)
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        created: dict = {}

        def apply(data: dict) -> None:
            showcase = data["showcases"].get(sid)
            if showcase is None:
                raise LibraryError(404, "Showcase not found.")
            now = _now()
            share = {
                "id": _new_id("shr_"),
                "token_sha256": digest,
                "created_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "expires_at": (now + timedelta(days=days)).strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                ),
                "revoked_at": None,
                "allow_download": bool(allow_download),
                "views": 0,
                "last_viewed_at": None,
            }
            showcase.setdefault("shares", []).append(share)
            showcase["updated_at"] = share["created_at"]
            created.update(copy.deepcopy(share))

        self.manifest.mutate(apply)
        return created, token

    def revoke_share(self, sid: str, share_id: str) -> None:
        def apply(data: dict) -> None:
            showcase = data["showcases"].get(sid)
            if showcase is None:
                raise LibraryError(404, "Showcase not found.")
            share = next(
                (
                    entry
                    for entry in showcase.get("shares") or []
                    if entry.get("id") == share_id
                ),
                None,
            )
            if share is None:
                raise LibraryError(404, "Share not found.")
            if not share.get("revoked_at"):
                share["revoked_at"] = _now_iso()

        self.manifest.mutate(apply)

    def find_share(self, token: str) -> tuple[dict, dict] | None:
        """Resolve a raw share token, or ``None``.

        Unknown, expired and revoked tokens are deliberately
        indistinguishable: all of them return ``None``.
        """
        if not isinstance(token, str) or not token:
            return None
        digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
        now = _now()
        for showcase in self.manifest.read().get("showcases", {}).values():
            for share in showcase.get("shares") or []:
                stored = share.get("token_sha256")
                if not isinstance(stored, str) or not hmac.compare_digest(
                    stored.encode("utf-8"), digest.encode("ascii")
                ):
                    continue
                if share.get("revoked_at"):
                    continue
                expires = _parse_iso(share.get("expires_at"))
                if expires is None or expires <= now:
                    continue
                clean_showcase = strip_for_client(
                    {"showcases": {showcase["id"]: showcase}}
                )["showcases"][showcase["id"]]
                clean_share = copy.deepcopy(share)
                clean_share.pop("token_sha256", None)
                return clean_showcase, clean_share
        return None

    def touch_share(self, sid: str, share_id: str) -> None:
        """Count one view of a share (silent when it no longer exists)."""

        def apply(data: dict) -> None:
            showcase = data["showcases"].get(sid)
            if showcase is None:
                return
            share = next(
                (
                    entry
                    for entry in showcase.get("shares") or []
                    if entry.get("id") == share_id
                ),
                None,
            )
            if share is None:
                return
            share["views"] = int(share.get("views") or 0) + 1
            share["last_viewed_at"] = _now_iso()

        self.manifest.mutate(apply)

    # -- audit / storage --------------------------------------------------

    def audit(self, action: str, detail: str = "", ok: bool = True, ip: str = "") -> None:
        self.manifest.audit(action, detail=detail, ok=ok, ip=ip)

    def _storage_info(self) -> dict:
        kind = getattr(self.storage, "kind", "unknown")
        if kind == "local":
            target = str(getattr(self.storage, "root", ""))
        elif kind == "r2":
            target = "/".join(
                part
                for part in (
                    str(getattr(self.storage, "bucket", "")),
                    str(getattr(self.storage, "prefix", "")),
                )
                if part
            )
        else:
            target = ""
        return {"kind": kind, "target": target}


_LIBRARY_CACHE: dict[tuple, Library] = {}
_LIBRARY_LOCK = threading.Lock()


def get_library() -> Library | None:
    """The process-wide library for the configured storage, or ``None``."""
    signature = storage_signature()
    if signature == ("none",):
        return None
    with _LIBRARY_LOCK:
        library = _LIBRARY_CACHE.get(signature)
        if library is None:
            storage = build_storage()
            if storage is None:
                return None
            library = Library(storage)
            _LIBRARY_CACHE[signature] = library
        return library


def reset_library_for_tests() -> None:
    with _LIBRARY_LOCK:
        _LIBRARY_CACHE.clear()
