# Private thesis archive (`/admin`) - security register

A single-user, login-protected file manager for thesis documents, raw data
and outputs that must never be public. It is the one private surface of the
site; the public simulation never links to it.

## How it is enabled (fail closed)

Nothing exists unless BOTH are set in the environment:

- `THESIS_ADMIN_PASSWORD_HASH` - generate locally with
  `python website/admin.py` (prompts for the password, prints the env lines).
  Never commit the output.
- `THESIS_ARCHIVE_DIR` - an existing directory (Render disk mount in
  production, any folder locally).

Optional: `THESIS_ADMIN_USER` (default `admin`), `THESIS_ADMIN_MAX_UPLOAD_MB`
(default 200). Without the two required variables `/admin` answers 404.
On Vercel they are not set, so the panel does not exist there.

## Security decisions (each line is a test in tests/test_private_admin.py)

| Decision | Why |
|---|---|
| PBKDF2-HMAC-SHA256, 600k iterations, per-hash salt, constant-time compare | Password is never stored anywhere; a wrong username still pays one hash so timing reveals nothing |
| Server-side sessions (random id in an HttpOnly, SameSite=Strict cookie; Secure behind HTTPS; 30 min idle / 8 h absolute) | Logout and expiry are real revocations, not cookie deletion |
| Lockout after 5 failures, 60 s doubling to 15 min, applies even to the correct password | Slows guessing; state is in memory and documented |
| `X-Thesis-Admin: 1` header required on every mutation + Origin check | CSRF defence beyond SameSite |
| Paths resolved against the archive root; `..`, absolute paths, dot-files and symlinks refused | No traversal, no hidden-file leak, no link escape |
| Uploads streamed to a temp file with a hard cap, atomically renamed | No partial files, bounded disk use |
| Inline view only for `%PDF`-verified PDFs and raster images; everything else downloads as `application/octet-stream` | An uploaded HTML/SVG can never run as a page |
| Strict CSP (no inline), `frame-ancestors 'none'`, nosniff, no-store, no-referrer | Limits what a mistake in the page could do |
| Audit log `<archive>_audit.log` beside (never inside) the archive | Traceability without exposing it through the browser |

## Limits, stated honestly

- Single user, no password change UI: rotate by regenerating the hash and
  updating the env var.
- Sessions and lockouts live in memory: a restart signs everyone out (fine
  for one user).
- The deployed archive needs a Render persistent disk (paid add-on). On the
  free plan uploads do not survive redeploys; the panel still works locally.
- Two-factor auth is not implemented.

## Tests

`tests/test_private_admin.py` covers fail-closed, lockout, cookie flags,
CSRF, traversal, symlinks, HTML/fake-PDF serving, size caps, duplicates,
security headers, the audit log and an upload/download/delete round trip.
