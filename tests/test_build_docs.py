"""Tests for scripts/build_docs.py and the /docs routes.

Fixture-based: builds run against a temporary mini vault/workspace layout,
never the author's real thesis vault.
"""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


def _sim_sources() -> str:
    """Sim page markup + extracted CSS/JS (single-file era: just index)."""
    static = REPO_ROOT / "website" / "static"
    parts = [(static / "index.html").read_text(encoding="utf-8")]
    for rel in ("css/sim.css", "js/sim.js"):
        f = static / rel
        if f.is_file():
            parts.append(f.read_text(encoding="utf-8"))
    return "\n".join(parts)

DOCS_SRC_FILES = [
    "overview.md",
    "thesis.md",
    "study-area.md",
    "model.md",
    "data.md",
    "behaviour.md",
    "results.md",
    "implementation.md",
    "simulation-guide.md",
    "survey.md",
    "references.md",
    "roadmap.md",
]

PAGE_SLUGS = [
    "index",
    "thesis",
    "study-area",
    "model",
    "data",
    "behaviour",
    "results",
    "implementation",
    "simulation-guide",
    "survey",
    "references",
    "roadmap",
]

FIGURE_FILES = [
    "fig1_study_area.png",
    "fig1a_valley.png",
    "fig1b_block.png",
    "fig2_study_block.png",
    "fig3_research_design.png",
    "fig4_model_structure.png",
]

SCENARIO_CSV = (
    "scenario,mean_travel_min,share_unlit,arrived,stranded,detour_median\n"
    "night_spine,8.56,0.70,1200.00,0.00,1.63\n"
    "closure,7.81,0.01,964.00,236.00,1.55\n"
)

SWEEP_CSV = (
    "w_unlit,mean_travel_min,share_unlit,spine_share_of_walking,"
    "detour_median,arrived,stranded\n"
    "0.000,8.185,0.738,0.262,1.610,1200.000,0.000\n"
)

FIXTURE_BIB = """@article{fixture2020,
  author = {Fixture Author},
  title = {Fixture Title Here},
  year = {2020}
}
"""

FIXTURE_LINKS = (
    "# Reference links\n\n"
    "1. Fixture Author (2020) — Fixture Title Here\n"
    "   https://example.org/fixture\n"
)

PLAN_MD = """# PLAN

## Milestones

| # | Milestone | Status | Blocked on |
|---|---|---|---|
| 1 | Fixture milestone one | **done** | — |
| 2 | Fixture milestone two | **next** | Field survey |
"""


def load_server():
    spec = importlib.util.spec_from_file_location(
        "kapan_website_server", REPO_ROOT / "website" / "server.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def make_static_dir(tmp_path: Path, *, built: bool) -> Path:
    static_dir = tmp_path / ("static-built" if built else "static-empty")
    static_dir.mkdir(parents=True)
    (static_dir / "index.html").write_text("<html>sim</html>", encoding="utf-8")
    (static_dir / "landing.html").write_text("<html>studies</html>", encoding="utf-8")
    if built:
        docs = static_dir / "docs"
        docs.mkdir()
        (docs / "index.html").write_text("BUILT-DOCS-MARKER", encoding="utf-8")
        (docs / "thesis.html").write_text("THESIS-MARKER", encoding="utf-8")
    return static_dir


def load_build_docs():
    spec = importlib.util.spec_from_file_location(
        "kapan_build_docs", REPO_ROOT / "scripts" / "build_docs.py"
    )
    module = importlib.util.module_from_spec(spec)
    # dataclasses resolve cls.__module__ via sys.modules during class creation.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def write_fixture_tree(
    tmp_path: Path, *, bogus_token: bool = False, extra_overview: str = ""
):
    """Create repo/vault/workspace fixture dirs; return (repo, vault, workspace, out)."""
    repo = tmp_path / "repo"
    vault = tmp_path / "vault"
    workspace = tmp_path / "workspace"
    out = repo / "website" / "static" / "docs"

    repo.mkdir(parents=True, exist_ok=True)
    (repo / "PLAN.md").write_text(PLAN_MD, encoding="utf-8")
    docs_src = repo / "website" / "docs-src"
    docs_src.mkdir(parents=True)
    for name in DOCS_SRC_FILES:
        body = "# Fixture Title\n\nBody text.\n\n{{figure:fig3_research_design|Fixture fig}}\n"
        if bogus_token and name == "overview.md":
            body += "\n{{bogus_token}}\n"
        if extra_overview and name == "overview.md":
            body += "\n" + extra_overview + "\n"
        (docs_src / name).write_text(body, encoding="utf-8")

    static_data = repo / "website" / "static" / "data"
    static_data.mkdir(parents=True)
    (static_data / "layers.meta.json").write_text(
        '{"trees_illustrative": 535}', encoding="utf-8"
    )
    (static_data / "buildings.meta.json").write_text(
        '{"total": 1581}', encoding="utf-8"
    )

    figures = vault / "figures"
    figures.mkdir(parents=True)
    for name in FIGURE_FILES:
        (figures / name).write_bytes(f"png-{name}".encode())

    refs = vault / "Kapan Thesis References"
    refs.mkdir(parents=True)
    (refs / "references.bib").write_text(FIXTURE_BIB, encoding="utf-8")
    (vault / "reference-links.md").write_text(FIXTURE_LINKS, encoding="utf-8")

    demo = workspace / "outputs" / "demo" / "full"
    (demo / "figures").mkdir(parents=True)
    (demo / "visual_report").mkdir(parents=True)
    (demo / "animation").mkdir(parents=True)
    (demo / "scenario_summary.csv").write_text(SCENARIO_CSV, encoding="utf-8")
    (demo / "sweep_unlit.csv").write_text(SWEEP_CSV, encoding="utf-8")
    (demo / "figures" / "fixture-fig.png").write_bytes(b"png-fixture-fig")
    (demo / "visual_report" / "fixture-plate.png").write_bytes(b"png-fixture-plate")
    (demo / "Kapan ABM Demonstration Report.pdf").write_bytes(b"%PDF-fixture")
    (demo / "Kapan ABM Demonstration Report.docx").write_bytes(b"docx-fixture")
    (demo / "animation" / "day_scenario.mp4").write_bytes(b"mp4-fixture")

    return repo, vault, workspace, out


def build_fixture(tmp_path: Path, *, bogus_token: bool = False):
    module = load_build_docs()
    repo, vault, workspace, out = write_fixture_tree(
        tmp_path, bogus_token=bogus_token
    )
    report = module.build_docs(
        repo_root=repo,
        vault=str(vault),
        workspace=str(workspace),
        out_dir=out,
    )
    return module, report, repo, vault, workspace, out


def test_build_renders_pages_sidebar_and_copies_figure(tmp_path):
    module, report, repo, vault, workspace, out = build_fixture(tmp_path)

    for slug in PAGE_SLUGS:
        assert (out / f"{slug}.html").is_file(), slug
    assert sorted(report.pages) == sorted(PAGE_SLUGS)

    index_html = (out / "index.html").read_text(encoding="utf-8")
    assert "<h1" in index_html
    assert "Fixture Title" in index_html
    for slug in PAGE_SLUGS:
        if slug == "index":
            assert 'href="/docs/"' in index_html
        else:
            assert f'href="/docs/{slug}"' in index_html
    assert (out / "assets" / "fig3_research_design.png").is_file()
    # Pages are served at /docs/<slug>, so asset URLs must be absolute
    # under the /static mount — relative "assets/..." would 404 there.
    assert '/static/docs/assets/fig3_research_design.png' in index_html
    assert any("fig3_research_design" in a for a in report.assets)
    # Template markers (Review Focus #5): table wrapper CSS + mobile query.
    assert ".table-wrap" in index_html
    assert "@media" in index_html
    # No page-level horizontal pan at 390px: clip guard + flex min-width.
    assert "overflow-x: clip" in index_html
    assert "min-width: 0" in index_html
    assert 'rel="icon"' in index_html
    assert "/static/favicon.svg" in index_html
    # Shared design tokens with the simulation page + serif display type.
    assert "#ffffff" in index_html
    assert "Times New Roman" in index_html


def test_missing_input_fails_loudly_and_writes_nothing(tmp_path):
    module = load_build_docs()
    repo, vault, workspace, out = write_fixture_tree(tmp_path)
    (vault / "figures" / "fig2_study_block.png").unlink()

    with pytest.raises(module.MissingInputsError) as excinfo:
        module.build_docs(
            repo_root=repo,
            vault=str(vault),
            workspace=str(workspace),
            out_dir=out,
        )
    assert "fig2_study_block.png" in " ".join(excinfo.value.missing)
    assert not (out / "index.html").exists()


def test_unknown_placeholder_is_an_error(tmp_path):
    module = load_build_docs()
    repo, vault, workspace, out = write_fixture_tree(
        tmp_path, bogus_token=True
    )
    with pytest.raises(ValueError, match="bogus_token"):
        module.build_docs(
            repo_root=repo,
            vault=str(vault),
            workspace=str(workspace),
            out_dir=out,
        )


def test_wrap_tables_wraps_bare_tables():
    module = load_build_docs()
    wrapped = module._wrap_tables("<p>x</p><table><tr><td>1</td></tr></table>")
    assert wrapped == (
        '<p>x</p><div class="table-wrap"><table><tr><td>1</td></tr></table></div>'
    )


def test_scenario_table_contains_fixture_values(tmp_path):
    module = load_build_docs()
    repo, vault, workspace, out = write_fixture_tree(tmp_path)
    demo = workspace / "outputs" / "demo" / "full"
    table_html = module.scenario_table_html(demo / "scenario_summary.csv")
    assert "<table" in table_html
    assert "night_spine" in table_html
    assert "8.56" in table_html
    assert "closure" in table_html
    assert "236.00" in table_html


def test_sweep_table_contains_fixture_values(tmp_path):
    module = load_build_docs()
    repo, vault, workspace, out = write_fixture_tree(tmp_path)
    demo = workspace / "outputs" / "demo" / "full"
    table_html = module.sweep_table_html(demo / "sweep_unlit.csv")
    assert "<table" in table_html
    assert "0.000" in table_html
    assert "8.185" in table_html


def test_milestone_table_parses_plan():
    module = load_build_docs()
    table_html = module.milestone_table_html(REPO_ROOT / "PLAN.md")
    assert "Toy network" in table_html
    assert "**" not in table_html


def test_references_page_has_title_year_and_url(tmp_path):
    module = load_build_docs()
    repo, vault, workspace, out = write_fixture_tree(tmp_path)
    refs_html = module.references_html(
        vault / "Kapan Thesis References" / "references.bib",
        vault / "reference-links.md",
    )
    assert "Fixture Title Here" in refs_html
    assert "2020" in refs_html
    assert "https://example.org/fixture" in refs_html


def test_layer_stats_renders_values(tmp_path):
    module = load_build_docs()
    repo, vault, workspace, out = write_fixture_tree(tmp_path)
    data_dir = repo / "website" / "static" / "data"
    stats_html = module.layer_stats_html(
        data_dir / "layers.meta.json", data_dir / "buildings.meta.json"
    )
    assert "535" in stats_html
    assert "1581" in stats_html


def test_report_links_copied_and_quoted(tmp_path):
    module = load_build_docs()
    repo, vault, workspace, out = write_fixture_tree(tmp_path)
    demo = workspace / "outputs" / "demo" / "full"
    assets_dir = tmp_path / "assets-out"
    links_html = module.report_links_html(
        demo / "Kapan ABM Demonstration Report.pdf",
        demo / "Kapan ABM Demonstration Report.docx",
        demo / "animation" / "day_scenario.mp4",
        assets_dir,
    )
    assert (assets_dir / "Kapan ABM Demonstration Report.pdf").is_file()
    assert "Kapan%20ABM%20Demonstration%20Report.pdf" in links_html


def test_missing_csv_is_validation_error(tmp_path):
    module = load_build_docs()
    repo, vault, workspace, out = write_fixture_tree(tmp_path)
    (workspace / "outputs" / "demo" / "full" / "sweep_unlit.csv").unlink()
    with pytest.raises(module.MissingInputsError) as excinfo:
        module.build_docs(
            repo_root=repo,
            vault=str(vault),
            workspace=str(workspace),
            out_dir=out,
        )
    assert "sweep_unlit.csv" in " ".join(excinfo.value.missing)
    assert not (out / "index.html").exists()


def test_generated_placeholders_wired_into_build(tmp_path):
    module = load_build_docs()
    repo, vault, workspace, out = write_fixture_tree(
        tmp_path, extra_overview="{{scenario_table}}\n\n{{milestone_table}}"
    )
    module.build_docs(
        repo_root=repo, vault=str(vault), workspace=str(workspace), out_dir=out
    )
    index_html = (out / "index.html").read_text(encoding="utf-8")
    assert "night_spine" in index_html
    assert "Fixture milestone one" in index_html


def _docs_client(tmp_path, monkeypatch, *, built: bool):
    from fastapi.testclient import TestClient

    server = load_server()
    static_dir = make_static_dir(tmp_path, built=built)
    monkeypatch.setattr(server, "STATIC_DIR", static_dir)
    monkeypatch.setattr(server, "DOCS_DIR", static_dir / "docs")
    return TestClient(server.app)


def test_docs_routes_serve_built_pages(tmp_path, monkeypatch):
    client = _docs_client(tmp_path, monkeypatch, built=True)
    assert "BUILT-DOCS-MARKER" in client.get("/docs").text
    thesis = client.get("/docs/thesis")
    assert thesis.status_code == 200
    assert "THESIS-MARKER" in thesis.text
    assert client.get("/docs/thesis.html").status_code == 200


def test_docs_notice_when_not_built(tmp_path, monkeypatch):
    client = _docs_client(tmp_path, monkeypatch, built=False)
    docs = client.get("/docs")
    assert docs.status_code == 200
    assert "not built" in docs.text
    assert "#ffffff" in docs.text
    assert "/static/favicon.svg" in docs.text
    results = client.get("/docs/results")
    assert results.status_code == 200
    assert "not built" in results.text
    assert client.get("/").status_code == 200


def test_docs_unknown_slug_404(tmp_path, monkeypatch):
    client = _docs_client(tmp_path, monkeypatch, built=True)
    assert client.get("/docs/nope").status_code == 404


def test_docs_mobile_nav_and_foundations(tmp_path):
    module = load_build_docs()
    repo, vault, workspace, out = write_fixture_tree(tmp_path)
    module.build_docs(
        repo_root=repo, vault=str(vault), workspace=str(workspace), out_dir=out
    )
    html = (out / "index.html").read_text(encoding="utf-8")
    for token in (
        "viewport-fit=cover",
        "docsNavToggle",
        "docsSidebar",
        "aria-expanded",
        "scroll-margin-top",
        "font-size: 18px",
        "th:first-child",
        "env(safe-area-inset-top)",
    ):
        assert token in html, token


def test_docs_mobile_contents_button_drawer_and_swipe(tmp_path):
    module = load_build_docs()
    repo, vault, workspace, out = write_fixture_tree(tmp_path)
    module.build_docs(
        repo_root=repo, vault=str(vault), workspace=str(workspace), out_dir=out
    )
    html = (out / "index.html").read_text(encoding="utf-8")
    header = html.split('<header class="top">', 1)[1].split("</header>", 1)[0]
    # The header keeps only the simulation look (brand + pill); the menu
    # control lives outside the bar as a floating Contents pill.
    assert "docsNavToggle" not in header
    assert "order: -1;" not in html
    assert (
        '<button type="button" class="docsNavToggle" id="docsNavToggle" '
        'aria-label="Open documentation menu" aria-expanded="false" '
        'aria-controls="docsSidebar">' in html
    )
    assert "html.js .docsNavToggle" in html
    assert "position: fixed; right: calc(16px + env(safe-area-inset-right));" in html
    assert "bottom: calc(16px + env(safe-area-inset-bottom));" in html
    # The menu opens as a drawer with a scrim and its own close button.
    assert 'class="docsDrawerHead"' in html
    assert 'class="docsDrawerClose" id="docsDrawerClose"' in html
    assert 'class="docsScrim" id="docsScrim" hidden' in html
    assert "html.js nav.sidebar.open { display: flex; flex-direction: column;" in html
    assert "z-index: 60;" in html
    assert "docsDrawerIn" in html
    # Button, scrim, close button, Esc and left-edge swipe all drive setOpen.
    assert "function setOpen(open)" in html
    assert "setOpen(true)" in html
    assert 'btn.addEventListener("click"' in html
    assert 'scrim.addEventListener("click"' in html
    assert 'closeBtn.addEventListener("click"' in html
    assert 'document.addEventListener("keydown"' in html
    assert 'document.addEventListener("touchstart"' in html
    assert "function swipeOpens" in html
    assert "swallowClick" in html
    assert "docsMenuOpen" in html
    assert 'Close" : "Open") + " documentation menu"' in html
    # The page filter hides every non-matching entry of the flat list.
    assert 'bar.querySelectorAll("li").forEach' in html
    assert "item.hidden = !hit;" in html


def test_docs_header_matches_the_simulation_header(tmp_path):
    module = load_build_docs()
    repo, vault, workspace, out = write_fixture_tree(tmp_path)
    module.build_docs(
        repo_root=repo, vault=str(vault), workspace=str(workspace), out_dir=out
    )
    html = (out / "index.html").read_text(encoding="utf-8")
    header = html.split('<header class="top">', 1)[1].split("</header>", 1)[0]
    # The same lockup as the simulation page: mark + wordmark and one pill
    # linking back to the simulation. The demonstration badge is not repeated
    # in the documentation header.
    assert 'class="mark" aria-hidden="true"' in header
    assert "demoBadge" not in header
    assert "demoBadge" not in html
    assert "Demonstration model: priors, not measured behaviour" not in header
    assert 'class="docsLink" href="/"' in header
    assert ">Simulation</a>" in header
    # Same header chrome as the simulation page: teal accent, inset/shadowed
    # bar and the uppercase letter-spaced wordmark.
    assert "--ui-accent:#0f6b63" in html
    assert "var(--ui-accent)" in html
    assert "0 8px 24px -18px rgba(60,45,25,.35)" in html
    assert "letter-spacing: .14em" in html
    assert 'class="brandPhone"' in header
    assert "flex-wrap: nowrap" in html
    assert "header.top nav a.docsLink" in html
    assert "min-height: 44px" in html
    assert 'aria-label="Simulation home"' in header
    # The wordmark itself is the way home: it links to the simulation page
    # from every documentation page.
    assert '<a class="brand" href="/">' in header
    # No hamburger inside the nav bar: the mobile menu button sits outside
    # the header and floats over the page instead.
    assert "docsNavToggle" not in header
    assert html.index("</header>") < html.index('id="docsNavToggle"')


def test_busiest_lanes_table_is_contained_for_narrow_cards():
    sim_sources = _sim_sources()
    assert 'class="anTableScroll"><table class="anTable"' in sim_sources
    assert ".anTableScroll{display:block;width:100%;max-width:100%}" in sim_sources
    assert ".anTableScroll{display:block;width:100%;max-width:100%;overflow-x" not in sim_sources
    assert "scroll horizontally" not in sim_sources
    # On phones each lane becomes a stacked card row with micro labels, so
    # the betweenness column fits the card without sideways scrolling.
    assert ".anTableScroll .anTable td:nth-child(5)::before{content:\"betweenness\"}" in sim_sources


def test_phone_view_bar_and_brand_home_link():
    sim_sources = _sim_sources()
    # The Simulation | Analysis switch is the full-width segmented bar on
    # phones again (not the floating pill), its two segments sharing the row.
    assert ".viewTabs{position:fixed;top:calc(52px + env(safe-area-inset-top,0px));left:0;right:0" in sim_sources
    assert ".viewTabs button{flex:1 1 0;min-width:0;min-height:var(--tap)" in sim_sources
    assert "transform:translateX(-50%);right:auto" not in sim_sources
    # The wordmark is a link to the home page (the simulation) everywhere.
    assert '<a class="brand" href="/">' in sim_sources
    # Lanes are named simply (Lane 1..10) with the junction pair as tooltip.
    assert 'title="${esc(r.u)}-${esc(r.v)}">Lane ${i + 1}' in sim_sources


def test_map_2d_numbers_the_busiest_lanes():
    # The 2D map traces its ten busiest lanes as whole segments carrying the
    # same numbers as the Analysis > Busiest lanes table.
    sim_sources = _sim_sources()
    assert "function flatBusiestLanes(n){" in sim_sources
    assert "function flatLanePoint(pts, f){" in sim_sources
    assert 'ctx.strokeStyle = "rgba(15,107,99,.7)";' in sim_sources


def test_mini_map_can_be_hidden_and_is_remembered():
    # The inset has its own × and the choice survives a reload; the Layers
    # entry (More on phones) brings it back.
    sim_sources = _sim_sources()
    assert 'id="miniClose" aria-label="Hide the mini map"' in sim_sources
    assert 'localStorage.setItem("kapanMiniMap"' in sim_sources
    assert 'localStorage.getItem("kapanMiniMap")' in sim_sources
    assert "function setMiniMap(open" in sim_sources
    # Cesium renders on demand, not in a continuous second WebGL loop.
    assert "viewer.scene.requestRenderMode = true;" in sim_sources
    # The inset shows the 3D Earth on every screen - no width gate.
    assert "miniCesiumMQ.matches" not in sim_sources


def test_touch_polish_baseline_and_pressed_states():
    # No OS tap flash on controls - a pressed look replaces it - and panel
    # scrolls stay inside their panel.
    sim_sources = _sim_sources()
    assert "-webkit-tap-highlight-color:transparent" in sim_sources
    assert "touch-action:manipulation" in sim_sources
    assert ".pressed{transform:scale(.97)}" in sim_sources
    assert 'document.addEventListener("pointerdown"' in sim_sources
    for release in ("pointerup", "pointercancel", "pointerleave"):
        assert f'document.addEventListener("{release}", clearPressed' in sim_sources
    # Layout-shifting hovers only on real pointer devices.
    assert "@media (hover:hover) and (pointer:fine){" in sim_sources
    assert "overscroll-behavior:contain" in sim_sources
    # The failure strip is positioned by its class above the dock, not inline.
    assert 'el.className = "failureStrip";' in sim_sources
    assert ".failureStrip{position:fixed" in sim_sources


def test_qol_polish_markers():
    # SW update prompt with a versioned shell cache; idle warning before the
    # session is freed; first-visit orientation remembered; export guards
    # that say what would make export available.
    sim_sources = _sim_sources()
    sw = (REPO_ROOT / "website" / "static" / "sw.js").read_text(encoding="utf-8")
    assert 'const CACHE = "kapan-shell-' in sw
    assert "controllerchange" in sim_sources
    assert 'toastNote("updateToast"' in sim_sources
    assert "function checkIdle(){" in sim_sources
    assert "Your run will be freed after 30 idle minutes." in sim_sources
    assert 'localStorage.getItem("kapanIntroSeen")' in sim_sources
    assert "This is a live simulation, not a recording." in sim_sources
    assert "run the simulation first" in sim_sources
    assert "let the walkers move first" in sim_sources


def test_docs_sidebar_is_flat_and_lists_the_survey(tmp_path):
    module = load_build_docs()
    repo, vault, workspace, out = write_fixture_tree(tmp_path)
    module.build_docs(
        repo_root=repo, vault=str(vault), workspace=str(workspace), out_dir=out
    )
    html = (out / "index.html").read_text(encoding="utf-8")
    sidebar = html.split('<nav class="sidebar"', 1)[1].split("</nav>", 1)[0]
    # The original flat page list, with the survey as one more entry - no
    # themed group headings.
    assert '<li class="group">' not in sidebar
    assert "<h2>" not in sidebar  # no themed group headings
    for heading in ("Start here", "The model", "Doing the work"):
        assert heading not in sidebar, heading
    assert 'href="/docs/survey"' in sidebar
    assert "line-height: 1.35" in html
    # Readable menu text: the sidebar links are 15px, not the old 13.5px.
    assert "padding: 5px 10px; font-size: 15px; line-height: 1.35" in html


def test_sim_assets_are_split_files():
    static = REPO_ROOT / "website" / "static"
    index = (static / "index.html").read_text(encoding="utf-8")
    css = static / "css" / "sim.css"
    js = static / "js" / "sim.js"
    assert css.is_file() and css.stat().st_size > 1000
    assert js.is_file() and js.stat().st_size > 10000
    assert "/static/css/sim.css" in index
    assert "/static/js/sim.js" in index
    assert "<style>" not in index  # styles live in the stylesheet now
    assert "pathCache" in js.read_text(encoding="utf-8")
    assert ".stagebar" in css.read_text(encoding="utf-8")


def test_mobile_foundations_sheet_and_badge():
    src = _sim_sources()
    index = (REPO_ROOT / "website" / "static" / "index.html").read_text(encoding="utf-8")
    assert "viewport-fit=cover" in index
    for token in (
        "env(safe-area-inset-bottom)",
        "100dvh",
        "sheetHandle",
        "setSheetSnap",
        "panelToggle",
        "panel-collapsed",
        "expert priors, not measured",
        "illustrative",
        "layersBtn",
        "layers-open",
    ):
        assert token in src, token


def test_forms_playback_speed_and_inputmode():
    src = _sim_sources()
    for token in ("simSpeedSel", "setSimSpeed", "inputmode", "Playback speed"):
        assert token in src, token


def test_perf_mode_render_on_demand_and_delta_paths_client():
    src = _sim_sources()
    for token in (
        "pathUpdates", "pathsById", "perfToggle", "setPerfMode",
        "__kapanPerf", "requestIdleCallback", "perfRenderCap", "markDirty", 'phone && snap === "peek"',
        "armLMesh", "legLMesh", "gaitPhase", "swingLeg",
    ):
        assert token in src, token


def test_desktop_sidebar_is_never_peek_hidden():
    """Regression: setSheetSnap("peek") at boot must not hide the desktop
    rail - peek visibility/inert applies only under the phone media query."""
    src = _sim_sources()
    assert 'const phone = window.matchMedia("(max-width: 600px)").matches;' in src
    assert 'phone && snap === "peek"' in src


def test_satellite_minimap_sources():
    src = _sim_sources()
    for token in ("miniMap", "World_Imagery", "utmToLonLat", "drawMiniMap", "miniMapAttr",
                  "satPane", "splitView", "setSplitView", "drawSatellite", "sin(8 * mu)",
                  "satGoogle", "setSatSource", "handballLocalTarget", "depthM",
                  "cesiumWrap", "syncCesium", "createGooglePhotorealistic3DTileset", "satKeyBtn",
                  "createWorldTerrainAsync", "fromIonAssetId", "kapanIonToken",
                  # The pane collapses to the mini inset on request; portrait
                  # phones stack the imagery above the map.
                  "satMiniBtn", "syncSatToggle", "column-reverse",
                  # Esri World Imagery has no real tiles above z19 (it serves a
                  # grey "Map data not yet available" placeholder); the Cesium
                  # layer must be capped there, as the canvas mini-map is.
                  "maximumLevel: 19"):
        assert token in src, token


def test_tree_variants_asset_and_loader():
    data = REPO_ROOT / "website" / "static" / "data" / "tree_variants.json"
    assert data.is_file()
    assert data.stat().st_size < 400_000
    doc = json.loads(data.read_text(encoding="utf-8"))
    variants = doc["variants"]
    assert len(variants) >= 2
    for v in variants:
        assert len(v["positions"]) == len(v["normals"]) == len(v["colors"])
        assert len(v["positions"]) % 3 == 0
        tris = len(v["indices"]) // 3
        assert 200 <= tris <= 4000, (v.get("name"), tris)
    src = _sim_sources()
    assert "treeVariants" in src
    assert "buildTreesFallback" in src


def test_touch_controls_pan_select_follow_and_hints():
    src = _sim_sources()
    for token in (
        "pinchMid", "panTargetBy", "tooltipPinned", "lastTap",
        "viewFollow", "followId", "reducedMotionMQ",
    ):
        assert token in src, token
    # The always-on hint chips were removed from the stage (the map stays
    # clean); gestures live in the ? help panel and the simulation guide.
    assert "kbdHint" not in src
    assert "touchHint" not in src
    assert "<b>Touch</b>" in src


def test_sim_page_links_favicon_and_theme_color():
    sim_html = _sim_sources()
    assert "/static/favicon.svg" in sim_html
    assert "theme-color" in sim_html
    assert (REPO_ROOT / "website" / "static" / "favicon.svg").is_file()


def test_sim_ui_minimal_and_qe_controls():
    sim_html = _sim_sources()
    for gone in (
        "Six coloured AI-agent characters walking",
        "Meet the six agents",
        "Model &amp; data notes",
        "Watch for",
        "BUILDING THE BLOCK",
        'id="caseBriefCard"',
        'id="facLegend"',
        'class="orbitHint"',
        'class="focusTag"',
    ):
        assert gone not in sim_html, gone
    assert 'id="tiltUpBtn"' in sim_html
    assert 'id="tiltDownBtn"' in sim_html
    assert '"KeyQ"' in sim_html
    assert '"KeyE"' in sim_html
    assert 'aria-label="Look up (Q)"' in sim_html
    assert 'aria-label="Look down (E)"' in sim_html


def test_shift_arrows_rotate_normal_arrows_move():
    sim_html = _sim_sources()
    # Tap handler: Shift branch looks around in place (lookBy), plain
    # branch flies along the view (flyBy) and strafes (panBy sideways).
    tap_rest = sim_html.split("} else if (shiftHeld) {", 1)[1]
    tap_shift, tap_normal = tap_rest.split("} else {", 1)
    tap_normal = tap_normal.split("});", 1)[0]
    assert "lookBy(0.035, 0)" in tap_shift
    assert "cam.gTheta +=" not in tap_shift
    assert "panBy" not in tap_shift
    assert "panBy(-0.78 * speedMul, 0)" in tap_normal
    assert "flyBy(0.78 * speedMul)" in tap_normal
    assert "cam.gTheta" not in tap_normal
    # Left-drag also looks in place rather than orbiting the target.
    assert "lookBy(-dx * 0.0062, -dy * 0.0062)" in sim_html
    # Held-glide path: same reversal.
    held_rest = sim_html.split("\n    if (shiftHeld) {", 1)[1]
    held_shift, held_normal = held_rest.split("\n    } else {", 1)
    assert "orbit +=" in held_shift
    assert "panR" not in held_shift
    assert "panR +=" in held_normal[:600]
    assert "orbit +=" not in held_normal[:600]
    # Docs guide describes the same scheme.
    guide = _read_src("simulation-guide.md")
    assert "Shift + arrows / WASD" in guide and "Rotate" in guide
    assert "Arrow keys or WASD | Fly" in guide


def test_pan_speed_matches_orbit_speed():
    sim_html = _sim_sources()
    # Held pan is derived from the orbit rate so move and rotate match at
    # any radius (pan step = radius * 0.045 metres).
    assert "KEY_PAN_RATE = KEY_ORBIT_RATE / 0.045" in sim_html
    # Tap pan matches the 0.035 rad orbit tap: 0.035 / 0.045 = 0.78 steps.
    assert "panBy(-0.78 * speedMul, 0)" in sim_html
    assert "panBy(0.78 * speedMul, 0)" in sim_html


def test_camera_speed_control_scales_movement():
    sim_html = _sim_sources()
    assert 'id="speedDownBtn"' in sim_html
    assert 'id="speedUpBtn"' in sim_html
    assert 'id="speedVal"' in sim_html
    assert "SPEED_STEPS" in sim_html
    assert "KEY_PAN_RATE * speedMul" in sim_html
    assert "panBy(-0.78 * speedMul, 0)" in sim_html
    assert "localStorage" in sim_html


def test_sim_has_river_contour_north_and_scale():
    sim_html = _sim_sources()
    assert 'id="northArrow"' in sim_html
    assert 'id="scaleBar"' in sim_html
    assert 'id="showContours"' in sim_html
    assert "buildRiver" in sim_html
    assert "buildContours" in sim_html


def test_world_rect_bounds_navigation_and_muted_contours():
    sim_html = _sim_sources()
    assert "WORLD_RECT" in sim_html
    assert "function clampTarget" in sim_html
    assert "clamp(cam.gTarget.x, -800, 800)" not in sim_html
    assert sim_html.count("LineLoop") >= 1  # outer world bound (core is a band mesh now)
    assert "coreBand" in sim_html  # study-boundary band
    assert "0xb3ab9c" in sim_html  # muted minor contour tone


def test_agent_scale_reduced():
    sim_html = _sim_sources()
    assert "[235, 2.0]" in sim_html
    # Far-zoom stops raised so people stay visible at overview zoom.
    assert "[1800, 5.0]" in sim_html
    assert "[235, 3.6]" not in sim_html


def test_scale_bar_steps_down_to_street_zoom():
    sim_html = _sim_sources()
    # The bar picks the largest round distance that fits its 110 px slot,
    # starting from the smallest step: the old 100 m default drew a bar over
    # a thousand pixels long at street zoom.
    assert "const SCALE_STEPS = [1, 2, 5" in sim_html
    assert "let metres = SCALE_STEPS[0];" in sim_html
    assert "let metres = 100;" not in sim_html
    # The pixel width changes continuously with zoom, so it is part of the
    # cache key; caching on the label alone froze the bar between switches.
    assert "const key = `${label}:${px}`;" in sim_html


def test_day_night_and_isolate_view_controls():
    sim_html = _sim_sources()
    for token in (
        'id="dayBtn"',
        'id="nightBtn"',
        "isolateProfile",
        "activateAgentRow",
        "loadsByProfile",
        "loadsFemale",
        "rebuildLaneOverlay",
        "P1_female",
    ):
        assert token in sim_html, token
    assert 'id="femaleToggle"' not in sim_html


def test_study_boundary_band_markers():
    sim_html = _sim_sources()
    for token in ("coreBand", "Study boundary", "0xb3402a", "bandHole"):
        assert token in sim_html, token


def test_flat_2d_map_view_markers():
    sim_html = _sim_sources()
    for token in (
        'id="flat2d"',
        'id="view3dBtn"',
        'id="view2dBtn"',
        "setViewMode",
        "kapanViewMode",
        "flatDraw",
        "flatFit",
        "flatZoomAt",
        "body.view2d",
        "sat2dView",
    ):
        assert token in sim_html, token
    # Closed lanes keep their meaning in 2D: dashed red, like the 3D boxes.
    assert "setLineDash([6, 4])" in sim_html
    # The 3D renderer is paused (not torn down) while the flat map shows.
    assert 'if (viewMode === "2d")' in sim_html
    # The satellite inset is shown by default again on desktop/tablet.
    assert 'document.body.classList.add("sat-open")' in sim_html


def test_lane_labels_and_character_usage_markers():
    # Each lane reads "Point (A) to Point (B)" and shows how much each of the
    # six characters walked it. Points are named by the road(s) meeting
    # there, else the nearest mapped landmark, else the real OSM id - never
    # an invented name - and the per-character counts come from the server's
    # loadsByProfile (they sum exactly to the lane total).
    sim_html = _sim_sources()
    for token in (
        "pointLabel", "edgeLabel", "usageRows", "edgeTooltipHTML",
        "flatPickEdge", "flatSelect", "flatClearSelection", "pinnedEdgeIdx",
        "loadsByProfile",
    ):
        assert token in sim_html, token
    assert "Point (${pointLabel(e.u)}) to Point (${pointLabel(e.v)})" in sim_html
    assert "near ${best.name}" in sim_html
    assert "NEAR_PLACE_M" in sim_html
    # 2D hover + tap wiring and the picked-lane highlight.
    assert 'flatCanvas.addEventListener("pointermove"' in sim_html
    assert "flat.sel" in sim_html


def test_home_reached_shows_the_largest_arriving_group():
    # Hidden by default: reached-home building colours only run when opted in
    # (?homeColour=1 or localStorage kapanHomeColour=1). When enabled, a
    # junction's buildings take the colour of the LARGEST group of walkers
    # that arrived there (repainted when the majority changes), and the 2D
    # view draws a ring in the same colour; cleared when a run restarts.
    sim_html = _sim_sources()
    for token in (
        "buildingPartsByJunction", "buildingColors", "homeTints", "homeCounts",
        "countedArrivals", "majorityLabel", "paintHome", "clearHomeTints",
        "syncHomeTints", "vertexColors", "HOME_COLOUR_ENABLED",
        "kapanHomeColour", "homeColour=1",
    ):
        assert token in sim_html, token
    # Off by default: the sync entry point returns before counting anything.
    assert "if (!HOME_COLOUR_ENABLED) return;" in sim_html
    # ...but reachable from the Layers popover, remembered in localStorage.
    assert 'id="showHomeColours"' in sim_html
    assert 'localStorage.setItem("kapanHomeColour"' in sim_html
    # Every walker is counted once, and the junction repaints only when the
    # majority label actually changes.
    assert "if (countedArrivals.has(a.id)) continue;" in sim_html
    assert "if (majority !== shown)" in sim_html
    # A tie keeps the current colour instead of flapping.
    assert "tie && current ? current : best" in sim_html
    # Marked only on arrival (status 1), never for walkers or stranded agents.
    assert "if (a.status !== 1) continue;  // arrived only" in sim_html
    # The 2D ring is drawn live over the cached fabric.
    assert "for (const [junction, label] of homeTints)" in sim_html


def test_path_heat_overlay_and_chart_markers():
    sim_html = _sim_sources()
    for token in (
        "HEAT_RAMP",
        "heatColor",
        "clumpStats",
        "drawFlatHeat",
        "renderHeat",
        'id="heatChart"',
        'id="heatStats"',
        "__heatDebug",
    ):
        assert token in sim_html, token
    # The clumping readout is a number, not only a picture.
    assert "Gini" in sim_html
    # Overview: the headline numbers carry their units and their source.
    for token in ('id="ovStats"', 'id="ovSource"', "Unit:", "pedestrians"):
        assert token in sim_html, token


def test_charts_pane_intrinsic_layout_markers():
    # Each Charts category takes only the surface its content needs:
    # a 12-column start-aligned grid (no card stretches to its row-mate),
    # the heat map as its own near-square card, route mini-maps large
    # (see below). The Mesa time-series charts were removed by decision:
    # the headline strip carries the live numbers, per-profile sparklines
    # carry walking-over-time, and timeseries.csv rides in the Download ZIP.
    sim_html = _sim_sources()
    assert "mesaLive" not in sim_html
    assert "renderCharts" not in sim_html
    for token in (
        'class="heatCard"',
        "grid-template-columns:repeat(12,minmax(0,1fr))",
        "align-items:start",
        ".chartsGrid .heatCard{grid-column:span 3",
        "aspect-ratio:16/15",
        # Route choices are the main comparison: two across on desktop,
        # each card a boundary-cropped chart with its reading (the legend)
        # on the right - the separate explanation block is gone.
        ".routeMinis{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))",
        "grid-template-columns:minmax(0,3fr) minmax(0,2fr)",
        'class="rLegend"',
        "routeMiniBounds",
        "stroke-width:2.4",
    ):
        assert token in sim_html, token
    assert 'id="routeWhy"' not in sim_html


def test_charts_views_shell_markers():
    # One long All page plus one tab per agent, inside the Charts pane, with
    # the Map | Charts switch untouched and the header naming the live run.
    sim_html = _sim_sources()
    for token in ('id="analysisHeader"', 'id="analysisNav"', 'id="analysisViews"',
                  'role="tablist"', "buildProfileTabs", "setProfileView",
                  "Pedestrian Movement Analysis",
                  "Spatial patterns, behavioural characteristics and simulation outcomes.",
                  'id="view-all"'):
        assert token in sim_html, token
    # The Map | Charts switch survives the redesign.
    assert 'id="tabCharts"' in sim_html and 'id="tabMap"' in sim_html


def test_profile_tabs_and_agent_panel_markers():
    # All is one page; each agent tab repaints its own panel from that
    # profile's share of the same snapshot (the server sends per-profile
    # lane loads), so the tab can never show another agent's numbers.
    sim_html = _sim_sources()
    for token in ("renderAgentPanel", "loadsByProfile", 'class="agStats"',
                  'class="agHeatCanvas"', "flowMapSVG", "drawHeatGrid",
                  "routeCardHTML", "graduatedLegend", "heatRampFor"):
        assert token in sim_html, token
    # The seven analysis views are no longer navigation.
    assert "CHARTS_VIEWS" not in sim_html


def test_morphology_view_markers():
    sim_html = _sim_sources()
    for token in ('id="moWidth"', 'id="moBetweenness"', 'id="moLanes"',
                  "width_vs_density", "betweenness_vs_count"):
        assert token in sim_html, token


def test_movement_view_markers():
    sim_html = _sim_sources()
    for token in ('id="mvTravel"', 'id="mvSpeed"', 'id="mvProfiles"', "anPaintView"):
        assert token in sim_html, token
    assert "mean_travel_min" in sim_html and "p90_travel_min" in sim_html


def test_behaviour_view_markers():
    sim_html = _sim_sources()
    for token in ('id="bhProfiles"', 'id="bhKruskal"', "kruskal", "ci95_half"):
        assert token in sim_html, token


def test_spatial_view_markers():
    sim_html = _sim_sources()
    for token in ('id="spFlow"', 'id="spCentrality"', 'id="spBottlenecks"',
                  "spScaleBar", "graduatedLegend", "OpenStreetMap contributors, ODbL",
                  "EPSG:32645"):
        assert token in sim_html, token


def test_comparison_view_markers():
    sim_html = _sim_sources()
    for token in ('id="cmpChart"', 'id="cmpDescribe"', 'id="cmpEmpty"', "dumbbell"):
        assert token in sim_html, token


def test_reliability_view_markers():
    sim_html = _sim_sources()
    for token in ('id="rlCI"', 'id="rlStats"', 'id="rlStatement"',
                  "not calibrated", "not validated"):
        assert token in sim_html, token


def test_export_and_print_markers():
    sim_html = _sim_sources()
    for token in ("downloadSvg", "downloadCanvas", "exportChartsCsv",
                  "@media print", "printHidden"):
        assert token in sim_html, token


def test_charts_views_responsive_rules():
    sim_html = _sim_sources()
    # Phones: the seven tabs share one line (no horizontal scroll) with short
    # labels; the full names stay the accessible names.
    for token in (".analysisNav{display:flex;overflow-x:visible",
                  ".analysisNav button{flex:1 1 0",
                  ".tabShort{display:inline}",
                  "@media (max-width:600px)"):
        assert token in sim_html, token


def test_pwa_offline_markers():
    # Installable PWA that opens offline read-only: the worker caches the
    # shell and never the API, and the page keeps the last received state.
    sim_html = _sim_sources()
    for token in ('rel="manifest" href="/manifest.webmanifest"',
                  'navigator.serviceWorker.register("/sw.js")',
                  'const OFFLINE_KEY = "kapanOfflineState"',
                  "function loadOfflineState()",
                  "function enterOfflineMode()",
                  "enterOfflineMode();",
                  "The simulation server is unreachable, so the run is read-only."):
        assert token in sim_html, token
    static = REPO_ROOT / "website" / "static"
    sw = (static / "sw.js").read_text(encoding="utf-8")
    assert 'url.pathname.startsWith("/api/")' in sw          # live data is never cached
    assert "caches.match(req, {ignoreSearch: true})" in sw    # ?v= assets resolve offline
    manifest = json.loads((static / "manifest.webmanifest").read_text(encoding="utf-8"))
    assert manifest["start_url"] == "/" and manifest["scope"] == "/"
    assert {"192x192", "512x512"} <= {icon["sizes"] for icon in manifest["icons"]}
    for icon in manifest["icons"]:
        assert (static / icon["src"].removeprefix("/static/")).is_file(), icon["src"]


def test_building_use_layer_markers():
    # Only mapped non-residential uses are painted, matched to footprints by
    # geometry (the shared buildings.geojson is never rewritten), toggled from
    # the Layers popover - and the untagged majority is left alone.
    sim_html = _sim_sources()
    for token in ('id="showBuildingUse"', 'id="buildingUseLegend"', "building_use.json",
                  "BUILDING_USE_TONES", "matchBuildingUse", "applyBuildingUse",
                  "untyped"):
        assert token in sim_html, token
    data = json.loads((REPO_ROOT / "website" / "static" / "data" / "building_use.json")
                      .read_text(encoding="utf-8"))
    assert data["items"], "no classified buildings"
    assert "residential" not in {item["use"] for item in data["items"]}
    assert data["counts"].get("education", 0) > 0 and data["counts"].get("commercial", 0) > 0


def test_charts_controls_are_real_only():
    # Scenario and lane typology are the only select controls with data
    # behind them (the profile lives in the tabs now); experiment / run /
    # time-interval selectors are not shipped.
    sim_html = _sim_sources()
    for token in ('id="ctrlScenario"', 'id="ctrlTypology"',
                  'id="controlsNote"', "laneTypology", "setLaneTypology"):
        assert token in sim_html, token
    for absent in ('id="ctrlProfile"', 'id="ctrlExperiment"', 'id="ctrlRun"', 'id="ctrlInterval"'):
        assert absent not in sim_html, absent


def test_chart_card_and_status_markers():
    # One card anatomy everywhere; the status map can only claim what is true.
    sim_html = _sim_sources()
    for token in ("DATA_STATUS", "statusChip", "cardHead", ".chartCard",
                  "data-status", "Simulated output"):
        assert token in sim_html, token
    # The honesty labels exist as vocabulary, but nothing today may show them.
    assert 'empirical: {label: "EMPIRICAL"' in sim_html
    assert 'calibrated: {label: "CALIBRATED"' in sim_html
    assert 'validated: {label: "VALIDATED"' in sim_html


def test_wasd_pans_the_2d_map():
    # The 3D fly keys double as 2D pan keys (the flat view freezes the 3D
    # camera), Shift+W/S zoom, and held keys glide per frame rather than
    # stepping once per OS key repeat.
    sim_html = _sim_sources()
    flat_key = sim_html[sim_html.index("function flatKey(ev){"):]
    flat_key = flat_key[:flat_key.index("function flatIntegrate")]
    for key in ("KeyW", "KeyA", "KeyS", "KeyD"):
        assert f'"{key}"' in flat_key, key
    assert '"KeyQ"' in flat_key and '"KeyE"' in flat_key
    # Q/E replaced the Shift+W/S zoom.
    assert "ev.shiftKey && ev.code" not in flat_key
    assert "flatHeld.set(ev.code" in flat_key
    assert "function flatRelease(code){" in flat_key  # sub-frame tap fallback
    assert "function flatIntegrate(dt){" in sim_html
    # Uniform motion: constant speed while held, immediate stop on release.
    # No eased velocity state (that decayed step-by-step into a stumble).
    assert "flatVel" not in sim_html
    assert "moved: false" in flat_key or "moved:false" in flat_key or "act.moved" in sim_html
    assert "Math.hypot" in flat_key  # diagonal pan keeps the same speed
    assert 'if (viewMode === "2d") flatIntegrate(dt);' in sim_html


def test_earthquake_case_markers():
    # The earthquake case ships its aftershock closures with the case and
    # shakes the 3D view when one lands; it is a labelled diagnostic, not
    # a seismic model.
    sim_html = _sim_sources()
    for token in ("quakeOffset", "Aftershock", "quakeSeen", "camera.position.sub(shake)"):
        assert token in sim_html, token
    assert "runEvents = (c.events || [])" in sim_html


def test_failure_guards_markers():
    # Stability guards: one bad frame, chart or promise must not stop the
    # simulation, and a hung backend must not freeze the controls.
    sim_html = _sim_sources()
    for token in ("reportFailure", 'addEventListener("error"',
                  "unhandledrejection", "webglcontextlost",
                  "webglcontextrestored", "AbortController",
                  'safe("profile charts"'):
        assert token in sim_html, token


def test_analysis_view_markers():
    # The Analysis view reads the server's /api/analysis (the same
    # definitions as the R pipeline), labels itself simulated, and can export
    # its tables - it must never quietly drop one of those parts. The blocks
    # now live in the seven Charts views; Reliability is their honesty home.
    sim_html = _sim_sources()
    for token in ("rlStatement", "renderAnalysis", "exportChartsCsv",
                  "/api/analysis", "not observed pedestrian behaviour",
                  "Lane overlap"):
        assert token in sim_html, token


def test_route_choice_explanation_markers():
    # The explanation compares like with like and never implies a choice
    # that did not exist: the alternative is searched on the same lanes the
    # walker may use (core for contained demand), the most revealing walk is
    # shown, and a no-trade-off card says whether the path was the only one.
    sim_html = _sim_sources()
    for token in (
        "adjCore",
        "coreOnly",
        "dijkstraRoute",
        "secondBestGap",
        "gapCache",
        "Only one path connects this walk's junctions",
        "walks found a cheaper detour",
    ):
        assert token in sim_html, token
    # Every walk is checked (the O-D cache pays for it), never a silent sample.
    assert "r.count % 5" not in sim_html
    assert "r.count % 20" not in sim_html


def test_research_dashboard_stays_in_research_extra():
    pyproject = (REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8")
    assert "research = [" in pyproject
    research_block = pyproject.split("research = [", 1)[1].split("]", 1)[0]
    assert "solara" in research_block
    assert "altair" in research_block
    # Vercel installs requirements.txt only: the dashboard must never ride
    # into the deployed build.
    req = REPO_ROOT / "requirements.txt"
    if req.is_file():
        body = req.read_text(encoding="utf-8").lower()
        assert "solara" not in body
        assert "altair" not in body
    app = REPO_ROOT / "app_2d.py"
    assert app.is_file()
    assert "solara" in app.read_text(encoding="utf-8")


def test_agents_travel_along_paths_and_night_looks_dark():
    sim_html = _sim_sources()
    assert "pathState" in sim_html
    assert "polylinePoint" in sim_html
    assert "pathCache" in sim_html
    assert "projectArclength" in sim_html
    assert "pointAtArclength" in sim_html
    assert "lampsSpine" in sim_html
    assert "refreshNightVisual" in sim_html


def test_named_green_places_are_labelled():
    sim_html = _sim_sources()
    for token in ("placeLabels", "addPlaceLabel", "CanvasTexture"):
        assert token in sim_html, token
    green = json.loads(
        (REPO_ROOT / "website" / "static" / "data" / "green.geojson").read_text(
            encoding="utf-8"
        )
    )
    names = [
        (f.get("properties") or {}).get("name") for f in green["features"]
    ]
    assert "Kapan Handball Ground" in names


def test_server_doc_pages_match_build_script_pages():
    server = load_server()
    build_docs = load_build_docs()
    assert list(server.DOCS_PAGES) == [slug for slug, _, _ in build_docs.PAGES]


def _read_src(name: str) -> str:
    path = REPO_ROOT / "website" / "docs-src" / name
    return path.read_text(encoding="utf-8")


def test_docs_src_pages_carry_required_markers():
    overview = _read_src("overview.md")
    assert "Demonstration, not validation" in overview
    assert "[Open the simulation](/)" in overview

    thesis = _read_src("thesis.md")
    assert "{{figure:fig3_research_design|" in thesis
    assert "## Sources" in thesis

    study_area = _read_src("study-area.md")
    assert "89.7" in study_area
    assert "15.6" in study_area
    for logical in ("fig1a_valley", "fig1b_block", "fig2_study_block", "fig1_study_area"):
        assert f"{{{{figure:{logical}|" in study_area

    model = _read_src("model.md")
    assert "341" in model
    assert "397" in model
    assert "fig4_model_structure" in model
    for heading in ("Purpose", "Input data", "Submodels"):
        assert heading in model


def test_docs_src_data_and_behaviour_markers():
    data = _read_src("data.md")
    assert "{{layer_stats}}" in data
    assert "illustrative" in data
    assert "397" in data

    behaviour = _read_src("behaviour.md")
    assert "never tuned" in behaviour
    assert "P0_male" in behaviour
    assert "P1_female" in behaviour
    assert "Male" in behaviour
    assert "Sexual Minority" in behaviour
    assert "length_m * (1 + w_unlit" in behaviour


def test_docs_src_results_markers():
    results = _read_src("results.md")
    for token in (
        "{{scenario_table}}",
        "{{sweep_table}}",
        "{{report_links}}",
        "{{gallery:demo-figures}}",
        "{{gallery:visual-atlas}}",
    ):
        assert token in results
    assert "not an earthquake" in results
    assert "field validation" in results


def test_results_source_has_no_typed_result_numbers():
    results = _read_src("results.md")
    for typed in ("8.18", "8.56", "964", "236", "0.70"):
        assert typed not in results, typed


def test_docs_src_final_pages_markers():
    implementation = _read_src("implementation.md")
    assert "route_choice.py" in implementation
    assert "only place behaviour" in implementation
    assert "summary.json" in implementation
    assert "impl_mesa_performance" in implementation

    guide = _read_src("simulation-guide.md")
    for case_title in ("Normal day", "Night", "Earthquake", "Core lane cut"):
        assert case_title in guide
    # Day and night only for now: the trimmed cases must not come back
    # into the guide without the author's decision.
    for removed in ("All lanes lit", "Lanes closed", "All six together", "Dusk at 18:00"):
        assert removed not in guide
    assert "[Open the simulation](/)" in guide

    references = _read_src("references.md")
    assert "{{references}}" in references

    roadmap = _read_src("roadmap.md")
    assert "{{milestone_table}}" in roadmap
    assert "heterogeneity" in roadmap
    assert "model boundary" in roadmap

    docs_src = REPO_ROOT / "website" / "docs-src"
    assert sorted(p.name for p in docs_src.glob("*.md")) == sorted(DOCS_SRC_FILES)


def test_agent_behaviour_menu_sources():
    src = _sim_sources()
    for token in (
        "agentMenuBackdrop", "agentMenuList", "agentMenuSliders",
        "openAgentMenu",
        "AGENT_SLIDERS", "agentMenuApply", "P1_female",
    ):
        assert token in src, token
