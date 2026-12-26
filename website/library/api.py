"""Authenticated library API: items, files and collections.

Every route lives under ``/admin/api`` and is guarded by the hardened auth in
:mod:`website.admin`: a session cookie is required everywhere, and every
mutation additionally needs the ``X-Thesis-Admin: 1`` CSRF header (with the
Origin check that comes with it).

The browser never sees storage internals: items are returned through
:func:`_client_item` (which drops the storage key), and file bytes are proxied
from R2 or local disk by :func:`stream_item` - no presigned URL, credential or
bucket name is ever sent.

``stream_item`` is shared with the public share router (Task 8), so it keeps
the whole HTTP file contract here: a single ``Range`` header (``bytes=a-b``,
``bytes=a-``, ``bytes=-n``) answers 206, an unsatisfiable one 416 with
``Content-Range: bytes */size``, a malformed or multi-range one is ignored
and the whole file is served with 200 (RFC 9110). Inline display is only ever
allowed for verified ``%PDF`` bytes or raster images. Inline raster images can
also ask for ``thumb=1``: a small cached WebP preview for the gallery grid
(the lightbox and Open keep the full original).
"""

from __future__ import annotations

import csv
import io
import json
import logging
import re
import tempfile
import threading
from collections import OrderedDict
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

try:
    from .. import admin as admin_module
except ImportError:  # pragma: no cover - script / importlib spec mode
    import admin as admin_module  # type: ignore[no-redef]

from . import thumbs
from .charts import charts_payload
from .render import render_markdown
from .service import UNFILED_ID, Library, LibraryError, get_library
from .storage import Storage

log = logging.getLogger(__name__)

router = APIRouter()

#: Raster image types that may be shown inline (never SVG: it can script).
_RASTER_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}

#: One byte range only; anything else (a list, junk) is ignored per RFC 9110.
_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")

_UPLOAD_SPOOL_MAX = 8 * 1024 * 1024
_PREVIEW_LIMIT = 2 * 1024 * 1024

# Gallery thumbnails: the in-process LRU hot path for previews. Generation
# limits (serialized decode, pixel cap) and persistence live in thumbs.py.
_THUMB_CACHE_ENTRIES = 256
_THUMB_CACHE_BYTES = 32 * 1024 * 1024


class _Unsatisfiable(Exception):
    """The requested range cannot be answered from this object."""


# ---------------------------------------------------------------------------
# Small shared helpers
# ---------------------------------------------------------------------------
def _library() -> Library:
    library = get_library()
    if library is None:
        raise HTTPException(status_code=503, detail="Library storage is not configured.")
    return library


def _find_item(library: Library, item_id: str) -> dict:
    item = library.item(item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found.")
    return item


def _client_item(item: dict) -> dict:
    """An item safe for the browser: the storage key never leaves the server."""
    clean = dict(item)
    clean.pop("key", None)
    return clean


def _json(payload: dict, request: Request, status: int = 200) -> JSONResponse:
    return admin_module.json_response(payload, status=status, request=request)


async def _body(request: Request) -> dict:
    try:
        value = await request.json()
    except Exception:  # noqa: BLE001 - any parse failure is the same 400
        raise HTTPException(status_code=400, detail="Expected a JSON object.") from None
    if not isinstance(value, dict):
        raise HTTPException(status_code=400, detail="Expected a JSON object.")
    return value


async def _optional_body(request: Request) -> dict:
    """Like :func:`_body`, but an empty request body means ``{}``."""
    raw = await request.body()
    if not raw.strip():
        return {}
    try:
        value = json.loads(raw)
    except Exception:  # noqa: BLE001 - any parse failure is the same 400
        raise HTTPException(status_code=400, detail="Expected a JSON object.") from None
    if not isinstance(value, dict):
        raise HTTPException(status_code=400, detail="Expected a JSON object.")
    return value


def _raise_library_error(exc: LibraryError) -> None:
    raise HTTPException(status_code=exc.status, detail=exc.detail) from None


def _guess_type(filename: str) -> str:
    """A first-guess item type from the extension (the owner can edit it)."""
    ext = Path(filename).suffix.lower()
    if ext in _RASTER_TYPES or ext in (".svg", ".bmp", ".tif", ".tiff"):
        return "image"
    if ext == ".pdf":
        return "paper"
    if ext in (".csv", ".tsv", ".xlsx", ".xls", ".json", ".geojson", ".gpkg"):
        return "data"
    if ext in (".md", ".txt", ".rst"):
        return "note"
    if ext in (".doc", ".docx", ".odt", ".rtf"):
        return "doc"
    return "other"


def _decode_text(raw: bytes) -> str:
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def _read_capped(storage: Storage, key: str) -> bytes:
    info = storage.head(key)
    if info is None:
        raise HTTPException(status_code=404, detail="File not found.")
    if info.size <= 0:
        return b""
    chunks, _info = storage.get(key, 0, min(int(info.size), _PREVIEW_LIMIT) - 1)
    return b"".join(chunks)


# ---------------------------------------------------------------------------
# Library snapshot
# ---------------------------------------------------------------------------
@router.get("/admin/api/library")
def library_snapshot(
    request: Request,
    user: str = Depends(admin_module.require_session),
) -> JSONResponse:
    return _json(_library().snapshot(), request)


# ---------------------------------------------------------------------------
# Upload
# ---------------------------------------------------------------------------
@router.post("/admin/api/upload")
async def upload(
    request: Request,
    collection: str = "",
    name: str = "",
    user: str = Depends(admin_module.require_session),
    _csrf: None = Depends(admin_module.require_csrf),
) -> JSONResponse:
    library = _library()
    limit = admin_module.max_upload_bytes()
    filename = name or "file"
    spool = tempfile.SpooledTemporaryFile(max_size=_UPLOAD_SPOOL_MAX)
    size = 0
    try:
        async for chunk in request.stream():
            size += len(chunk)
            if size > limit:
                raise HTTPException(status_code=413, detail="File too large.")
            spool.write(chunk)
        spool.seek(0)
        try:
            item = library.upload(
                filename,
                spool,
                request.headers.get("content-type") or "",
                max_bytes=limit,
                collection=collection or UNFILED_ID,
                type=_guess_type(filename),
            )
        except LibraryError as exc:
            _raise_library_error(exc)
    finally:
        # An interrupted or oversized body closes here: no object, no entry.
        spool.close()
    admin_module.audit("upload", request, f"{filename} ({size} bytes)")
    return _json({"item": _client_item(item)}, request)


# ---------------------------------------------------------------------------
# Items
# ---------------------------------------------------------------------------
@router.post("/admin/api/items/{item_id}")
async def edit_item(
    item_id: str,
    request: Request,
    user: str = Depends(admin_module.require_session),
    _csrf: None = Depends(admin_module.require_csrf),
) -> JSONResponse:
    library = _library()
    patch = await _body(request)
    try:
        item = library.edit_item(item_id, patch)
    except LibraryError as exc:
        _raise_library_error(exc)
    admin_module.audit("item_edit", request, item_id)
    return _json({"item": _client_item(item)}, request)


@router.post("/admin/api/items/{item_id}/delete")
def delete_item(
    item_id: str,
    request: Request,
    user: str = Depends(admin_module.require_session),
    _csrf: None = Depends(admin_module.require_csrf),
) -> JSONResponse:
    library = _library()
    try:
        library.delete_item(item_id)
    except LibraryError as exc:
        _raise_library_error(exc)
    admin_module.audit("item_delete", request, item_id)
    return _json({"ok": True}, request)


# ---------------------------------------------------------------------------
# File streaming (shared with the public share router)
# ---------------------------------------------------------------------------
def _content_disposition(disposition: str, filename: str) -> str:
    """RFC 5987 disposition: UTF-8 form plus an ASCII fallback."""
    fallback = filename.encode("ascii", "replace").decode("ascii")
    fallback = fallback.replace("\\", "_").replace('"', "_")
    return (
        f'{disposition}; filename="{fallback}"; '
        f"filename*=UTF-8''{quote(filename, safe='')}"
    )


def _range(size: int, header: str | None) -> tuple[int, int] | None:
    """Parse one Range header; ``None`` means serve the whole file.

    Raises :class:`_Unsatisfiable` for a valid range that misses the object.
    """
    if not header:
        return None
    match = _RANGE_RE.match(header.strip())
    if not match:
        return None  # malformed or multi-range: RFC 9110 says ignore it
    first, last = match.groups()
    if not first and not last:
        return None
    if first:
        start = int(first)
        if start >= size:
            raise _Unsatisfiable
        end = size - 1 if not last else min(int(last), size - 1)
        if end < start:
            return None  # invalid spec (last < first): ignore the header
        return start, end
    suffix = int(last)
    if suffix <= 0 or size == 0:
        raise _Unsatisfiable
    return max(0, size - suffix), size - 1


# ---------------------------------------------------------------------------
# Thumbnails
# ---------------------------------------------------------------------------
class _ThumbCache:
    """Bounded LRU of generated thumbnails, keyed by storage key and size.

    Originals are immutable (their keys embed the sha256), so a cached preview
    never goes stale. Bounded by count and total bytes so a large library
    cannot grow the Render process without limit.
    """

    def __init__(self, max_entries: int = _THUMB_CACHE_ENTRIES,
                 max_bytes: int = _THUMB_CACHE_BYTES) -> None:
        self._max_entries = max_entries
        self._max_bytes = max_bytes
        self._lock = threading.Lock()
        self._data: OrderedDict[tuple, bytes] = OrderedDict()
        self._bytes = 0

    def get(self, key: tuple) -> bytes | None:
        with self._lock:
            value = self._data.get(key)
            if value is not None:
                self._data.move_to_end(key)
            return value

    def put(self, key: tuple, value: bytes) -> None:
        with self._lock:
            old = self._data.pop(key, None)
            if old is not None:
                self._bytes -= len(old)
            if len(value) > self._max_bytes:
                return
            self._data[key] = value
            self._bytes += len(value)
            while len(self._data) > self._max_entries or self._bytes > self._max_bytes:
                _old_key, dropped = self._data.popitem(last=False)
                self._bytes -= len(dropped)

    def clear(self) -> None:
        with self._lock:
            self._data.clear()
            self._bytes = 0


_THUMB_CACHE = _ThumbCache()


def _thumbnail_stored(storage: Storage, key: str) -> bytes | None:
    """The persisted preview for *key*, if present and a real WebP."""
    thumb_key = thumbs.thumb_key_for(key)
    if not thumb_key:
        return None
    try:
        info = storage.head(thumb_key)
        if info is None or not (0 < int(info.size) <= thumbs.THUMB_FILE_MAX):
            return None
        chunks, _info = storage.get(thumb_key)
        data = b"".join(chunks)
    except Exception:  # noqa: BLE001 - a storage hiccup just means regenerate
        return None
    return data if thumbs.is_webp(data) else None


def _thumbnail_store(storage: Storage, key: str, preview: bytes) -> None:
    """Persist *preview* beside its original; best effort, never raises."""
    thumb_key = thumbs.thumb_key_for(key)
    if not thumb_key:
        return
    try:
        storage.put(thumb_key, io.BytesIO(preview), len(preview), "image/webp")
    except Exception:  # noqa: BLE001 - the LRU still answers this worker
        log.warning("could not persist thumbnail for %s", key, exc_info=True)


def _thumbnail_response(data: bytes) -> Response:
    response = admin_module.security_headers(
        Response(content=data, media_type="image/webp")
    )
    # A preview derives from an immutable, content-addressed original; let the
    # browser keep it for a day instead of re-fetching on every gallery visit.
    response.headers["Cache-Control"] = "private, max-age=86400"
    return response


def stream_item(
    storage: Storage,
    item: dict,
    inline: bool,
    range_header: str | None,
    *,
    thumb: bool = False,
) -> Response:
    """One item's bytes as an HTTP response (200/206/416), safely typed.

    Inline is only allowed for raster images and verified ``%PDF`` magic; a
    ``.pdf`` that is not one is demoted to a download, any other type is a
    400. Attachments always go out as ``application/octet-stream`` so an
    uploaded file can never run as a page.

    With ``thumb=True`` an inline raster image is answered with a cached WebP
    preview instead of the original; undecodable or huge files fall back to
    the normal original response.
    """
    key = str(item.get("key") or "")
    filename = str(item.get("filename") or "file")
    info = storage.head(key) if key else None
    if info is None:
        raise HTTPException(status_code=404, detail="File not found.")
    size = int(info.size)
    ext = Path(filename).suffix.lower()

    if thumb and inline and range_header is None and ext in _RASTER_TYPES:
        cache_key = (key, size, thumbs.THUMB_VERSION)
        cached = _THUMB_CACHE.get(cache_key)
        if cached is not None:
            return _thumbnail_response(cached)
        if 0 < size <= thumbs.THUMB_SOURCE_MAX:
            stored = _thumbnail_stored(storage, key)
            if stored is not None:
                _THUMB_CACHE.put(cache_key, stored)
                return _thumbnail_response(stored)
            # A cold preview decodes a full original, so only a couple are
            # generated at once (thumbs.LIMITER): a burst of gallery tiles
            # queues here instead of exhausting a small worker's memory.
            # Waiting requests re-check the cache first, so duplicate tiles
            # share one decode.
            with thumbs.LIMITER:
                cached = _THUMB_CACHE.get(cache_key)
                if cached is None:
                    stored = _thumbnail_stored(storage, key)
                    if stored is not None:
                        _THUMB_CACHE.put(cache_key, stored)
                        return _thumbnail_response(stored)
                    raw_chunks, _info = storage.get(key)
                    preview = thumbs.thumbnail_bytes(b"".join(raw_chunks))
                    if preview is not None:
                        _thumbnail_store(storage, key, preview)
                        _THUMB_CACHE.put(cache_key, preview)
                        return _thumbnail_response(preview)
            # Undecodable or over the limits: serve the original inline.

    media = "application/octet-stream"
    disposition = "inline" if inline else "attachment"
    if inline:
        if ext in _RASTER_TYPES:
            media = _RASTER_TYPES[ext]
        else:
            magic_chunks, _info = storage.get(key, 0, 3)
            if b"".join(magic_chunks) == b"%PDF":
                media = "application/pdf"
            elif ext == ".pdf":
                # A PDF name with non-PDF bytes: download, never inline.
                inline = False
                disposition = "attachment"
            else:
                raise HTTPException(
                    status_code=400, detail="This type only downloads."
                )
    if not inline:
        media = "application/octet-stream"

    try:
        span = _range(size, range_header)
    except _Unsatisfiable:
        response = Response(status_code=416, media_type="text/plain")
        response.headers["Content-Range"] = f"bytes */{size}"
        response.headers["Accept-Ranges"] = "bytes"
        return admin_module.security_headers(response)

    if span is None:
        chunks, _info = storage.get(key)
        status, length = 200, size
    else:
        start, end = span
        chunks, _info = storage.get(key, start, end)
        status, length = 206, end - start + 1

    headers = {
        "Accept-Ranges": "bytes",
        "Content-Length": str(length),
        "Content-Disposition": _content_disposition(disposition, filename),
    }
    if span is not None:
        headers["Content-Range"] = f"bytes {span[0]}-{span[1]}/{size}"
    response = StreamingResponse(
        chunks, status_code=status, media_type=media, headers=headers
    )
    return admin_module.security_headers(response)


@router.get("/admin/api/items/{item_id}/file")
def item_file(
    item_id: str,
    request: Request,
    inline: int = 0,
    thumb: int = 0,
    user: str = Depends(admin_module.require_session),
) -> Response:
    library = _library()
    item = _find_item(library, item_id)
    range_header = request.headers.get("range")
    # One audit line per download, not one per Range request of a PDF viewer.
    if not inline and not range_header:
        admin_module.audit("download", request, str(item.get("filename") or item_id))
    return stream_item(
        library.storage, item, inline=bool(inline), range_header=range_header,
        thumb=bool(thumb),
    )


@router.get("/admin/api/items/{item_id}/csv")
def item_csv(
    item_id: str,
    request: Request,
    rows: int = 20,
    user: str = Depends(admin_module.require_session),
) -> JSONResponse:
    library = _library()
    item = _find_item(library, item_id)
    text = _decode_text(_read_capped(library.storage, str(item.get("key") or "")))
    parsed = list(csv.reader(io.StringIO(text)))
    columns = parsed[0] if parsed else []
    body_rows = parsed[1:]
    wanted = max(0, min(int(rows), 100))
    return _json(
        {
            "columns": columns,
            "rows": body_rows[:wanted],
            "total_rows": len(body_rows),
        },
        request,
    )


@router.get("/admin/api/items/{item_id}/render")
def item_render(
    item_id: str,
    request: Request,
    user: str = Depends(admin_module.require_session),
) -> JSONResponse:
    library = _library()
    item = _find_item(library, item_id)
    text = _decode_text(_read_capped(library.storage, str(item.get("key") or "")))
    return _json({"html": render_markdown(text)}, request)


# ---------------------------------------------------------------------------
# Collections
# ---------------------------------------------------------------------------
@router.post("/admin/api/collections")
async def create_collection(
    request: Request,
    user: str = Depends(admin_module.require_session),
    _csrf: None = Depends(admin_module.require_csrf),
) -> JSONResponse:
    library = _library()
    body = await _body(request)
    try:
        collection = library.create_collection(
            str(body.get("name") or ""), str(body.get("description") or "")
        )
    except LibraryError as exc:
        _raise_library_error(exc)
    admin_module.audit("collection_create", request, collection["id"])
    return _json({"collection": collection}, request)


@router.post("/admin/api/collections/{collection_id}")
async def update_collection(
    collection_id: str,
    request: Request,
    user: str = Depends(admin_module.require_session),
    _csrf: None = Depends(admin_module.require_csrf),
) -> JSONResponse:
    library = _library()
    patch = await _body(request)
    try:
        collection = library.update_collection(collection_id, patch)
    except LibraryError as exc:
        _raise_library_error(exc)
    admin_module.audit("collection_update", request, collection_id)
    return _json({"collection": collection}, request)


@router.post("/admin/api/collections/{collection_id}/delete")
def delete_collection(
    collection_id: str,
    request: Request,
    user: str = Depends(admin_module.require_session),
    _csrf: None = Depends(admin_module.require_csrf),
) -> JSONResponse:
    library = _library()
    try:
        library.delete_collection(collection_id)
    except LibraryError as exc:
        _raise_library_error(exc)
    admin_module.audit("collection_delete", request, collection_id)
    return _json({"ok": True}, request)


# ---------------------------------------------------------------------------
# Thesis
# ---------------------------------------------------------------------------
#: The thesis fields a client may send; anything else in the body is ignored.
_THESIS_KEYS = ("title", "subtitle", "overview_md", "chapters", "pinned")


@router.get("/admin/api/thesis")
def get_thesis(
    request: Request,
    user: str = Depends(admin_module.require_session),
) -> JSONResponse:
    thesis = _library().snapshot().get("thesis") or {}
    return _json({"thesis": thesis}, request)


@router.post("/admin/api/thesis")
async def save_thesis(
    request: Request,
    user: str = Depends(admin_module.require_session),
    _csrf: None = Depends(admin_module.require_csrf),
) -> JSONResponse:
    library = _library()
    body = await _body(request)
    patch = {key: body[key] for key in _THESIS_KEYS if key in body}
    try:
        thesis = library.save_thesis(patch)
    except LibraryError as exc:
        _raise_library_error(exc)
    admin_module.audit("thesis_save", request, ", ".join(sorted(patch)))
    return _json({"thesis": thesis}, request)


# ---------------------------------------------------------------------------
# Showcases and shares
# ---------------------------------------------------------------------------
#: The showcase fields a client may send; anything else in the body is ignored.
_SHOWCASE_KEYS = ("id", "title", "subtitle", "sections")


def _check_section_items(library: Library, sections: object) -> None:
    """Refuse a showcase that points at items the library does not hold.

    Malformed sections are left to the service, which answers its own 400.
    """
    if not isinstance(sections, list):
        return
    for raw in sections:
        if not isinstance(raw, dict):
            continue
        item_ids = raw.get("item_ids") or []
        if not isinstance(item_ids, list):
            continue
        for item_id in item_ids:
            if library.item(str(item_id)) is None:
                raise HTTPException(
                    status_code=400, detail=f"Unknown item id: {item_id}."
                )


@router.post("/admin/api/showcases")
async def save_showcase(
    request: Request,
    user: str = Depends(admin_module.require_session),
    _csrf: None = Depends(admin_module.require_csrf),
) -> JSONResponse:
    library = _library()
    body = await _body(request)
    payload = {key: body[key] for key in _SHOWCASE_KEYS if key in body}
    _check_section_items(library, payload.get("sections"))
    try:
        showcase = library.save_showcase(payload)
    except LibraryError as exc:
        _raise_library_error(exc)
    admin_module.audit("showcase_save", request, showcase["id"])
    return _json({"showcase": showcase}, request)


@router.post("/admin/api/showcases/{showcase_id}/delete")
def delete_showcase(
    showcase_id: str,
    request: Request,
    user: str = Depends(admin_module.require_session),
    _csrf: None = Depends(admin_module.require_csrf),
) -> JSONResponse:
    library = _library()
    try:
        library.delete_showcase(showcase_id)
    except LibraryError as exc:
        _raise_library_error(exc)
    admin_module.audit("showcase_delete", request, showcase_id)
    return _json({"ok": True}, request)


@router.post("/admin/api/showcases/{showcase_id}/share")
async def create_share(
    showcase_id: str,
    request: Request,
    user: str = Depends(admin_module.require_session),
    _csrf: None = Depends(admin_module.require_csrf),
) -> JSONResponse:
    library = _library()
    body = await _optional_body(request)
    try:
        share, token = library.create_share(
            showcase_id,
            days=body.get("days", 14),
            allow_download=body.get("allow_download", False),
        )
    except LibraryError as exc:
        _raise_library_error(exc)
    admin_module.audit("share_create", request, f"{showcase_id}/{share['id']}")
    # The raw token leaves the server exactly once; only its hash is stored.
    return _json(
        {
            "id": share["id"],
            "token": token,
            "url": f"/s/{token}",
            "expires_at": share["expires_at"],
        },
        request,
    )


@router.post("/admin/api/showcases/{showcase_id}/shares/{share_id}/revoke")
def revoke_share(
    showcase_id: str,
    share_id: str,
    request: Request,
    user: str = Depends(admin_module.require_session),
    _csrf: None = Depends(admin_module.require_csrf),
) -> JSONResponse:
    library = _library()
    try:
        library.revoke_share(showcase_id, share_id)
    except LibraryError as exc:
        _raise_library_error(exc)
    admin_module.audit("share_revoke", request, f"{showcase_id}/{share_id}")
    return _json({"ok": True}, request)


# ---------------------------------------------------------------------------
# Charts
# ---------------------------------------------------------------------------
@router.get("/admin/api/charts")
def charts(
    request: Request,
    user: str = Depends(admin_module.require_session),
) -> JSONResponse:
    return _json({"charts": charts_payload(_library())}, request)
