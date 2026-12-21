"""Set up and run the private thesis archive (/admin) locally.

The password never leaves this machine and is never written in plain text:
``init`` asks for it (hidden input), stores only its PBKDF2 hash in
``thesis-admin.env`` beside the repo (git-ignored), and ``serve`` loads that
file and starts the site with the archive enabled.

Usage::

    python scripts/private_admin.py init     # once: choose the password
    python scripts/private_admin.py serve    # start at http://127.0.0.1:8032/admin

For the deployed copy, paste the hash ``init`` prints into the Render
dashboard (THESIS_ADMIN_PASSWORD_HASH) - see notes/impl_private_admin.md.
"""

from __future__ import annotations

import argparse
import getpass
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
ENV_FILE = REPO_ROOT / "thesis-admin.env"
R2_ENV_VARS = (
    "THESIS_R2_ACCOUNT_ID",
    "THESIS_R2_ACCESS_KEY_ID",
    "THESIS_R2_SECRET_ACCESS_KEY",
    "THESIS_R2_BUCKET",
    "THESIS_R2_PREFIX",
)
sys.path.insert(0, str(REPO_ROOT / "website"))

from admin import hash_password  # noqa: E402


def read_env(path: Path) -> dict[str, str]:
    data: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, _, value = line.partition("=")
        data[key.strip()] = value.strip()
    return data


def init(args: argparse.Namespace) -> int:
    password = getpass.getpass("New admin password: ")
    again = getpass.getpass("Repeat: ")
    if not password or password != again:
        print("Passwords empty or different - nothing written.")
        return 1
    if len(password) < 12:
        print("Use at least 12 characters - this protects your thesis documents.")
        return 1
    archive = (Path(args.archive).expanduser() if args.archive
               else REPO_ROOT / "thesis-archive").resolve()
    archive.mkdir(parents=True, exist_ok=True)
    hashed = hash_password(password)
    ENV_FILE.write_text(
        "# Private thesis archive - LOCAL ONLY, git-ignored, never commit.\n"
        f"THESIS_ADMIN_USER={args.user}\n"
        f"THESIS_ADMIN_PASSWORD_HASH={hashed}\n"
        f"THESIS_ARCHIVE_DIR={archive}\n"
        "THESIS_ADMIN_MAX_UPLOAD_MB=200\n",
        encoding="utf-8",
    )
    print(f"Wrote {ENV_FILE} (git-ignored); archive: {archive}")
    print("\nFor the deployed copy, set this in the Render dashboard:\n")
    print(f"THESIS_ADMIN_USER={args.user}")
    print(f"THESIS_ADMIN_PASSWORD_HASH={hashed}")
    print("\nLibrary storage (Cloudflare R2) - set the same values in the Render")
    print("dashboard (see render.yaml) and in a git-ignored thesis-r2.env here:\n")
    for name in R2_ENV_VARS:
        print(name)
    print("\nThen fill the library from the local thesis folders (200 MB cap;")
    print("--dry-run writes nothing):\n")
    print("  python scripts/library_import.py --dry-run")
    print("  python scripts/library_import.py")
    print("\nSee notes/impl_private_admin.md for the R2 setup steps.")
    return 0


def serve(args: argparse.Namespace) -> int:
    if not ENV_FILE.is_file():
        print("No thesis-admin.env yet - run `init` first.")
        return 1
    env = dict(os.environ)
    env.update(read_env(ENV_FILE))
    env.setdefault("PORT", "8032")
    print(f"Thesis archive at http://127.0.0.1:{env['PORT']}/admin")
    return subprocess.run(
        [sys.executable, str(REPO_ROOT / "website" / "server.py")],
        env=env, cwd=REPO_ROOT,
    ).returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    p_init = sub.add_parser("init", help="choose the password and write thesis-admin.env")
    p_init.add_argument("--user", default="admin")
    p_init.add_argument("--archive", default=None,
                        help="where the archive lives (default: <repo>/thesis-archive)")
    p_init.set_defaults(func=init)
    p_serve = sub.add_parser("serve", help="start the site with the archive enabled")
    p_serve.set_defaults(func=serve)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
