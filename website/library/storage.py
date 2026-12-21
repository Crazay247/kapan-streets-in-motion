"""Storage backends for the private thesis library.

Two backends share one small interface:

- ``LocalStorage`` maps a key to ``root / key`` on disk (dev/tests).
- ``R2Storage`` maps a key verbatim to an S3 object in a Cloudflare R2
  bucket (production). Keys already include the configured prefix
  (e.g. ``thesis/files/<sha256>/<name>``), so neither backend adds or
  strips a prefix.

``boto3`` is imported lazily inside ``R2Storage.__init__`` only, so
local development and tests run without it installed.
"""

from __future__ import annotations

import json
import os
import secrets
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import BinaryIO, Iterator

_CHUNK = 65536
_R2_ENV_VARS = (
    "THESIS_R2_ACCOUNT_ID",
    "THESIS_R2_ACCESS_KEY_ID",
    "THESIS_R2_SECRET_ACCESS_KEY",
    "THESIS_R2_BUCKET",
)
_DEFAULT_CONTENT_TYPE = "application/octet-stream"


@dataclass(frozen=True)
class ObjectInfo:
    key: str
    size: int
    content_type: str
    last_modified: str


def _validate_key(key: str) -> list[str]:
    """Return the path segments of *key*, rejecting anything that could
    escape its storage root (or is not a well-formed object key)."""
    if not isinstance(key, str) or not key:
        raise ValueError(f"empty storage key: {key!r}")
    if "\x00" in key or "\\" in key:
        raise ValueError(f"invalid storage key: {key!r}")
    if key.startswith("/"):
        raise ValueError(f"absolute storage key: {key!r}")
    parts = key.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError(f"invalid storage key: {key!r}")
    if any(":" in part for part in parts):
        # A segment like "C:x.txt" or "C:" is a Windows drive-relative
        # reference: Path.joinpath would re-anchor at that drive and
        # escape the storage root. Object keys never contain ":".
        raise ValueError(f"invalid storage key: {key!r}")
    if parts[0] == ".meta":
        # Reserved namespace for LocalStorage sidecars (see LocalStorage).
        raise ValueError(f"invalid storage key: {key!r}")
    return parts


def _validate_range(start: int | None, end: int | None) -> None:
    if start is not None and start < 0:
        raise ValueError("range start must be >= 0")
    if end is not None and end < 0:
        raise ValueError("range end must be >= 0")


def _iso_from_timestamp(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat()


class LocalStorage:
    """Filesystem-backed storage: key ``a/b`` lives at ``root/a/b``.

    The content type is kept in a sidecar under the reserved
    ``root/.meta/<key>`` namespace (a sibling ``b.meta.json``
    could collide with a real object of that name), since a plain
    file cannot carry it.
    """

    kind = "local"

    def __init__(self, root: Path):
        self.root = Path(root)

    def _contained(self, *parts: str) -> Path:
        """Join *parts* under the root, asserting containment after
        resolution (defence in depth behind `_validate_key`, e.g.
        against symlinked prefixes inside the root)."""
        path = self.root.joinpath(*parts)
        if not path.resolve().is_relative_to(self.root.resolve()):
            raise ValueError(f"storage key escapes its root: {parts!r}")
        return path

    def _path(self, key: str) -> Path:
        return self._contained(*_validate_key(key))

    def _sidecar(self, key: str) -> Path:
        return self._contained(".meta", *_validate_key(key))

    def _content_type(self, key: str) -> str:
        try:
            data = json.loads(self._sidecar(key).read_text(encoding="utf-8"))
            content_type = data.get("content_type")
            if isinstance(content_type, str) and content_type:
                return content_type
        except (OSError, ValueError, AttributeError):
            pass
        return _DEFAULT_CONTENT_TYPE

    def _info(self, key: str, path: Path) -> ObjectInfo:
        stat = path.stat()
        return ObjectInfo(
            key=key,
            size=stat.st_size,
            content_type=self._content_type(key),
            last_modified=_iso_from_timestamp(stat.st_mtime),
        )

    def put(self, key: str, fileobj: BinaryIO, size: int, content_type: str) -> None:
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        suffix = secrets.token_hex(8)
        tmp = path.with_name(f"{path.name}.tmp-{suffix}")
        sidecar = self._sidecar(key)
        sidecar.parent.mkdir(parents=True, exist_ok=True)
        meta_tmp = sidecar.with_name(f"{sidecar.name}.tmp-{suffix}")
        try:
            with open(tmp, "wb") as out:
                while True:
                    chunk = fileobj.read(_CHUNK)
                    if not chunk:
                        break
                    out.write(chunk)
            meta_tmp.write_text(
                json.dumps({"content_type": content_type}), encoding="utf-8"
            )
            os.replace(tmp, path)
            os.replace(meta_tmp, sidecar)
        finally:
            for leftover in (tmp, meta_tmp):
                try:
                    leftover.unlink()
                except OSError:
                    pass

    def get(
        self, key: str, start: int | None = None, end: int | None = None
    ) -> tuple[Iterator[bytes], ObjectInfo]:
        _validate_range(start, end)
        path = self._path(key)
        if not path.is_file():
            raise KeyError(key)
        info = self._info(key, path)
        first = start or 0
        last = info.size - 1 if end is None else min(end, info.size - 1)

        def chunks() -> Iterator[bytes]:
            with open(path, "rb") as handle:
                if first > last:
                    return
                handle.seek(first)
                remaining = last - first + 1
                while remaining > 0:
                    data = handle.read(min(_CHUNK, remaining))
                    if not data:
                        break
                    remaining -= len(data)
                    yield data

        return chunks(), info

    def head(self, key: str) -> ObjectInfo | None:
        path = self._path(key)
        if not path.is_file():
            return None
        return self._info(key, path)

    def delete(self, key: str) -> None:
        path = self._path(key)
        path.unlink(missing_ok=True)
        self._sidecar(key).unlink(missing_ok=True)


class R2Storage:
    """Cloudflare R2 (S3-compatible) storage.

    The object key is used verbatim; *prefix* is configuration recorded
    for signatures/diagnostics, not prepended again here.
    """

    kind = "r2"

    def __init__(
        self,
        *,
        account_id: str,
        access_key_id: str,
        secret_access_key: str,
        bucket: str,
        prefix: str,
    ):
        try:
            import boto3
            from botocore.config import Config
        except ImportError:
            raise RuntimeError("boto3 is required for R2 storage") from None
        self.bucket = bucket
        self.prefix = prefix.strip("/")
        self._client = boto3.client(
            "s3",
            endpoint_url=f"https://{account_id}.r2.cloudflarestorage.com",
            aws_access_key_id=access_key_id,
            aws_secret_access_key=secret_access_key,
            region_name="auto",
            config=Config(signature_version="s3v4"),
        )

    @staticmethod
    def _is_missing(exc: Exception) -> bool:
        response = getattr(exc, "response", None) or {}
        code = str((response.get("Error") or {}).get("Code", ""))
        status = (response.get("ResponseMetadata") or {}).get("HTTPStatusCode")
        return code in ("404", "NoSuchKey", "NotFound") or status == 404

    def _info_from_head(self, key: str, head: dict) -> ObjectInfo:
        last_modified = head.get("LastModified")
        if hasattr(last_modified, "isoformat"):
            modified = last_modified.isoformat()
        else:
            modified = str(last_modified or "")
        return ObjectInfo(
            key=key,
            size=int(head.get("ContentLength", 0)),
            content_type=head.get("ContentType") or _DEFAULT_CONTENT_TYPE,
            last_modified=modified,
        )

    def head(self, key: str) -> ObjectInfo | None:
        _validate_key(key)
        try:
            head = self._client.head_object(Bucket=self.bucket, Key=key)
        except Exception as exc:  # botocore ClientError, imported lazily above
            if self._is_missing(exc):
                return None
            raise
        return self._info_from_head(key, head)

    def put(self, key: str, fileobj: BinaryIO, size: int, content_type: str) -> None:
        _validate_key(key)
        self._client.put_object(
            Bucket=self.bucket,
            Key=key,
            Body=fileobj,
            ContentLength=size,
            ContentType=content_type,
        )

    def get(
        self, key: str, start: int | None = None, end: int | None = None
    ) -> tuple[Iterator[bytes], ObjectInfo]:
        _validate_range(start, end)
        info = self.head(key)
        if info is None:
            raise KeyError(key)
        # Clamp to the object size — the same contract as LocalStorage.
        # Forwarding an out-of-bounds start would make R2 answer
        # 416 InvalidRange instead of yielding an empty body.
        first = start or 0
        last = info.size - 1 if end is None else min(end, info.size - 1)
        if start is not None or end is not None:
            if first > last:
                return iter(()), info
            range_header = f"bytes={first}-{last}"
        else:
            range_header = None
        kwargs: dict = {"Bucket": self.bucket, "Key": key}
        if range_header is not None:
            kwargs["Range"] = range_header
        try:
            response = self._client.get_object(**kwargs)
        except Exception as exc:
            if self._is_missing(exc):
                raise KeyError(key) from None
            raise
        body = response["Body"]

        def chunks() -> Iterator[bytes]:
            try:
                yield from body.iter_chunks(_CHUNK)
            finally:
                close = getattr(body, "close", None)
                if callable(close):
                    close()

        return chunks(), info

    def delete(self, key: str) -> None:
        _validate_key(key)
        self._client.delete_object(Bucket=self.bucket, Key=key)


Storage = LocalStorage | R2Storage


def r2_configured() -> bool:
    return all(bool(os.environ.get(name)) for name in _R2_ENV_VARS)


def local_root() -> Path | None:
    raw = os.environ.get("THESIS_ARCHIVE_DIR")
    if not raw:
        return None
    root = Path(raw)
    return root if root.is_dir() else None


def storage_configured() -> bool:
    return r2_configured() or local_root() is not None


def storage_prefix() -> str:
    prefix = (os.environ.get("THESIS_R2_PREFIX") or "thesis").strip("/")
    return prefix or "thesis"


def storage_signature() -> tuple:
    if r2_configured():
        return (
            "r2",
            os.environ.get("THESIS_R2_ACCOUNT_ID"),
            os.environ.get("THESIS_R2_BUCKET"),
            storage_prefix(),
        )
    root = local_root()
    if root is not None:
        return ("local", str(root))
    return ("none",)


def build_storage() -> Storage | None:
    if r2_configured():
        return R2Storage(
            account_id=os.environ["THESIS_R2_ACCOUNT_ID"],
            access_key_id=os.environ["THESIS_R2_ACCESS_KEY_ID"],
            secret_access_key=os.environ["THESIS_R2_SECRET_ACCESS_KEY"],
            bucket=os.environ["THESIS_R2_BUCKET"],
            prefix=storage_prefix(),
        )
    root = local_root()
    if root is not None:
        return LocalStorage(root)
    return None
