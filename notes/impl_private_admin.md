# Private research workspace (`/admin`) - security and operations register

A single-user, login-protected research workspace for thesis documents, raw
data and outputs that must never be public. It is the one private surface of
the site; the public simulation never links to it.

The workspace has four faces behind the same login:

- **Library** - every reference paper, study paper, figure, report, note, doc
  and data file, in collections, searchable, previewed in place.
- **Figures** - a gallery of imported figures plus three live charts drawn
  from the real analysis CSVs (with honest empty states when a CSV has not
  been imported).
- **Thesis** - an editable overview, chapter list and pinned documents above
  the auto-indexed notes and docs.
- **Showcase** - curated collections that can be presented full-screen or
  shared through an expiring, revocable read-only link.

Share links are the only surface that works without a session, and each is
scoped to one showcase.

## How it is enabled (fail closed)

Nothing exists unless BOTH are set in the environment:

- `THESIS_ADMIN_PASSWORD_HASH` - generate locally with
  `python website/admin.py` (prompts for the password, prints the env lines).
  Never commit the output.
- One storage backend: either all of `THESIS_R2_ACCOUNT_ID`,
  `THESIS_R2_ACCESS_KEY_ID`, `THESIS_R2_SECRET_ACCESS_KEY` and
  `THESIS_R2_BUCKET` (Cloudflare R2), or an existing `THESIS_ARCHIVE_DIR`
  (local fallback for dev and tests).

Optional: `THESIS_ADMIN_USER` (default `admin`), `THESIS_R2_PREFIX` (default
`thesis`), `THESIS_ADMIN_MAX_UPLOAD_MB` (default 200). Without the two required
pieces `/admin` answers 404, and so do share links (`/s/<token>`). On Vercel
they are not set, so the panel does not exist there.

## Architecture

```
browser ── HTTPS ──► Render (FastAPI)
                      ├─ /admin        SPA shell (login + workspace)
                      ├─ /admin/api/*  authenticated JSON + file streaming
                      ├─ /s/<token>    public read-only showcase
                      └─ website/library/
                           ├─ storage.py    R2Storage | LocalStorage
                           ├─ manifest.py   library.json (cached, write-through)
                           ├─ service.py    Library: items, collections, showcases, sharing
                           ├─ charts.py     CSV → chart payloads
                           └─ render.py     safe markdown rendering
```

- **One process, one auth.** The library routes mount on the existing
  `thesis_admin` router; the share routes are a sibling router with their own
  guard.
- **The browser never talks to R2.** Every byte is proxied by the server; no
  presigned URLs, no bucket host, no keys in the page.
- **Local mode.** When R2 is not configured but `THESIS_ARCHIVE_DIR` is set,
  `LocalStorage` backs the same interface, so tests and local runs work
  offline. R2 wins when both are configured.
- **Frontend.** `website/static/admin.html` + `admin.css` + `admin.js`:
  vanilla, no build step, served under the existing strict CSP (no inline
  script or style).

## Storage and object keys

`Storage` is a small protocol (`put`, `get` with Range, `head`, `delete`).

- `R2Storage` - boto3 S3 client against
  `https://<ACCOUNT_ID>.r2.cloudflarestorage.com`, region `auto`, signature
  v4, 64 KB streaming bodies. `boto3` is imported lazily, so local runs do not
  need it.
- `LocalStorage` - files under `THESIS_ARCHIVE_DIR`, atomic temp-file writes
  with `os.replace`; the content type lives in a sidecar under the reserved
  `.meta/` namespace.

Keys are **server-generated only**:

- files: `<prefix>/files/<sha256>/<safe-name>`
- manifest: `<prefix>/meta/library.json`

The client never supplies a key, so traversal is impossible by construction.
The storage layer still validates every key (no absolute keys, no `..`/`.`/empty
segments, no drive letters, NUL, backslash or the `.meta` namespace) and
`LocalStorage` asserts containment after resolution.

Deletes remove the manifest entry first, then the object; a failed object
delete leaves an orphan in R2 (logged as a warning), never a listed item with
no bytes.

## Gallery thumbnails

Image items in a collection render as a gallery grid (`admin.js` `isImage`,
`renderGallery`), and the tiles request
`GET /admin/api/items/<id>/file?inline=1&thumb=1` instead of the full
original. The full original is still what the lightbox, `Open` and `Download`
use.

- The server resizes raster images (PNG/JPEG/WebP/GIF, first frame only,
  EXIF orientation applied in place) to a 640 px longest edge, flattens alpha
  onto the tile's paper tone, and answers a WebP preview (quality 78) via
  Pillow. JPEGs are opened through `draft()` at the smallest DCT scale that
  still covers the preview, so a 6-megapixel photo never decodes at full size.
- Generation is bounded (`library/thumbs.py`): a process-wide
  `THUMB_CONCURRENCY` (2) semaphore wraps fetch + decode + encode, so a burst
  of cold gallery tiles queues instead of decoding every original at once
  (the unbounded v1 pass peaked at ~500 MB RSS on Render's 512 MB free
  instance and crashed the worker). Requests waiting for a slot re-check the
  cache first, so duplicate tiles share one decode.
- Previews are persisted in storage beside the original under a derived key,
  `<prefix>/thumbs/<sha256>/<name>.thumb-<version>.webp` (`thumb_key_for`;
  served after one `head`, before any decode). A restart or second visit
  reuses the stored WebP; a corrupt or oversized (> 2 MB) stored preview is
  ignored and regenerated. Deleting an item removes the original and its
  persisted preview; bumping `THUMB_VERSION` invalidates both.
- The in-process LRU (`_ThumbCache`, 256 entries / 32 MB, keyed by storage key
  + size + version) is the hot path in front of storage. Originals are
  immutable content-addressed objects, so a preview never goes stale.
- A thumbnail response keeps every security header and swaps `Cache-Control`
  to `private, max-age=86400` (the browser may keep a preview for a day; all
  other admin responses stay `no-store`).
- Any decode/encode failure, an undecodable file, a source over 16 MB or
  12 megapixels, a failed preview store, a missing Pillow install or a
  non-raster file falls back to the normal `stream_item` response -
  thumbnails can never turn a good download into an error. Range requests
  never take the thumbnail path.
- `pillow>=10` is a runtime dependency (`requirements.txt` + `pyproject.toml`);
  it is imported lazily inside the thumbnail helper so the rest of the site
  still runs without it.

## Manifest and audit behaviour

`<prefix>/meta/library.json` is one JSON document holding every item,
collection, showcase (with its shares), the thesis outline and the audit tail
(shape in the workspace design, §6). It is small enough to keep in memory but
is the single source of truth, so writes are careful:

- Cached in memory; a mutation is applied to a **copy**, persisted, and only
  then swapped into the cache. One retry on a backend failure; a second
  failure fails the request and the cache keeps the previous version. An item
  can never appear saved while its bytes or its entry are missing.
- The in-process lock serialises concurrent requests. Last-write-wins across
  two devices editing at the same instant is accepted (single user, low write
  rate).
- The payload sent to the browser strips storage keys and share token hashes,
  and carries only the last 50 audit lines.
- Audit lines append in memory and are written through at most once per 15 s;
  any successful mutation persists the whole document, flushing pending lines
  with it. The stored tail is capped at 300 entries. A failed audit write is
  deliberately not raised - it is a log line, never a reason to fail a
  request.
- In local mode the same lines also go to `<archive>_audit.log` beside the
  archive (never inside it). In R2 mode the manifest audit tail is the record.

## Cloudflare R2 setup (once)

1. Cloudflare → R2 → create the bucket `abm-thesis`.
2. R2 → Manage API tokens → create a token with **Object Read & Write** on
   that bucket; note the Account ID, Access Key ID and Secret Access Key.
3. Render → the service's environment: the admin variables plus the five R2
   variables below.
4. Local: write `thesis-r2.env` beside the repo (git-ignored, same keys) so
   the import script can reach the bucket.
5. Redeploy Render. `render.yaml` declares the R2 slots (`sync: false` except
   the prefix) and no longer asks for a persistent disk.

| Variable | Meaning |
|---|---|
| `THESIS_ADMIN_USER` | login name (default `admin`) |
| `THESIS_ADMIN_PASSWORD_HASH` | PBKDF2 hash (required) |
| `THESIS_R2_ACCOUNT_ID` | Cloudflare account id (endpoint host) |
| `THESIS_R2_ACCESS_KEY_ID` / `THESIS_R2_SECRET_ACCESS_KEY` | R2 API token |
| `THESIS_R2_BUCKET` | bucket name (`abm-thesis`) |
| `THESIS_R2_PREFIX` | key prefix (default `thesis`) |
| `THESIS_ARCHIVE_DIR` | local storage root (dev/tests only; ignored when R2 is complete) |
| `THESIS_ADMIN_MAX_UPLOAD_MB` | upload cap (default 200) |

## Importing the local folders

`scripts/library_import.py` is the managed-archive filler: one idempotent,
hash-skipping pass over the local thesis folders (§10 of the design).

```
python scripts/library_import.py --dry-run     # list, write nothing
python scripts/library_import.py               # import into R2
```

- Credentials come from `--r2-env` (default `thesis-r2.env`, git-ignored) or
  the environment; `--archive DIR` imports into a local archive instead.
- `--references-dir`, `--papers-dir`, `--figures-dir` override where the
  source folders live.
- Existing SHA-256 hashes are skipped, so a second run adds nothing; a
  version change mid-run re-reads and re-applies (add-only merge).
- `*-export.zip` bundles, hidden files and files over 200 MB are skipped.
  Originals are never moved or modified.

## Share links

A share is a 256-bit random token in the URL; the manifest stores only its
sha256 and lookup compares in constant time. Expiry 1-90 days (default 14),
revocable immediately. The share page resolves items only through that
showcase's sections - no manifest endpoint, no listing, no other items.
Download is gated by `allow_download` (default off) while inline PDF/image
viewing works without it. Headers: same strict CSP, `X-Robots-Tag: noindex,
nofollow`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`. The owner
sees views and last-viewed per share.

## Security decisions (each line is a test in tests/)

| Decision | Why |
|---|---|
| PBKDF2-HMAC-SHA256, 600k iterations, per-hash salt, constant-time compare | Password is never stored anywhere; a wrong username still pays one hash so timing reveals nothing |
| Server-side sessions (random id in an HttpOnly, SameSite=Strict cookie; Secure behind HTTPS; 30 min idle / 8 h absolute) | Logout and expiry are real revocations, not cookie deletion |
| Lockout after 5 failures, 60 s doubling to 15 min, applies even to the correct password | Slows guessing; state is in memory and documented |
| `X-Thesis-Admin: 1` header required on every mutation + Origin check | CSRF defence beyond SameSite |
| Server-generated storage keys; the storage layer rejects traversal, absolute keys, drive letters and the `.meta` namespace | No traversal, no hidden-file leak; the browser never receives a key |
| Uploads streamed to a temp file with a hard cap, stored before the manifest entry | No partial files, bounded disk use, no entry without bytes |
| Inline view only for `%PDF`-verified PDFs and raster images; everything else downloads as `application/octet-stream` | An uploaded HTML/SVG can never run as a page |
| Markdown re-emitted through a tag whitelist, escaped text, http/https/mailto links only | An imported file cannot inject markup or script |
| Share tokens stored as sha256 only; expiring, revocable, scoped to one showcase | A leaked manifest cannot replay a link; a link cannot reach other items |
| Strict CSP (no inline), `frame-ancestors 'none'`, nosniff, no-store, no-referrer | Limits what a mistake in the page could do |
| Audit log beside the local archive and in the manifest tail | Traceability without exposing it through the browser |

## Limits, stated honestly

- Single user, single manifest; two devices writing at the same instant can
  lose one edit (last write wins).
- No full-text search inside PDFs in v1 (titles, tags and descriptions only).
- Share links are bearer tokens; screenshots and the viewer's own save cannot
  be prevented - send them only to people you trust until they expire.
- R2's free tier (10 GB storage, zero egress) comfortably fits the expected
  ~250 MB; growth beyond that is billed by Cloudflare.
- Deletions in R2 are immediate; the local folders remain the originals.
- No PDF text extraction, OCR or PDF thumbnails; PDF previews use the browser
  viewer. Gallery thumbnails are raster-only WebP previews, generated lazily
  on first request and persisted in storage (see Gallery thumbnails above).
- Sessions and lockouts live in memory: a restart signs everyone out (fine
  for one user).
- No password-change UI and no two-factor auth: rotate by regenerating the
  hash and updating the env var.

## Tests

`tests/test_private_admin.py` (auth, fail-closed, lockout, cookie flags, CSRF,
upload caps, headers, the library endpoints), `tests/test_library_*.py`
(storage and Range, manifest persistence, service behaviour, charts, render,
API, showcases), `tests/test_share.py` (token hashing, expiry, revocation,
scope, download gating, headers, view counter) and `tests/test_library_import.py`
(the import script).
