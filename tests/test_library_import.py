import importlib.util
from pathlib import Path
from library.service import Library
from library.storage import LocalStorage

REPO = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location(
    "kapan_library_import", REPO / "scripts" / "library_import.py")
library_import = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(library_import)
collect_sources = library_import.collect_sources
run_import = library_import.run_import
prettify_title = library_import.prettify_title

def build_tree(root: Path):
    refs = root / "Kapan Thesis References"; (refs / "PDFs").mkdir(parents=True)
    (refs / "PDFs" / "mesa_paper.pdf").write_bytes(b"%PDF-1.7\nmesa")
    (refs / "references.md").write_text("# refs", encoding="utf-8")
    papers = root / "Study Papers"; papers.mkdir()
    (papers / "study.pdf").write_bytes(b"%PDF-1.7\nstudy")
    figs = root / "figures"; figs.mkdir()
    (figs / "fig01_study_area.png").write_bytes(b"\x89PNG\r\n\x1a\nx")
    repo = root / "repo"
    (repo / "outputs" / "demo" / "full").mkdir(parents=True)
    (repo / "outputs" / "demo" / "full" / "scenario_summary.csv").write_text("scenario\nreference\n", encoding="utf-8")
    (repo / "notes").mkdir(); (repo / "notes" / "impl_x.md").write_text("# x", encoding="utf-8")
    (repo / "website" / "docs-src").mkdir(parents=True)
    (repo / "website" / "docs-src" / "index.md").write_text("# docs", encoding="utf-8")
    (repo / "data").mkdir(); (repo / "data" / "README.md").write_text("# data", encoding="utf-8")
    return repo, refs, papers, figs

def test_collect_sources_maps_collections(tmp_path):
    repo, refs, papers, figs = build_tree(tmp_path)
    specs = collect_sources(repo, refs, papers, figs)
    by_name = {s.filename: s for s in specs}
    assert by_name["mesa_paper.pdf"].collection == "col_refs"
    assert by_name["study.pdf"].collection == "col_studypapers"
    assert by_name["fig01_study_area.png"].collection == "col_figures"
    assert by_name["scenario_summary.csv"].collection == "col_data"
    assert by_name["impl_x.md"].collection == "col_notes"
    assert by_name["index.md"].collection == "col_docs"

def test_import_twice_is_idempotent(tmp_path):
    repo, refs, papers, figs = build_tree(tmp_path)
    lib = Library(LocalStorage(tmp_path / "archive"))
    specs = collect_sources(repo, refs, papers, figs)
    first = run_import(lib, specs)
    second = run_import(lib, specs)
    assert len(first["added"]) == len(specs)
    assert second["added"] == [] and len(second["skipped"]) == len(specs)

def test_dry_run_writes_nothing(tmp_path):
    repo, refs, papers, figs = build_tree(tmp_path)
    lib = Library(LocalStorage(tmp_path / "archive"))
    result = run_import(lib, collect_sources(repo, refs, papers, figs), dry_run=True)
    assert result["added"] and lib.snapshot()["items"] == []

def test_prettify_title():
    assert prettify_title("fig01_study_area") == "fig01 study area"


# -- skip rules -----------------------------------------------------------

def test_skips_hidden_export_archives_and_oversized_files(tmp_path):
    repo, refs, papers, figs = build_tree(tmp_path)
    (refs / "PDFs" / ".hidden.pdf").write_bytes(b"%PDF-1.7\nhidden")
    (refs / "PDFs" / "kapan-export.zip").write_bytes(b"PK\x03\x04zip")
    with open(papers / "huge.pdf", "wb") as handle:
        handle.seek(200 * 1024 * 1024)  # one byte past the 200 MB cap
        handle.write(b"\0")
    hidden_dir = papers / ".cache"
    hidden_dir.mkdir()
    (hidden_dir / "inside.pdf").write_bytes(b"%PDF-1.7\ninside")
    names = {s.filename for s in collect_sources(repo, refs, papers, figs)}
    assert ".hidden.pdf" not in names
    assert "kapan-export.zip" not in names
    assert "huge.pdf" not in names
    assert "inside.pdf" not in names
    assert "mesa_paper.pdf" in names


# -- collection mapping edges --------------------------------------------

def test_reference_images_and_bib_map_to_references(tmp_path):
    repo, refs, papers, figs = build_tree(tmp_path)
    (refs / "Reference Images").mkdir()
    (refs / "Reference Images" / "fig x.png").write_bytes(b"\x89PNG\r\n\x1a\nref")
    (refs / "references.bib").write_text("@misc{x}", encoding="utf-8")
    by_name = {s.filename: s for s in collect_sources(repo, refs, papers, figs)}
    assert by_name["fig x.png"].collection == "col_refs"
    assert by_name["fig x.png"].type == "figure"
    assert by_name["references.bib"].collection == "col_refs"
    assert by_name["references.bib"].type == "doc"


def test_demo_outputs_map_to_demo_figures_reports_and_data(tmp_path):
    repo, refs, papers, figs = build_tree(tmp_path)
    demo = repo / "outputs" / "demo" / "full"
    (demo / "figures").mkdir()
    (demo / "figures" / "fig01.png").write_bytes(b"\x89PNG\r\n\x1a\nf")
    (demo / "Kapan Report.pdf").write_bytes(b"%PDF-1.7\nr")
    (demo / "Kapan Report.docx").write_bytes(b"PK\x03\x04r")
    (demo / "README.md").write_text("# demo", encoding="utf-8")
    (demo / "run.json").write_text("{}", encoding="utf-8")
    specs = collect_sources(repo, refs, papers, figs)
    by_name = {s.filename: s for s in specs}
    assert by_name["fig01.png"].collection == "col_demofigures"
    assert by_name["Kapan Report.pdf"].collection == "col_reports"
    assert by_name["Kapan Report.docx"].collection == "col_reports"
    assert "run.json" not in by_name
    demo_readme = next(s for s in specs if s.source_path == demo / "README.md")
    assert demo_readme.collection == "col_reports"
    data_readme = next(s for s in specs if s.source_path == repo / "data" / "README.md")
    assert data_readme.collection == "col_data"


def test_analysis_extras_map_collections_and_seed_description(tmp_path):
    repo, refs, papers, figs = build_tree(tmp_path)
    exp = repo / "outputs" / "analysis_extras" / "final_night"
    exp.mkdir(parents=True)
    (exp / "manifest.json").write_text(
        '{"label": "Night run", "scenario": "night_spine"}', encoding="utf-8")
    (exp / "A_detour.png").write_bytes(b"\x89PNG\r\n\x1a\nx")
    (exp / "A_detour.csv").write_text("a,b\n", encoding="utf-8")
    by_name = {s.filename: s for s in collect_sources(repo, refs, papers, figs)}
    assert by_name["A_detour.png"].collection == "col_extras"
    assert by_name["A_detour.png"].type == "figure"
    assert by_name["A_detour.csv"].collection == "col_extras"
    assert by_name["A_detour.csv"].type == "data"
    assert by_name["manifest.json"].collection == "col_extras"
    assert by_name["manifest.json"].type == "doc"
    assert by_name["A_detour.png"].description == "Night run · scenario night_spine"


def test_data_processed_csvs_map_to_data_and_missing_dirs_are_tolerated(tmp_path):
    repo, refs, papers, figs = build_tree(tmp_path)
    (repo / "data" / "processed").mkdir()
    (repo / "data" / "processed" / "network.csv").write_text("x\n", encoding="utf-8")
    by_name = {s.filename: s for s in collect_sources(repo, refs, papers, figs)}
    assert (by_name["network.csv"].collection, by_name["network.csv"].type) == ("col_data", "data")
    missing = collect_sources(
        repo, tmp_path / "nope1", tmp_path / "nope2", tmp_path / "nope3")
    assert all(s.collection != "col_refs" for s in missing)


# -- import behaviour ------------------------------------------------------

def test_run_import_reports_a_missing_source_without_aborting(tmp_path):
    from library.service import UploadSpec
    lib = Library(LocalStorage(tmp_path / "archive"))
    good = tmp_path / "good.pdf"
    good.write_bytes(b"%PDF-1.7\ngood")
    specs = [
        UploadSpec(filename="missing.pdf", source_path=tmp_path / "missing.pdf",
                   collection="col_refs", type="paper"),
        UploadSpec(filename="good.pdf", source_path=good,
                   collection="col_refs", type="paper"),
    ]
    result = run_import(lib, specs)
    assert [f["filename"] for f in result["failed"]] == ["missing.pdf"]
    assert [item["filename"] for item in result["added"]] == ["good.pdf"]


def test_dry_run_creates_no_archive_directory(tmp_path):
    repo, refs, papers, figs = build_tree(tmp_path)
    lib = Library(LocalStorage(tmp_path / "archive"))
    run_import(lib, collect_sources(repo, refs, papers, figs), dry_run=True)
    assert not (tmp_path / "archive").exists()


def test_cli_archive_wins_over_r2_credentials(tmp_path, monkeypatch):
    archive = tmp_path / "archive"
    archive.mkdir()
    refs = tmp_path / "refs"
    (refs / "PDFs").mkdir(parents=True)
    (refs / "PDFs" / "a.pdf").write_bytes(b"%PDF-1.7\na")
    for name in ("THESIS_R2_ACCOUNT_ID", "THESIS_R2_ACCESS_KEY_ID",
                 "THESIS_R2_SECRET_ACCESS_KEY", "THESIS_R2_BUCKET"):
        monkeypatch.setenv(name, "fake")

    def boom():
        raise AssertionError("build_storage used despite an explicit --archive")

    monkeypatch.setattr(library_import, "build_storage", boom)
    code = library_import.main(
        ["--archive", str(archive), "--references-dir", str(refs),
         "--r2-env", str(tmp_path / "missing.env")])
    assert code == 0
    items = Library(LocalStorage(archive)).snapshot()["items"]
    assert "a.pdf" in [item["filename"] for item in items]


def test_cli_exits_one_when_no_storage_is_configured(tmp_path, monkeypatch, capsys):
    for name in ("THESIS_R2_ACCOUNT_ID", "THESIS_R2_ACCESS_KEY_ID",
                 "THESIS_R2_SECRET_ACCESS_KEY", "THESIS_R2_BUCKET",
                 "THESIS_ARCHIVE_DIR"):
        monkeypatch.delenv(name, raising=False)
    code = library_import.main(
        ["--dry-run", "--r2-env", str(tmp_path / "missing.env")])
    assert code == 1
    assert "No library storage configured" in capsys.readouterr().err


def test_cli_exits_one_when_an_import_fails(tmp_path, monkeypatch):
    archive = tmp_path / "archive"
    archive.mkdir()
    monkeypatch.setattr(
        library_import, "run_import",
        lambda library, specs, dry_run=False: {
            "added": [], "skipped": [],
            "failed": [{"filename": "x.pdf", "error": "boom"}],
        })
    code = library_import.main(
        ["--archive", str(archive), "--r2-env", str(tmp_path / "missing.env")])
    assert code == 1


def test_load_env_file_parses_and_keeps_existing_values(tmp_path, monkeypatch, capsys):
    env = tmp_path / "creds.env"
    env.write_text(
        "# a comment\n\n"
        'THESIS_R2_BUCKET="my bucket"\n'
        "THESIS_R2_ACCOUNT_ID='abc123'\n"
        "EXISTING=from-file\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("EXISTING", "from-env")
    for name in ("THESIS_R2_BUCKET", "THESIS_R2_ACCOUNT_ID"):
        monkeypatch.delenv(name, raising=False)
    assert library_import.load_env_file(env) is True
    assert library_import.os.environ["THESIS_R2_BUCKET"] == "my bucket"
    assert library_import.os.environ["THESIS_R2_ACCOUNT_ID"] == "abc123"
    assert library_import.os.environ["EXISTING"] == "from-env"
    printed = capsys.readouterr()
    assert "my bucket" not in printed.out + printed.err
    assert "abc123" not in printed.out + printed.err
    assert library_import.load_env_file(tmp_path / "nope.env") is False
