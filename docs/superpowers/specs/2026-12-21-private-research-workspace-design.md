# Private research workspace (`/admin`) — design

- **Date:** 2026-12-21
- **Status:** approved in chat, awaiting spec review
- **Author:** Rajay Bajracharya (with the agent)
- **Supersedes:** the folder-manager interpretation of `/admin` shipped in `15105ea`

## 1. Goal

Turn the login-only `/admin` into a private research workspace that works from
any device:

1. **Library** — the reference papers, study papers, figures, reports and data
   that currently sit in local folders, plus anything uploaded later.
2. **Visualization** — a figure gallery plus three live charts drawn from the
   real analysis CSVs.
3. **Thesis information** — a curated, editable thesis overview (chapters,
   status, pinned documents) above the auto-indexed notes and docs.
4. **Showcase** — curated collections that can be presented full-screen or
   shared with supervisors through an expiring, revocable read-only link.

Everything stays behind the existing hardened single-user login. Share links
are the only surface that works without a session, and they are scoped to one
curated showcase.

### Success criteria

- After login, the Overview shows real counts and recent items; the library is
  searchable and previews PDFs/images in place.
- The figures gallery shows every imported figure; the three live charts render
  from actual CSV data, with honest empty states when a file is missing.
- The Thesis page can be edited (overview, chapters, pinned docs) and survives a
  restart.
- A showcase can be built, presented with the keyboard, shared as a link that
  expires and can be revoked, and that link exposes only the showcase's items.
- The dashboard works on desktop (≥1440 px) and phone (~390 px) with no console
  errors and no horizontal overflow.
- The full test suite is green, including every existing auth/lockout/CSRF test.

## 2. Non-goals

- Multi-user accounts, roles or per-user libraries. One user.
- Editing binary documents or annotating PDFs inside the browser.
- Full-text search inside PDFs (v1 searches titles, tags and descriptions).
- Replacing the R analysis pipeline; the dashboard displays its outputs and
  draws a few headline charts from its CSVs.
- Public hosting of the library. Only curated showcases can be shared.

## 3. Decisions already made

| Decision | Choice |
|---|---|
| Hosting model | Cloud object storage — Cloudflare R2; Render stays stateless |
| Content model | Managed archive in R2, filled by an import script and uploads |
| Showcase | Both: presentation mode and expiring read-only share links |
| Visualization | Figure gallery + three live headline charts |
| Thesis info | Auto-indexed docs/notes/data + one editable curated overview |
| Application shape | Extend the existing FastAPI app and admin surface |

## 4. Architecture

```
browser ── HTTPS ──► Render (FastAPI)
                      ├─ /admin        SPA shell (login + workspace)
                      ├─ /admin/api/*  authenticated JSON + file streaming
                      ├─ /s/<token>    public read-only showcase
                      └─ website/library/
                           ├─ storage.py    R2Storage | LocalStorage
                           ├─ manifest.py   library.json (cached, write-through)
                           ├─ charts.py     CSV → chart payloads
                           └─ render.py     safe markdown rendering
```

- **One process, one auth.** The library routes mount on the existing
  `thesis_admin` router; the share route is a sibling router with its own guard.
- **The browser never talks to R2.** Every byte is proxied by the server; no
  presigned URLs, no bucket host, no keys in the page.
- **Local mode.** When R2 is not configured but `THESIS_ARCHIVE_DIR` is set,
  `LocalStorage` backs the same interface, so tests and local runs work offline.
- **Fail closed.** `/admin` and `/s/*` answer 404 unless the password hash and
  one storage backend are configured.

## 5. Storage layer

```python
class Storage(Protocol):
    kind: str                       # "r2" | "local"
    def put(self, key: str, fileobj: BinaryIO, size: int, content_type: str) -> None
    def get(self, key: str, start: int | None = None, end: int | None = None
            ) -> tuple[Iterator[bytes], ObjectInfo]     # supports Range
    def head(self, key: str) -> ObjectInfo | None
    def delete(self, key: str) -> None
```

`ObjectInfo` is a small dataclass: `key`, `size`, `content_type`,
`last_modified`.

- `R2Storage`: boto3 S3 client against
  `https://<account>.r2.cloudflarestorage.com`, region `auto`, signature v4.
  Bodies stream in 64 KB chunks; Range maps to `get_object(Range=...)`.
- `LocalStorage`: files under `THESIS_ARCHIVE_DIR`, atomic writes via temp file
  + `os.replace`, Range via seek.
- Keys are server-generated only:
  - files: `thesis/files/<sha256>/<safe-name>`
  - manifest: `thesis/meta/library.json`
- The client never supplies a key, so path traversal is impossible by
  construction. `safe_filename()` still sanitises upload names for display.

### Upload flow

1. Session + CSRF checks.
2. Stream the raw body into `SpooledTemporaryFile(max_size=8 MB)`, enforcing
   `THESIS_ADMIN_MAX_UPLOAD_MB` (default 200) and computing SHA-256.
3. If the hash already exists in the manifest → `409` naming the existing item
   (same behaviour as today's duplicate refusal).
4. `storage.put(...)` then add the item to the manifest.
5. Audit line.

Delete order is manifest first, then object; a failed object delete leaves an
orphan in R2 (logged), never a listed item with no bytes.

## 6. Data model — `thesis/meta/library.json`

One JSON document, cached in memory, mutated under an in-process lock and
written through on every change. A few hundred items ≈ 200 KB.

```jsonc
{
  "v": 1,
  "updated_at": "2026-12-21T10:00:00Z",
  "items": {
    "itm_9f2c1a4b7e10": {
      "id": "itm_9f2c1a4b7e10",
      "title": "Mesa Paper",
      "type": "paper",              // paper|figure|report|note|doc|data|image|other
      "collection": "col_refs",
      "tags": ["abm", "mesa"],
      "description": "",
      "mime": "application/pdf",
      "size": 1234567,
      "sha256": "…",
      "key": "thesis/files/…/mesa-paper.pdf",
      "filename": "Mesa Paper.pdf",
      "source": "Study Papers/Mesa Paper.pdf",   // provenance, display only
      "added_at": "…",
      "updated_at": "…"
    }
  },
  "collections": {
    "col_refs": {"id": "col_refs", "name": "References", "order": 10, "description": ""}
  },
  "showcases": {
    "shw_1a2b3c4d5e6f": {
      "id": "shw_1a2b3c4d5e6f",
      "title": "Thesis review — movement model",
      "subtitle": "What the model does and what it cannot claim",
      "sections": [
        {"heading": "The study area", "note": "", "item_ids": ["itm_…"]}
      ],
      "created_at": "…",
      "updated_at": "…",
      "shares": [
        {"id": "shr_…", "token_sha256": "…", "created_at": "…",
         "expires_at": "…", "revoked_at": null, "allow_download": false,
         "views": 0, "last_viewed_at": null}
      ]
    }
  },
  "thesis": {
    "title": "Kapan Agents Based Modelling",
    "subtitle": "",
    "overview_md": "",
    "chapters": [
      {"id": "ch_…", "title": "Introduction", "status": "drafting",
       "notes": "", "item_ids": []}
    ],
    "pinned": ["itm_…"]
  },
  "audit": [{"ts": "…", "action": "upload", "ok": true, "detail": "…"}]
}
```

- IDs: `itm_` / `col_` / `shw_` / `shr_` + 12 hex chars (`secrets.token_hex(6)`).
- The client payload strips `token_sha256`; share metadata (expiry, views,
  revoked) is shown.
- Manifest writes: apply the mutation to a copy, write, then swap the cache. One
  retry; on failure the request fails and the cache keeps the old state.
- Last-write-wins across two devices editing simultaneously is accepted (single
  user, low write rate); the in-process lock covers concurrent requests.

## 7. API surface

All authenticated routes require the session cookie; mutations also require
`X-Thesis-Admin: 1` and pass the Origin check.

| Method | Path | Purpose |
|---|---|---|
| GET | `/admin` | SPA shell |
| GET | `/admin/app.js`, `/admin/app.css`, `/admin/views/*.js` | static assets |
| POST | `/admin/api/login`, `/logout` | unchanged |
| GET | `/admin/api/session` | unchanged |
| GET | `/admin/api/library` | items + collections + thesis + showcases (token hashes stripped) + last 50 audit lines |
| POST | `/admin/api/upload?collection=&name=` | raw body upload → item |
| POST | `/admin/api/items/{id}` | edit title/type/collection/tags/description |
| POST | `/admin/api/items/{id}/delete` | delete item + object |
| GET | `/admin/api/items/{id}/file?inline=1` | stream file, Range supported |
| GET | `/admin/api/items/{id}/csv?rows=20` | CSV preview `{columns, rows, total_rows}` |
| GET | `/admin/api/items/{id}/render` | markdown → safe HTML |
| GET | `/admin/api/charts` | three chart payloads |
| POST | `/admin/api/collections` | create |
| POST | `/admin/api/collections/{id}` | rename/describe |
| POST | `/admin/api/collections/{id}/delete` | delete; its items move to the default `Unfiled` collection |
| GET/POST | `/admin/api/thesis` | read/save overview, chapters, pinned |
| POST | `/admin/api/showcases` | create/update whole showcase |
| POST | `/admin/api/showcases/{id}/delete` | delete showcase |
| POST | `/admin/api/showcases/{id}/share` | create share `{days, allow_download}` → URL + token (returned once) |
| POST | `/admin/api/showcases/{id}/shares/{share_id}/revoke` | revoke |

Public:

| Method | Path | Purpose |
|---|---|---|
| GET | `/s/{token}` | share page (HTML shell) |
| GET | `/s/{token}/data` | showcase metadata for that token only |
| GET | `/s/{token}/items/{item_id}?inline=1` | item bytes, scoped to the showcase |
| GET | `/s/assets/share.css`, `/s/assets/share.js` | share page assets |

Old path-based routes (`/admin/api/files`, `mkdir`, `download`, `view`,
`delete` by path) are removed; the file manager is replaced by the library.

## 8. Frontend

Single-page workspace, vanilla ES modules, no build step, served under
`/admin` with the existing strict CSP (no inline script or style).

- **Overview** — counts by type, total size, recently added, pinned items,
  storage backend indicator, link to the public simulation.
- **Library** — search + filters (collection, type, tag); list/grid; preview
  drawer (PDF iframe via Range, images, markdown, CSV first rows); metadata
  editor; upload with drag-and-drop; delete with confirmation.
- **Figures** — gallery of all `figure`/image items with captions and lightbox;
  three live charts drawn as inline SVG (no chart library):
  - *Scenario comparison* from `scenario_summary.csv`: mean travel time bars per
    scenario, with unlit share and stranded shown as labels.
  - *Unlit exposure by profile* from `final_night/B_unlit_exposure.csv`
    (`profile, n, zero_unlit_share, median, p90, mean`): mean bars with median
    and p90 markers, `n` labelled.
  - *Quake travel time by profile* from `final_quake/quake_by_profile.csv`: mean
    travel bars with p90 markers, plus reroutes and crossed-closed-lane counts
    as labels. In the current export all 1,200 walkers arrive and none is
    stranded, so the card states that instead of drawing empty stacked bars.
  Each chart card names its source item and shows an honest empty state when the
  CSV has not been imported.
- **Thesis** — editable title/subtitle/overview (markdown with preview), chapter
  list (status, notes, pinned items), pinned documents; below it the indexed
  notes/docs with search and rendered pages.
- **Showcase** — list, editor (sections, headings, item picker, ordering),
  presentation mode, share management.
- **Presentation mode** — full-screen overlay: section headings, one item per
  screen (figure large, PDF embed, rendered markdown, data preview), arrow keys
  / space to page, Esc to exit, progress indicator.

Mobile: sidebar becomes a top menu / bottom tab bar; gallery and charts stack;
preview drawer becomes full-screen.

## 9. Share links

- Token: `secrets.token_urlsafe(32)` (256 bits). The URL carries the raw token;
  the manifest stores only `sha256(token)`. Lookup hashes the presented token and
  compares in constant time against active shares.
- Expiry: 1–90 days, default 14. Revoked shares stop resolving immediately.
- Scope: the share page resolves items only through that showcase's sections.
  There is no manifest endpoint, no listing, no access to other items.
- Download: `allow_download` (default off) gates non-inline files and the
  explicit download button. Inline PDF/image viewing works without it.
- Headers: same strict CSP, `X-Robots-Tag: noindex, nofollow`,
  `Referrer-Policy: no-referrer`, `Cache-Control: no-store`.
- The owner sees `views` and `last_viewed_at` per share; `views` increments on
  each `/s/{token}/data` load.
- Honest limits: a viewer can screenshot anything shown, and the browser's PDF
  viewer may offer its own save; the link is a bearer token, so send it only to
  people you trust until it expires.

## 10. Import pipeline

`scripts/library_import.py` — idempotent, hash-skipping, `--dry-run` first.

| Source | Collection | Type |
|---|---|---|
| `Kapan Thesis References/PDFs` | References | paper |
| `Kapan Thesis References/Reference Images` | References | figure |
| `Kapan Thesis References/references.{md,bib}` | References | doc |
| `Study Papers/` | Study papers | paper |
| `figures/` | Figures | figure |
| `outputs/demo/full/figures/` | Demo figures | figure |
| `outputs/demo/full/*.pdf|*.docx` + README | Reports | report |
| `outputs/analysis_extras/*/*.png` | Analysis extras | figure |
| `outputs/analysis_extras/*/*.csv` | Analysis extras | data |
| `outputs/analysis_extras/*/manifest.json` | Analysis extras | doc |
| `notes/*.md` | Notes | note |
| `website/docs-src/*.md` | Docs | doc |
| `data/README.md`, `data/processed/*.csv` | Data | doc/data |

- Titles come from file names (prettified); `description` can be seeded from an
  adjacent `manifest.json` when one exists. `*-export.zip` bundles and other
  archives are skipped; the originals stay local.
- Credentials: `THESIS_R2_*` from the environment or a git-ignored
  `thesis-r2.env` beside the repo.
- The script reads a fresh manifest, applies additions by SHA-256 (skipping
  existing hashes), and writes once; a version change mid-run triggers a re-read
  and re-apply (add-only, safe merge).
- Originals are never moved or modified.

## 11. Security model (delta)

Unchanged: PBKDF2 password hash, server-side sessions, lockout, CSRF header +
Origin check, strict CSP, fail-closed, upload caps, `%PDF` magic verification,
raster-only inline images, audit log.

New:

- Share tokens hashed at rest, expiring, revocable, scoped to one showcase.
- Server-generated storage keys; no client-supplied keys.
- Markdown rendering escapes raw HTML before formatting, so an imported file
  cannot inject markup or script.
- Public share routes never expose the manifest, storage keys or other items.
- R2 credentials stay in server env; the local import reads them from a
  git-ignored file.

## 12. Configuration & deployment

| Variable | Meaning |
|---|---|
| `THESIS_ADMIN_USER` | login name (default `admin`) |
| `THESIS_ADMIN_PASSWORD_HASH` | PBKDF2 hash (required) |
| `THESIS_R2_ACCOUNT_ID` | Cloudflare account id |
| `THESIS_R2_ACCESS_KEY_ID` / `THESIS_R2_SECRET_ACCESS_KEY` | R2 API token |
| `THESIS_R2_BUCKET` | bucket name |
| `THESIS_R2_PREFIX` | key prefix (default `thesis`) |
| `THESIS_ARCHIVE_DIR` | local storage root (dev/tests; ignored when R2 is complete) |
| `THESIS_ADMIN_MAX_UPLOAD_MB` | upload cap (default 200) |

Setup (manual, once):

1. Cloudflare → R2 → create bucket `kapan-thesis`.
2. R2 → Manage API tokens → create a token with Object Read & Write on that
   bucket; note Access Key ID, Secret, Account ID.
3. Render → environment: admin vars + the four R2 vars.
4. Local: write `thesis-r2.env` (git-ignored) with the same keys, then run the
   import script.
5. Redeploy Render. `render.yaml` drops the disk block and declares the R2 env
   slots (`sync: false`).

`requirements.txt` and `pyproject.toml` gain `boto3` (main dependencies).

## 13. Error handling

- R2 unreachable → `502` with a clear message; the SPA shows a retry banner and
  keeps the last loaded manifest in memory.
- Manifest read failure at startup → the first library request retries; until
  then the API answers `503`.
- Upload interrupted → no manifest entry; a spooled temp file is discarded.
- Manifest write failure → request fails, cache unchanged.
- Missing chart CSV → chart card shows "source not imported yet".
- Unsupported preview type → download only (as today).

## 14. Testing

- `tests/test_library.py`: storage round-trip and Range on `LocalStorage`;
  manifest add/edit/delete/persistence across reloads; duplicate upload; item
  key safety; CSV preview; chart payloads from the real CSVs; markdown escaping.
- `tests/test_share.py`: token stored hashed; valid / expired / revoked; scope
  (item outside showcase refused); download gating; headers; view counter.
- `tests/test_private_admin.py`: keep every auth test; replace file-manager
  tests with library endpoints; fail-closed with neither storage configured;
  CSRF on every mutation.
- `tests/test_library_import.py`: dry run, dedup, collection mapping, merge on
  manifest version change (against `LocalStorage` and temp folders).
- Browser: Playwright at 1440×900 and 390×844 across Overview, Library,
  Figures, Thesis, Showcase, presentation mode and a share page; zero console
  errors, no horizontal overflow.
- After credentials exist: one real R2 smoke test (upload → preview → share →
  delete).

## 15. Migration

- The folder-tree file manager is removed; collections replace folders.
- The local `thesis-archive/` folder becomes the `LocalStorage` root (new key
  layout inside it); no user data exists there yet.
- `notes/impl_private_admin.md` is extended with the workspace and R2 sections.
- `scripts/private_admin.py` keeps working for local mode and prints a pointer
  to the R2 setup.

## 16. Honest limits

- Single user, single manifest; two devices writing at the same instant can lose
  one edit (last write wins).
- No full-text search inside PDFs in v1.
- Share links are bearer tokens; screenshots and viewer-level saves cannot be
  prevented.
- R2 free tier (10 GB storage, zero egress) comfortably fits the expected
  ~250 MB; growth beyond that is billed by Cloudflare.
- Deletions in R2 are immediate; the local folders remain your originals.
- No PDF text extraction, OCR, or thumbnail generation in v1; PDF previews use
  the browser viewer.
