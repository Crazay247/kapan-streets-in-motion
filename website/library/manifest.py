"""The thesis library manifest: one cached, write-through JSON document.

``thesis/meta/library.json`` holds every item, collection, showcase, thesis
outline and the audit tail (spec §6). It is small enough to keep in memory
but is the single source of truth for the workspace, so writes are careful:
a mutation is applied to a *copy*, persisted, and only then swapped into the
cache. If the storage write fails the request fails and the cache keeps the
previous version - an item can never appear saved while its bytes or its
entry are missing.

Audit lines are different: they are a log, so they append in memory and are
written through at most once per :data:`AUDIT_WRITE_INTERVAL` seconds. Any
successful mutation persists the whole document, which flushes the pending
audit lines with it.
"""

from __future__ import annotations

import copy
import io
import json
import threading
import time
from datetime import datetime, timezone
from typing import Callable

from .storage import Storage, storage_prefix

MANIFEST_VERSION = 1
MANIFEST_CONTENT_TYPE = "application/json"
AUDIT_LIMIT = 300
AUDIT_WRITE_INTERVAL = 15.0


class ManifestError(Exception):
    """The stored manifest is missing data it needs or cannot be parsed."""


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def manifest_key() -> str:
    """Storage key of the manifest, honouring ``THESIS_R2_PREFIX``."""
    return f"{storage_prefix()}/meta/library.json"


def default_manifest() -> dict:
    """A fresh, empty manifest in the shape of spec §6.

    Built on every call so callers can never share mutable state.
    """
    return {
        "v": MANIFEST_VERSION,
        "updated_at": "",
        "items": {},
        "collections": {},
        "showcases": {},
        "thesis": {
            "title": "Kapan Agents Based Modelling",
            "subtitle": "",
            "overview_md": "",
            "chapters": [],
            "pinned": [],
        },
        "audit": [],
    }


def load_manifest(storage: Storage) -> dict:
    """Read and validate the manifest, returning the defaults when absent.

    Raises :class:`ManifestError` for a corrupt or newer document and lets
    storage errors propagate (the API layer turns those into ``503``).
    """
    key = manifest_key()
    try:
        chunks, _info = storage.get(key)
    except KeyError:
        return default_manifest()
    raw = b"".join(chunks)
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ManifestError(f"manifest {key!r} is not valid UTF-8 JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise ManifestError(f"manifest {key!r} is not a JSON object")
    version = data.get("v")
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        raise ManifestError(f"manifest {key!r} has no usable version: {version!r}")
    if version > MANIFEST_VERSION:
        raise ManifestError(
            f"manifest {key!r} was written by a newer version "
            f"({version} > {MANIFEST_VERSION})"
        )
    merged = default_manifest()
    merged.update(data)
    for field in ("items", "collections", "showcases", "thesis"):
        if not isinstance(merged.get(field), dict):
            raise ManifestError(f"manifest {key!r} field {field!r} is not an object")
    if not isinstance(merged.get("audit"), list):
        raise ManifestError(f"manifest {key!r} field 'audit' is not a list")
    return merged


def save_manifest(storage: Storage, data: dict) -> None:
    """Persist the manifest as UTF-8 JSON, retrying once on failure."""
    payload = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    key = manifest_key()
    try:
        storage.put(key, io.BytesIO(payload), len(payload), MANIFEST_CONTENT_TYPE)
    except Exception:  # noqa: BLE001 - retry any backend failure once
        # One retry: a transient backend error must not lose the mutation.
        # A second failure propagates and the caller keeps the old state.
        storage.put(key, io.BytesIO(payload), len(payload), MANIFEST_CONTENT_TYPE)


def strip_for_client(data: dict, audit_limit: int = 50) -> dict:
    """A deep copy safe to send to the browser.

    Drops storage keys from items, share token hashes from every share, and
    keeps only the last *audit_limit* audit lines.
    """
    clean = copy.deepcopy(data)
    items = clean.get("items")
    if isinstance(items, dict):
        for item in items.values():
            if isinstance(item, dict):
                item.pop("key", None)
    showcases = clean.get("showcases")
    if isinstance(showcases, dict):
        for showcase in showcases.values():
            if not isinstance(showcase, dict):
                continue
            for share in showcase.get("shares") or []:
                if isinstance(share, dict):
                    share.pop("token_sha256", None)
    audit = clean.get("audit")
    if isinstance(audit, list):
        clean["audit"] = audit[-audit_limit:] if audit_limit > 0 else []
    return clean


class ManifestStore:
    """Process-wide cached manifest with locked, write-through mutations."""

    def __init__(self, storage: Storage):
        self.storage = storage
        self._lock = threading.RLock()
        self._cache: dict | None = None
        self._audit_written_at: float | None = None

    def _cached(self) -> dict:
        """The cache, loading it on first use. Caller holds the lock."""
        if self._cache is None:
            self._cache = load_manifest(self.storage)
        return self._cache

    def read(self) -> dict:
        """A deep copy of the manifest, so callers cannot mutate the cache."""
        with self._lock:
            return copy.deepcopy(self._cached())

    def mutate(self, fn: Callable[[dict], object]) -> dict:
        """Apply *fn* to a copy, persist it, then swap the cache.

        *fn* may mutate the draft in place or return a replacement dict. On
        any storage failure the exception propagates and both the cache and
        the stored manifest stay at the previous version.
        """
        with self._lock:
            draft = copy.deepcopy(self._cached())
            replacement = fn(draft)
            if isinstance(replacement, dict):
                draft = replacement
            draft["updated_at"] = _now_iso()
            save_manifest(self.storage, draft)  # raises: cache stays untouched
            self._cache = draft
            self._audit_written_at = time.monotonic()
            return copy.deepcopy(draft)

    def audit(
        self, action: str, detail: str = "", ok: bool = True, ip: str = ""
    ) -> None:
        """Append an audit line, writing through at most once per 15 s.

        A failed write-through is deliberately not raised (it is a log line,
        not data): the line stays in memory and the next ``mutate()`` saves
        it with the rest of the document.
        """
        entry = {
            "ts": _now_iso(),
            "action": action,
            "ok": bool(ok),
            "detail": detail,
            "ip": ip,
        }
        with self._lock:
            data = self._cached()
            data["audit"].append(entry)
            if len(data["audit"]) > AUDIT_LIMIT:
                del data["audit"][:-AUDIT_LIMIT]
            now = time.monotonic()
            if (
                self._audit_written_at is not None
                and now - self._audit_written_at < AUDIT_WRITE_INTERVAL
            ):
                return
            self._audit_written_at = now
            try:
                save_manifest(self.storage, data)
            except Exception:  # noqa: BLE001 - best effort; flushed by mutate()
                return
