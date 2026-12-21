"""Import the local thesis folders into the private library (/admin).

One idempotent pass over the sources in the workspace design (§10): every file
is mapped to a collection, uploaded through :class:`library.service.Library`
(which skips bytes already in the library by SHA-256) and summarised per
collection. Originals are never moved or modified.

Usage::

    # see what would be imported (writes nothing)
    python scripts/library_import.py --dry-run --references-dir "..\\Kapan Thesis References" \
        --papers-dir "..\\Study Papers" --figures-dir "..\\figures"

    # import into the local archive, or into R2 (THESIS_R2_* in thesis-r2.env)
    python scripts/library_import.py --archive thesis-archive ...
    python scripts/library_import.py --r2-env thesis-r2.env ...

Skipped everywhere: hidden files and folders, ``*-export.zip`` bundles and
files larger than 200 MB (the upload limit).

Credentials: ``--r2-env`` (default ``thesis-r2.env`` beside the repo,
git-ignored) is loaded into the environment - its contents are never printed.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "website"))

from library.service import DEFAULT_COLLECTIONS, Library, UploadSpec  # noqa: E402
from library.storage import LocalStorage, build_storage  # noqa: E402

MAX_IMPORT_BYTES = 200 * 1024 * 1024
SKIP_SUFFIX = "-export.zip"

COL_REFS = "col_refs"
COL_STUDYPAPERS = "col_studypapers"
COL_FIGURES = "col_figures"
COL_DEMOFIGURES = "col_demofigures"
COL_REPORTS = "col_reports"
COL_EXTRAS = "col_extras"
COL_NOTES = "col_notes"
COL_DOCS = "col_docs"
COL_DATA = "col_data"

_COLLECTION_NAMES = {spec["id"]: spec["name"] for spec in DEFAULT_COLLECTIONS}


# -- titles and descriptions ---------------------------------------------

def prettify_title(stem: str) -> str:
    """A human title from a file stem: separators become spaces."""
    text = str(stem or "")
    for sep in ("_", "-"):
        text = text.replace(sep, " ")
    return " ".join(text.split()) or "Untitled"


def _description_for(path: Path) -> str:
    """Seed a description from an adjacent ``manifest.json``, when one exists."""
    manifest = path.parent / "manifest.json"
    if not manifest.is_file():
        return ""
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    if not isinstance(data, dict):
        return ""
    label = str(data.get("label") or "").strip()
    scenario = str(data.get("scenario") or "").strip()
    bits = [label, f"scenario {scenario}" if scenario else ""]
    return " · ".join(bit for bit in bits if bit)


# -- walking -------------------------------------------------------------

def _iter_files(root: Path | None):
    """Every non-hidden file under *root*, sorted, hidden folders pruned."""
    if root is None or not Path(root).is_dir():
        return
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(name for name in dirnames if not name.startswith("."))
        for name in sorted(filenames):
            if name.startswith("."):
                continue
            yield Path(dirpath) / name


def _skipped(path: Path) -> bool:
    """The skip rules shared by every source: archive, hidden, too large."""
    if path.name.startswith("."):
        return True
    if path.name.casefold().endswith(SKIP_SUFFIX):
        return True
    try:
        return path.stat().st_size > MAX_IMPORT_BYTES
    except OSError:
        return True


def _under(path: Path, root: Path | None) -> bool:
    if root is None:
        return False
    try:
        path.relative_to(root)
    except ValueError:
        return False
    return True


def _classify(
    path: Path,
    repo_root: Path,
    references_dir: Path | None,
    papers_dir: Path | None,
    figures_dir: Path | None,
) -> tuple[str, str] | None:
    """Map one file to ``(collection, type)``, or ``None`` to leave it out."""
    suffix = path.suffix.casefold()

    # The reference folder keeps its own shape: PDFs, images, the bibliography.
    if _under(path, references_dir):
        rel = path.relative_to(references_dir)
        head = rel.parts[0] if len(rel.parts) > 1 else ""
        if head == "PDFs":
            return COL_REFS, "paper"
        if head == "Reference Images":
            return COL_REFS, "figure"
        if len(rel.parts) == 1 and rel.name in ("references.md", "references.bib"):
            return COL_REFS, "doc"
        return None
    if _under(path, papers_dir):
        return COL_STUDYPAPERS, "paper"
    if _under(path, figures_dir):
        return COL_FIGURES, "figure"

    if not _under(path, repo_root):
        return None
    parts = path.relative_to(repo_root).parts

    if parts[:3] == ("outputs", "demo", "full"):
        rest = parts[3:]
        if rest[:1] == ("figures",):
            return COL_DEMOFIGURES, "figure"
        if len(rest) == 1:
            if suffix in (".pdf", ".docx") or rest[0].casefold() == "readme.md":
                return COL_REPORTS, "report"
            if suffix == ".csv":
                # The run's summary tables beside the report are data.
                return COL_DATA, "data"
        return None

    if parts[:2] == ("outputs", "analysis_extras") and len(parts) == 4:
        if path.name == "manifest.json":
            return COL_EXTRAS, "doc"
        if suffix == ".png":
            return COL_EXTRAS, "figure"
        if suffix == ".csv":
            return COL_EXTRAS, "data"
        return None

    if len(parts) == 2 and parts[0] == "notes" and suffix == ".md":
        return COL_NOTES, "note"
    if len(parts) == 3 and parts[:2] == ("website", "docs-src") and suffix == ".md":
        return COL_DOCS, "doc"
    if parts == ("data", "README.md"):
        return COL_DATA, "doc"
    if parts[:2] == ("data", "processed") and suffix == ".csv":
        return COL_DATA, "data"
    return None


def collect_sources(
    repo_root: Path,
    references_dir: Path | None = None,
    papers_dir: Path | None = None,
    figures_dir: Path | None = None,
) -> list[UploadSpec]:
    """Every importable file as an :class:`UploadSpec`, in a stable order.

    Missing source folders are simply empty. Each file is listed once even
    when two source folders overlap.
    """
    repo_root = Path(repo_root)
    sources = [Path(p) if p is not None else None for p in
               (references_dir, papers_dir, figures_dir)]
    specs: list[UploadSpec] = []
    seen: set[Path] = set()
    for root in (*sources, repo_root):
        for path in _iter_files(root):
            resolved = path.resolve()
            if resolved in seen or _skipped(path):
                continue
            mapped = _classify(
                path, repo_root, sources[0], sources[1], sources[2])
            if mapped is None:
                continue
            seen.add(resolved)
            collection, kind = mapped
            specs.append(
                UploadSpec(
                    filename=path.name,
                    source_path=path,
                    collection=collection,
                    type=kind,
                    title=prettify_title(path.stem),
                    description=_description_for(path),
                )
            )
    return specs


# -- importing -----------------------------------------------------------

def _entry_collection(entry: dict, collections_by_filename: dict[str, set[str]]) -> str:
    if entry.get("collection"):
        return entry["collection"]
    found = collections_by_filename.get(entry.get("filename") or "") or set()
    return next(iter(found)) if len(found) == 1 else "unknown"


def _summarise(result: dict, specs: list[UploadSpec]) -> None:
    by_name: dict[str, set[str]] = {}
    for spec in specs:
        by_name.setdefault(spec.filename, set()).add(spec.collection)
    counts: dict[str, dict[str, int]] = {}
    for bucket in ("added", "skipped", "failed"):
        for entry in result.get(bucket) or []:
            collection = _entry_collection(entry, by_name)
            row = counts.setdefault(collection, {"added": 0, "skipped": 0, "failed": 0})
            row[bucket] += 1
    totals = {bucket: len(result.get(bucket) or [])
              for bucket in ("added", "skipped", "failed")}
    if not totals["added"] and not totals["skipped"] and not totals["failed"]:
        print("Nothing to import.")
        return
    print("Import summary")
    for collection in sorted(counts):
        row = counts[collection]
        name = _COLLECTION_NAMES.get(collection, collection)
        print(
            f"  {name}: {row['added']} added, {row['skipped']} skipped, "
            f"{row['failed']} failed"
        )
    print(
        f"Total: {totals['added']} added, {totals['skipped']} skipped, "
        f"{totals['failed']} failed"
    )
    for entry in result.get("failed") or []:
        print(f"  failed: {entry.get('filename')} - {entry.get('error')}")


def run_import(library: Library, specs: list[UploadSpec], dry_run: bool = False) -> dict:
    """Import *specs*; with ``dry_run`` only say what would happen."""
    if dry_run:
        result = {
            "added": [
                {
                    "filename": spec.filename,
                    "collection": spec.collection,
                    "type": spec.type,
                    "title": spec.title or prettify_title(Path(spec.filename).stem),
                }
                for spec in specs
            ],
            "skipped": [],
            "failed": [],
        }
    else:
        result = library.upload_many(specs)
    _summarise(result, specs)
    return result


# -- CLI -----------------------------------------------------------------

def load_env_file(path: Path) -> bool:
    """Load ``KEY=value`` lines into the environment; never prints them.

    Existing environment variables win, so a shell export overrides the file.
    """
    if not path.is_file():
        return False
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        if key:
            os.environ.setdefault(key, value.strip().strip('"').strip("'"))
    return True


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true",
                        help="list what would be imported and write nothing")
    parser.add_argument("--r2-env", default="thesis-r2.env",
                        help="R2 credentials file (default: thesis-r2.env beside the repo)")
    parser.add_argument("--archive", default=None,
                        help="local archive directory instead of R2")
    parser.add_argument("--references-dir", default=None,
                        help="the 'Kapan Thesis References' folder")
    parser.add_argument("--papers-dir", default=None,
                        help="the 'Study Papers' folder")
    parser.add_argument("--figures-dir", default=None,
                        help="the 'figures' folder")
    args = parser.parse_args(argv)

    env_path = Path(args.r2_env).expanduser()
    if not env_path.is_absolute():
        env_path = REPO_ROOT / env_path
    load_env_file(env_path)
    if args.archive:
        # An explicit --archive wins over any R2 credentials in the environment.
        archive = Path(args.archive).expanduser().resolve()
        storage = LocalStorage(archive) if archive.is_dir() else None
    else:
        storage = build_storage()
    if storage is None:
        print(
            "No library storage configured. Set the THESIS_R2_* variables "
            f"(in {env_path.name}) or pass --archive DIR (the directory must exist).",
            file=sys.stderr,
        )
        return 1

    specs = collect_sources(
        REPO_ROOT,
        Path(args.references_dir).expanduser() if args.references_dir else None,
        Path(args.papers_dir).expanduser() if args.papers_dir else None,
        Path(args.figures_dir).expanduser() if args.figures_dir else None,
    )
    if not specs:
        print("No importable files found - check the --references-dir, "
              "--papers-dir and --figures-dir paths.", file=sys.stderr)
        return 1

    result = run_import(Library(storage), specs, dry_run=args.dry_run)
    if args.dry_run:
        try:
            print("Dry run — nothing written.")
        except UnicodeEncodeError:  # a legacy console code page
            print("Dry run - nothing written.")
    if result.get("failed"):
        # A partial import must not look like success to a shell or automation.
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
