"""Gallery thumbnail generation for the private library.

The gallery asks for ``?inline=1&thumb=1`` on every raster tile. Rendering a
preview means holding a decoded original in memory, so an unbounded burst of
cold tiles can exhaust a small worker (Render's free instance has 512 MB).
This module keeps that bounded:

- at most :data:`THUMB_CONCURRENCY` previews are fetched/decoded/encoded at
  once, process-wide, through :data:`LIMITER`. Requests queue instead of
  decoding every original in parallel;
- originals larger than :data:`THUMB_SOURCE_MAX` bytes or
  :data:`THUMB_MAX_PIXELS` pixels are never decoded (the caller falls back to
  the original);
- JPEGs are decoded through ``draft`` at the smallest DCT scale that still
  covers the preview, so a 6-megapixel photo never materialises at full size;
- generated previews are persisted next to the original under a derived key
  (:func:`thumb_key_for`), so a restart, another worker or a repeat visit
  serves the stored WebP without decoding again.

This module imports only the storage layer: ``api.py`` (serving) and
``service.py`` (delete cleanup) both import it.
"""

from __future__ import annotations

import io
import threading

from .storage import _validate_key

#: Longest edge of a preview; tiles are ~205 px wide, so this stays sharp at 3x.
THUMB_MAX = 640
THUMB_QUALITY = 78
#: Bump to invalidate every in-memory and persisted preview after a code change.
THUMB_VERSION = "2"
#: Originals larger than this are served untouched instead of decoded.
THUMB_SOURCE_MAX = 16 * 1024 * 1024
#: Decode-memory cap: 12 MP RGBA is ~48 MB, well above the largest library figure.
THUMB_MAX_PIXELS = 12_000_000
#: admin.css --paper, for transparent figures flattened onto the tile tone.
THUMB_PAPER = (241, 239, 234)
#: A persisted preview larger than this is treated as corrupt and regenerated.
THUMB_FILE_MAX = 2 * 1024 * 1024
#: Process-wide decode slots. Two keeps memory bounded while a burst loads.
THUMB_CONCURRENCY = 2

#: One limiter for every gallery request in this worker.
LIMITER = threading.BoundedSemaphore(THUMB_CONCURRENCY)


def thumb_key_for(key: str) -> str | None:
    """The storage key of *key*'s persisted preview, or ``None`` when *key* is
    not a library file key (``<prefix>/files/<sha256>/<name>``)."""
    parts = str(key or "").split("/")
    if len(parts) < 4 or parts[-3] != "files":
        return None
    sha, name = parts[-2], parts[-1]
    if not sha or not name:
        return None
    derived = "/".join(
        [*parts[:-3], "thumbs", sha, f"{name}.thumb-{THUMB_VERSION}.webp"]
    )
    try:
        _validate_key(derived)
    except ValueError:
        return None
    return derived


def is_webp(data: bytes) -> bool:
    """Cheap magic check for a WebP container (RIFF....WEBP)."""
    return len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP"


def thumbnail_bytes(raw: bytes) -> bytes | None:
    """A small WebP preview of *raw* raster bytes, or ``None`` if refused.

    Refused means: Pillow missing, undecodable bytes, a pixel count above
    :data:`THUMB_MAX_PIXELS`, or any decode/encode failure. The caller then
    serves the original.
    """
    try:
        from PIL import Image, ImageOps
    except Exception:  # noqa: BLE001 - missing or broken Pillow = no preview
        return None
    try:
        with Image.open(io.BytesIO(raw)) as source:
            if getattr(source, "is_animated", False):
                source.seek(0)  # first frame only
            width, height = source.size
            if width <= 0 or height <= 0 or width * height > THUMB_MAX_PIXELS:
                return None
            scale = min(1.0, THUMB_MAX / float(max(width, height)))
            box = (max(1, round(width * scale)), max(1, round(height * scale)))
            # JPEG only in practice: let the decoder skip detail at DCT
            # scale instead of loading the full megapixel original.
            source.draft(None, box)
            # in_place avoids the extra full-size copy exif_transpose() makes.
            ImageOps.exif_transpose(source, in_place=True)
            source.thumbnail((THUMB_MAX, THUMB_MAX), Image.Resampling.LANCZOS)
            img = source
            if img.mode in ("RGBA", "LA") or (
                img.mode == "P" and "transparency" in img.info
            ):
                rgba = img.convert("RGBA")
                try:
                    flat = Image.new("RGB", rgba.size, THUMB_PAPER)
                    flat.paste(rgba, mask=rgba.getchannel("A"))
                finally:
                    rgba.close()
                img = flat
            elif img.mode != "RGB":
                img = img.convert("RGB")
            try:
                out = io.BytesIO()
                img.save(out, format="WEBP", quality=THUMB_QUALITY, method=4)
                return out.getvalue()
            finally:
                if img is not source:
                    img.close()
    except Exception:  # noqa: BLE001 - any decode/encode failure = no preview
        return None
