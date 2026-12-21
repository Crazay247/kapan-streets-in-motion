"""Public share router: a read-only showcase behind an expiring token.

Every route here is public - the token in the path is the only credential -
and every one of them resolves the token through
:meth:`library.service.Library.find_share` first. That lookup compares a
SHA-256 digest in constant time and returns ``None`` for unknown, expired and
revoked tokens alike, so all three answer the same bare 404: a visitor can
never tell a dead link from a guessed one.

What a share can reach is only what its showcase sections list. The item
route re-checks that membership, so a valid token never becomes a way to
read the rest of the library, and nothing here ever returns a storage key,
hash or the manifest. File bytes are proxied by :func:`library.api.stream_item`
(the same Range-aware streaming the admin API uses); markdown is rendered
server-side by :func:`library.render.render_markdown` so the page needs no
admin route to display it.
"""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response

try:
    from .. import admin as admin_module
except ImportError:  # pragma: no cover - script / importlib spec mode
    import admin as admin_module  # type: ignore[no-redef]

from .api import stream_item
from .render import render_markdown
from .service import Library, get_library

log = logging.getLogger(__name__)

router = APIRouter()

#: The share page's own assets (index.html, share.css, share.js).
STATIC_DIR = Path(__file__).resolve().parents[1] / "static" / "share"

#: Types the page may show inline - the same promise ``stream_item`` keeps:
#: verified PDF bytes and raster images only (never SVG, which can script).
_INLINE_MIME = frozenset({
    "application/pdf",
    "image/png",
    "image/jpeg",
    "image/webp",
    "image/gif",
})

#: Extensions treated as markdown, so their text is rendered server-side.
_MARKDOWN_EXT = frozenset({".md", ".markdown", ".mdown", ".mkd"})

#: Cap on the markdown text read into the page (the rest is not displayed).
_MARKDOWN_LIMIT = 2 * 1024 * 1024

#: Served only until the real page assets are installed (they are written by
#: the share-page task): a valid token still answers 200 with a plain shell
#: instead of pretending the link is dead. No inline style or script - the
#: strict CSP forbids both.
_FALLBACK_INDEX = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<title>Shared research</title>
<link rel="stylesheet" href="/s/assets/share.css">
</head>
<body>
<main id="shareRoot">
<p>This shared page is not available yet: the share page assets are not installed on this server.</p>
</main>
<script src="/s/assets/share.js" defer></script>
</body>
</html>
"""


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _not_found() -> HTTPException:
    """The one answer for a bad token: a bare 404, no detail."""
    return HTTPException(status_code=404)


def _resolve(token: str) -> tuple[Library, dict, dict]:
    """The library, showcase and share for *token*, or a bare 404.

    Fails closed (spec §4): nothing resolves unless one storage backend and
    the admin password hash are configured, and the lookup itself treats
    unknown, expired and revoked tokens identically.
    """
    library = get_library()
    if library is None or not admin_module.enabled():
        raise _not_found()
    found = library.find_share(token)
    if found is None:
        raise _not_found()
    showcase, share = found
    return library, showcase, share


def _shared_item_ids(showcase: dict) -> set[str]:
    """Every item id the showcase's sections list - the share's whole scope."""
    ids: set[str] = set()
    for section in showcase.get("sections") or []:
        if not isinstance(section, dict):
            continue
        for item_id in section.get("item_ids") or []:
            ids.add(str(item_id))
    return ids


def _is_markdown(item: dict) -> bool:
    mime = str(item.get("mime") or "").split(";", 1)[0].strip().lower()
    if mime in ("text/markdown", "text/x-markdown"):
        return True
    return Path(str(item.get("filename") or "")).suffix.lower() in _MARKDOWN_EXT


def _inline_ok(item: dict) -> bool:
    mime = str(item.get("mime") or "").split(";", 1)[0].strip().lower()
    return mime in _INLINE_MIME


def _markdown_html(library: Library, item: dict) -> str:
    """The item's text rendered and sanitized (empty when unreadable)."""
    key = str(item.get("key") or "")
    info = library.storage.head(key) if key else None
    if info is None or int(info.size) <= 0:
        return ""
    chunks, _info = library.storage.get(key, 0, min(int(info.size), _MARKDOWN_LIMIT) - 1)
    raw = b"".join(chunks)
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    return render_markdown(text)


def _public_item(library: Library, item: dict) -> dict:
    """One item as the share page may see it: no key, hash or source path."""
    entry = {
        "id": str(item.get("id") or ""),
        "title": str(item.get("title") or ""),
        "type": str(item.get("type") or "other"),
        "mime": str(item.get("mime") or "application/octet-stream"),
        "size": int(item.get("size") or 0),
        "inline_ok": _inline_ok(item),
    }
    if _is_markdown(item):
        entry["html"] = _markdown_html(library, item)
    return entry


def _asset(name: str, media_type: str) -> Response:
    path = STATIC_DIR / name
    if not path.is_file():
        raise _not_found()
    return admin_module.security_headers(FileResponse(path, media_type=media_type))


# ---------------------------------------------------------------------------
# Assets (declared before /s/{token} so a name is never read as a token)
# ---------------------------------------------------------------------------
@router.get("/s/assets/share.css")
def share_css() -> Response:
    return _asset("share.css", "text/css")


@router.get("/s/assets/share.js")
def share_js() -> Response:
    return _asset("share.js", "text/javascript")


# ---------------------------------------------------------------------------
# The share page
# ---------------------------------------------------------------------------
@router.get("/s/{token}")
def share_page(token: str) -> Response:
    _resolve(token)
    index = STATIC_DIR / "index.html"
    html = (
        index.read_text(encoding="utf-8") if index.is_file() else _FALLBACK_INDEX
    )
    response = HTMLResponse(html)
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return admin_module.security_headers(response)


# ---------------------------------------------------------------------------
# The share's data (one view per load)
# ---------------------------------------------------------------------------
@router.get("/s/{token}/data")
def share_data(token: str, request: Request) -> JSONResponse:
    library, showcase, share = _resolve(token)
    sections = []
    for section in showcase.get("sections") or []:
        if not isinstance(section, dict):
            continue
        items = []
        for item_id in section.get("item_ids") or []:
            item = library.item(str(item_id))
            if item is None:
                # Deleted from the library since the showcase was saved:
                # skipped, never an error page for the whole share.
                continue
            items.append(_public_item(library, item))
        sections.append({
            "heading": str(section.get("heading") or ""),
            "note": str(section.get("note") or ""),
            "items": items,
        })
    payload = {
        "title": str(showcase.get("title") or ""),
        "subtitle": str(showcase.get("subtitle") or ""),
        "expires_at": str(share.get("expires_at") or ""),
        "allow_download": bool(share.get("allow_download")),
        "sections": sections,
    }
    try:
        library.touch_share(str(showcase["id"]), str(share["id"]))
    except Exception:  # noqa: BLE001 - a view counter must never break the page
        log.warning("could not record a share view", exc_info=True)
    return admin_module.json_response(payload, request=request)


# ---------------------------------------------------------------------------
# The share's files
# ---------------------------------------------------------------------------
@router.get("/s/{token}/items/{item_id}")
def share_item(
    token: str,
    item_id: str,
    request: Request,
    inline: int = 0,
) -> Response:
    library, showcase, _share = _resolve(token)
    if item_id not in _shared_item_ids(showcase):
        raise _not_found()
    item = library.item(item_id)
    if item is None:
        raise _not_found()
    # The download gate (spec §9): inline viewing of PDFs and images is always
    # allowed, and a non-inline request always leaves as an attachment - the
    # flag can never turn one request into the other.
    return stream_item(
        library.storage,
        item,
        inline=bool(inline),
        range_header=request.headers.get("range"),
    )
