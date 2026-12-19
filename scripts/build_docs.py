"""Build the Kapan research documentation pages (/docs) from thesis sources.

Narrative pages are curated Markdown under ``website/docs-src/``. Data-driven
blocks (demonstration tables, galleries, references) are generated here from
the canonical thesis vault so numbers never go stale. Output is written to
``website/static/docs/`` (git-ignored, local/private).

Usage (from repo root):
    uv run python scripts/build_docs.py [--vault PATH] [--workspace PATH] [--out PATH]
"""

from __future__ import annotations

import argparse
import csv
import html
import json
import os
import re
import shutil
import sys
from urllib.parse import quote
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import markdown

# (slug, title, source file under website/docs-src/) in sidebar order.
# The "index" slug is the Overview, served at /docs/ and /docs/index.
PAGES: tuple[tuple[str, str, str], ...] = (
    ("index", "Overview", "overview.md"),
    ("thesis", "Thesis & proposal", "thesis.md"),
    ("study-area", "Study area", "study-area.md"),
    ("model", "Model description (ODD)", "model.md"),
    ("data", "Data register & layers", "data.md"),
    ("behaviour", "Behaviour & parameters", "behaviour.md"),
    ("results", "Experiments & results", "results.md"),
    ("implementation", "Implementation & reproducibility", "implementation.md"),
    ("simulation-guide", "Simulation guide", "simulation-guide.md"),
    ("survey", "Field survey & questionnaire", "survey.md"),
    ("references", "References", "references.md"),
    ("roadmap", "Roadmap & decisions", "roadmap.md"),
)

# Logical figure name -> path relative to the vault root.
FIGURE_SOURCES: dict[str, Path] = {
    "fig1_study_area": Path("figures/fig1_study_area.png"),
    "fig1a_valley": Path("figures/fig1a_valley.png"),
    "fig1b_block": Path("figures/fig1b_block.png"),
    "fig2_study_block": Path("figures/fig2_study_block.png"),
    "fig3_research_design": Path("figures/fig3_research_design.png"),
    "fig4_model_structure": Path("figures/fig4_model_structure.png"),
}

# Placeholder tokens replaced by generated content (see _generated_html).
GENERATED_TOKENS = (
    "scenario_table",
    "sweep_table",
    "references",
    "milestone_table",
    "layer_stats",
    "report_links",
)

_TOKEN_RE = re.compile(r"\{\{([^{}]+)\}\}")


@dataclass(frozen=True)
class DocsPaths:
    repo_root: Path
    vault_root: Path
    workspace_root: Path


@dataclass
class BuildReport:
    pages: list[str]
    assets: list[str] = field(default_factory=list)
    out_dir: Path | None = None


class MissingInputsError(Exception):
    """Raised before anything is written when required inputs are absent."""

    def __init__(self, missing: list[str]):
        self.missing = sorted(missing)
        super().__init__(
            "Missing required documentation inputs:\n"
            + "\n".join(f"  - {p}" for p in self.missing)
        )


def _resolve(base: Path, value: str | Path) -> Path:
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = base / path
    return path.resolve()


def resolve_paths(
    repo_root: Path,
    vault: str | None = None,
    workspace: str | None = None,
) -> DocsPaths:
    """Resolve vault/workspace roots: flags > env vars > repo-relative defaults."""
    repo_root = Path(repo_root).resolve()
    vault_value = vault or os.environ.get("KAPAN_THESIS_VAULT")
    if vault_value:
        vault_root = _resolve(repo_root, vault_value)
    else:
        vault_root = repo_root.parent
    workspace_value = workspace or os.environ.get("KAPAN_WORKSPACE")
    if workspace_value:
        workspace_root = _resolve(repo_root, workspace_value)
    else:
        workspace_root = repo_root.parent / "Agentic Simulation Thesis"
    return DocsPaths(
        repo_root=repo_root, vault_root=vault_root, workspace_root=workspace_root
    )


def _demo_dir(paths: DocsPaths) -> Path:
    return paths.workspace_root / "outputs" / "demo" / "full"


def gallery_dirs(paths: DocsPaths) -> dict[str, Path]:
    demo = _demo_dir(paths)
    return {
        "demo-figures": demo / "figures",
        "visual-atlas": demo / "visual_report",
    }


def required_inputs(paths: DocsPaths) -> list[Path]:
    repo = paths.repo_root
    demo = _demo_dir(paths)
    required: list[Path] = [
        repo / "PLAN.md",
        repo / "website" / "static" / "data" / "layers.meta.json",
        repo / "website" / "static" / "data" / "buildings.meta.json",
        paths.vault_root / "reference-links.md",
        paths.vault_root / "Kapan Thesis References" / "references.bib",
        demo / "scenario_summary.csv",
        demo / "sweep_unlit.csv",
        demo / "Kapan ABM Demonstration Report.pdf",
        demo / "Kapan ABM Demonstration Report.docx",
        demo / "animation" / "day_scenario.mp4",
    ]
    required += [
        repo / "website" / "docs-src" / source for _, _, source in PAGES
    ]
    required += [paths.vault_root / rel for rel in FIGURE_SOURCES.values()]
    required += list(gallery_dirs(paths).values())
    # De-duplicate, preserving order.
    seen: set[Path] = set()
    unique: list[Path] = []
    for path in required:
        if path not in seen:
            seen.add(path)
            unique.append(path)
    return unique


def render_markdown(text: str) -> str:
    return markdown.markdown(
        text, extensions=["tables", "fenced_code", "sane_lists"]
    )


STYLES = """
:root { color-scheme: light;
  /* Document style (distinct from the simulation page on purpose):
     plain white page, Times New Roman text, centred measure.
     --muted darkened so small text passes AA on white. */
  /* Document style (distinct from the simulation page on purpose):
     plain white page, Times New Roman text, centred measure. */
  --paper:#ffffff; --panel:#ffffff; --ink:#1b1712; --ink-soft:#45403a;
  --muted:#5f5a52; --line:#e5e3dc; --line-2:#d4d0c6; --chip:#f5f5f2;
  --brick:#b3402a; --ui-accent:#0f6b63; --river:#0e5aa8;
  --shadow-sm:0 1px 2px rgba(0,0,0,.05);
  --sans:ui-sans-serif,"Inter","Segoe UI Variable Text","Segoe UI",system-ui,-apple-system,"Helvetica Neue",Arial,sans-serif;
  --serif:"Times New Roman",Times,Georgia,serif;
}
* { box-sizing: border-box; }
body { margin: 0; font-family: var(--serif); font-size: 18px; line-height: 1.75;
       color: var(--ink); background: #ffffff;
       overflow-x: hidden; overflow-x: clip;
       -webkit-font-smoothing: antialiased; }
::selection { background: rgba(179,64,42,.20); }
a { color: var(--river); text-decoration: underline; text-underline-offset: 3px;
    text-decoration-color: var(--line-2); }
a:hover { color: var(--brick); text-decoration-color: var(--brick); }
a:focus-visible, button:focus-visible { outline: 2px solid var(--brick); outline-offset: 2px; }
.skip-link { position: absolute; left: -9999px; top: auto; }
.skip-link:focus { left: 8px; top: 8px; background: var(--ink); color: #fff;
                   padding: 8px 12px; z-index: 10; text-decoration: none;
                   display: inline-flex; align-items: center; min-height: 44px; }
header.top { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center;
             gap: 8px 14px; min-height: 54px; padding: calc(8px + env(safe-area-inset-top)) 18px 8px; background: var(--panel);
             border-bottom: 1px solid var(--line);
             box-shadow: 0 1px 0 rgba(255,255,255,.6) inset, 0 8px 24px -18px rgba(60,45,25,.35);
             position: relative; z-index: 5; line-height: 1.45; }
.docsNavToggle { display: none; }
.docsDrawerHead, .docsScrim { display: none; }
header.top .brand { display: flex; align-items: center; gap: 10px; font-weight: 800;
                    letter-spacing: .14em; text-transform: uppercase;
                    font-size: clamp(12px, 1.6vw, 14px); white-space: nowrap;
                    color: inherit; text-decoration: none; border-radius: 6px; }
header.top .brand:hover { color: var(--ink); }
header.top .brand:focus-visible { outline: 2px solid var(--brick); outline-offset: 3px; }
header.top .brandPhone { display: none; }
header.top .brand .mark { width: 10px; height: 10px; border-radius: 3px; background: linear-gradient(135deg,var(--ui-accent),var(--ink));
                    box-shadow: 4px 4px 0 -1px rgba(15,107,99,.24); flex: none; }
header.top nav { display: flex; gap: 8px; margin-left: auto; }
header.top nav a { font-size: 11px; font-weight: 650; color: var(--ink-soft);
             text-decoration: none; border: 1px solid var(--line-2); border-radius: 999px;
             padding: 6px 12px; background: var(--panel); white-space: nowrap; }
header.top nav a:hover { color: var(--ink); border-color: #cfcabf; background: var(--chip); }
header.top nav a.docsLink { display: inline-flex; align-items: center; gap: 6px;
             transition: border-color .16s, color .16s, background .16s; }
header.top .docsLink svg { width: 11px; height: 11px; flex: none; opacity: .8; }
.layout { display: flex; align-items: stretch; justify-content: center; }
nav.sidebar { flex: 0 0 248px; position: sticky; top: 0; align-self: flex-start;
              max-height: 100vh; max-height: 100dvh; overflow-y: auto; scrollbar-width: thin;
              scrollbar-color: var(--line-2) transparent;
              background: var(--panel); border-right: 1px solid var(--line);
              padding: 18px 10px 18px 18px; }
nav.sidebar ul { list-style: none; margin: 0; padding: 0; }
nav.sidebar li { margin: 2px 0; }
nav.sidebar a { display: block; padding: 6px 10px; text-decoration: none; color: var(--ink-soft);
                border-left: 3px solid transparent; border-radius: 0 8px 8px 0; font-size: 13.5px; }
nav.sidebar a:hover { color: var(--ink); background: var(--chip); }
nav.sidebar a[aria-current="page"] { border-left-color: var(--brick); color: var(--ink);
                                    font-weight: 700; background: var(--chip); }
main { flex: 0 1 auto; min-width: 0; width: min(46rem, 100%); margin: 0 auto;
       padding: 44px 28px 64px; overflow-wrap: anywhere; }
main h1 { font-family: var(--serif); font-size: clamp(1.6rem, 4vw, 2.1rem); font-weight: 700; line-height: 1.2;
          letter-spacing: 0; text-align: center; margin: 2px 0 24px; scroll-margin-top: 84px; }
main h2 { font-family: var(--serif); font-size: clamp(1.25rem, 3vw, 1.5rem); font-weight: 700; line-height: 1.3;
          margin: 40px 0 12px; padding-top: 22px; border-top: 1px solid var(--line); scroll-margin-top: 84px; }
main h3 { font-family: var(--serif); font-size: 1.08rem; font-weight: 700;
          color: var(--ink); margin: 26px 0 8px; scroll-margin-top: 84px; }
main p { margin: 0 0 12px; }
main blockquote { margin: 18px 0; padding: 10px 14px 10px 18px; border-left: 3px solid var(--brick);
          color: var(--ink-soft); background: var(--chip); border-radius: 0 10px 10px 0; }
main blockquote p { margin: 0; }
main code { font-size: .88em; background: var(--chip); border: 1px solid var(--line);
          border-radius: 5px; padding: 1px 5px; }
main pre { background: var(--chip); color: var(--ink); border: 1px solid var(--line); border-radius: 10px;
          box-shadow: var(--shadow-sm); padding: 14px 18px; overflow-x: auto; margin: 14px 0; }
main pre code { background: none; border: 0; padding: 0; font-size: .86em; }
main table { border-collapse: collapse; width: 100%; font-size: 13.5px; line-height: 1.5; }
main th, main td { padding: 8px 12px; border-bottom: 1px solid var(--line); text-align: left;
           vertical-align: top; overflow-wrap: break-word; }
main tr:last-child td { border-bottom: 0; }
main th { background: var(--chip); font-weight: 650; font-size: 12px; letter-spacing: .03em; }
.table-wrap { overflow-x: auto; max-width: 100%; background: var(--panel);
              border: 1px solid var(--line); border-radius: 10px;
              box-shadow: var(--shadow-sm); margin: 14px 0; }
main img { max-width: 100%; height: auto; }
main video, main iframe, main object { max-width: 100%; height: auto; }
main figure { margin: 18px 0; background: var(--panel); border: 1px solid var(--line);
              border-radius: 10px; box-shadow: var(--shadow-sm); padding: 10px; }
main figure img { display: block; border-radius: 6px; }
main figcaption { font-size: 12.5px; color: var(--muted); margin-top: 8px; }
main hr { border: 0; border-top: 1px solid var(--line); margin: 28px 0; }
.prevnext { display: flex; justify-content: space-between; gap: 10px; margin-top: 44px;
            padding-top: 18px; border-top: 1px solid var(--line); }
.prevnext a { font-size: 11px; font-weight: 650; color: var(--ink-soft); text-decoration: none;
              border: 1px solid var(--line-2); border-radius: 999px; padding: 6px 12px;
              background: var(--panel); }
.prevnext a:hover { color: var(--ink); background: var(--chip); }
footer.stamp { padding: 14px 18px; border-top: 1px solid var(--line);
               font-size: 12.5px; color: var(--muted); background: var(--panel); }
@media (max-width: 760px) {
  header.top { padding: calc(8px + env(safe-area-inset-top)) 12px 8px; }
  header.top nav { flex-wrap: wrap; }
  header.top nav a { min-height: 44px; display: inline-flex; align-items: center; }
  header.top .brand { font-size: 11px; letter-spacing: .08em; }
  header.top nav a.docsLink { font-size: 0; gap: 0; padding: 0;
                              min-width: 44px; justify-content: center; }
  header.top nav a.docsLink svg { width: 18px; height: 18px; }
  .layout { flex-direction: column; }
  html.js .docsNavToggle { display: inline-flex; align-items: center; gap: 8px;
                   position: fixed; right: calc(16px + env(safe-area-inset-right));
                   bottom: calc(16px + env(safe-area-inset-bottom));
                   z-index: 45; min-height: 48px; padding: 0 18px 0 15px;
                   border: 1px solid var(--line-2); border-radius: 999px;
                   background: rgba(255,255,255,.94); backdrop-filter: blur(12px);
                   -webkit-backdrop-filter: blur(12px);
                   box-shadow: 0 14px 32px -14px rgba(27,23,18,.45), 0 1px 0 rgba(255,255,255,.9) inset;
                   font-family: var(--sans); font-size: 13px; font-weight: 700;
                   letter-spacing: .01em; color: var(--ink); cursor: pointer;
                   -webkit-tap-highlight-color: transparent;
                   transition: transform .12s ease, border-color .16s ease, background .16s ease; }
  html.js .docsNavToggle:hover { border-color: #cfcabf; background: #fff; }
  .docsNavToggle:active { transform: scale(.97); }
  nav.sidebar { flex: none; width: 100%; max-height: none; position: static;
                border-right: 0; border-bottom: 1px solid var(--line); padding: 8px 12px; }
  html.js nav.sidebar { display: none; }
  html.js nav.sidebar.open { display: flex; flex-direction: column;
                position: fixed; top: 0; left: 0; bottom: 0; z-index: 60;
                align-self: auto;
                width: min(320px, 86vw); max-height: none; overflow-y: auto;
                padding: calc(16px + env(safe-area-inset-top)) 14px
                         calc(20px + env(safe-area-inset-bottom)) 16px;
                background: var(--panel); border-right: 1px solid var(--line);
                box-shadow: 18px 0 48px -24px rgba(27,23,18,.55);
                animation: docsDrawerIn .22s cubic-bezier(.22,.8,.3,1); }
  html.js .docsDrawerHead { display: flex; align-items: center; justify-content: space-between;
                gap: 10px; flex: none; margin: 0 0 14px; padding: 0 0 10px 4px;
                border-bottom: 1px solid var(--line); }
  .docsDrawerTitle { font-family: var(--serif); font-size: 20px; font-weight: 700;
                line-height: 1.2; color: var(--ink); }
  .docsDrawerClose { display: inline-flex; align-items: center; justify-content: center;
                flex: none; width: 44px; height: 44px; padding: 0;
                border: 1px solid var(--line-2); border-radius: 50%; background: var(--panel);
                font-family: var(--sans); font-size: 24px; line-height: 1; color: var(--ink-soft);
                cursor: pointer; }
  .docsScrim:not([hidden]) { display: block; position: fixed; inset: 0; z-index: 55;
                background: rgba(27,23,18,.42); }
  html.docsMenuOpen, html.docsMenuOpen body { overflow: hidden; }
  footer.stamp { padding-bottom: calc(80px + env(safe-area-inset-bottom)); }
  nav.sidebar ul { display: block; }
  nav.sidebar li { margin: 2px 0; }
  nav.sidebar a { display: flex; align-items: center; min-height: 44px; border-left: 3px solid transparent;
                  border-radius: 0 8px 8px 0; padding: 9px 12px; font-size: 14px; }
  nav.sidebar a[aria-current="page"] { border-left-color: var(--ink); }
  main { padding: 18px 16px calc(40px + env(safe-area-inset-bottom)); width: 100%; max-width: none; }
  main h1 { font-size: 1.55rem; }
  main h2 { font-size: 1.25rem; }
  main pre { padding: 12px 14px; font-size: 12.5px; }
  main table { font-size: 12.5px; }
  main th, main td { padding: 7px 9px; }
  main figure { padding: 8px; }
  .table-wrap { -webkit-overflow-scrolling: touch; }
  .prevnext { flex-wrap: wrap; }
  .prevnext a { min-height: 44px; display: inline-flex; align-items: center; }
  .table-wrap th:first-child, .table-wrap td:first-child { position: sticky; left: 0; z-index: 1; background: var(--panel); }
  .table-wrap th:first-child { background: var(--chip); }
  main pre { max-width: 100%; }
}
@media (max-width: 600px) {
  header.top { flex-wrap: nowrap; justify-content: flex-start; gap: 5px;
               min-height: 52px; padding: calc(6px + env(safe-area-inset-top)) 8px 6px;
               box-shadow: none; }
  header.top .brand { flex: 1 1 auto; min-width: 0; gap: 8px; min-height: 44px;
                      font-size: 0; letter-spacing: 0; text-transform: none; }
  header.top .brand .mark { width: 13px; height: 13px; border-radius: 4px; }
  header.top .brandFull { display: none; }
  header.top .brandPhone { display: inline-flex; align-items: baseline;
                           font-size: 21px; font-weight: 850; letter-spacing: -.03em;
                           line-height: 1; white-space: nowrap; }
  header.top .brandPhone b { margin-left: 5px; color: var(--ui-accent);
                             font-size: inherit; font-weight: 850; letter-spacing: -.02em; }
  header.top nav { flex: none; margin-left: 0; }
  header.top nav a.docsLink { flex: none; width: 44px; min-width: 44px;
                              min-height: 44px; padding: 0;
                              border: 0; background: none; }
}
/* Layout additions only, in the document's own visual language: a page
   filter and a floating Contents button that opens a drawer. Typography
   and colours stay as they were. */
nav.sidebar a { padding: 5px 10px; font-size: 15px; line-height: 1.35; }
nav.sidebar a[aria-current="page"] { border-left-width: 2px; border-radius: 0;
  background: transparent; }
.docsFilter { display: block; margin: 0 0 14px; }
.docsFilter input { width: 100%; min-height: 38px; border: 1px solid var(--line-2);
  border-radius: 8px; padding: 0 10px; font-family: var(--serif); font-size: 15px;
  background: var(--panel); color: var(--ink); }
.docsFilter input:focus-visible { outline: 2px solid var(--brick); outline-offset: 1px; }
.docsFilterEmpty { margin: 6px 10px; font-size: 14px; color: var(--muted); }
.srOnly { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px;
  overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; border: 0; }
.docsNavToggle .burger { position: relative; display: inline-block; width: 14px;
  height: 2px; margin-right: 0; vertical-align: middle; background: currentColor; }
.docsNavToggle .burger::before, .docsNavToggle .burger::after { content: "";
  position: absolute; left: 0; width: 14px; height: 2px; background: currentColor; }
.docsNavToggle .burger::before { top: -4px; }
.docsNavToggle .burger::after { top: 4px; }
@keyframes docsDrawerIn { from { transform: translateX(-22px); opacity: .4; }
                           to { transform: none; opacity: 1; } }
@media (prefers-reduced-motion: reduce) {
  html.js nav.sidebar.open { animation: none; }
  .docsNavToggle:active { transform: none; }
}
"""

TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<link rel="icon" type="image/svg+xml" href="/static/favicon.svg">
<meta name="theme-color" content="#ffffff">
<title>__TITLE__ - Kapan Agents Based Modelling documentation</title>
<style>__STYLES__</style>
<script>document.documentElement.classList.add('js');</script>
</head>
<body>
<a class="skip-link" href="#content">Skip to content</a>
<header class="top">
  <a class="brand" href="/"><span class="mark" aria-hidden="true"></span><span class="brandFull">Kapan Agents Based Modelling</span><span class="brandPhone"><span>Kapan</span><b>ABM</b></span></a>
  <nav aria-label="Site">
    <a class="docsLink" href="/" aria-label="Simulation home"><svg viewBox="0 0 14 14" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"><path d="M2.4 3.6 5.6 2.4l2.8 1.2 3.2-1.2v8l-3.2 1.2-2.8-1.2-3.2 1.2z"/><path d="M5.6 2.4v8M8.4 3.6v8"/></svg>Simulation</a>
  </nav>
</header>
<button type="button" class="docsNavToggle" id="docsNavToggle" aria-label="Open documentation menu" aria-expanded="false" aria-controls="docsSidebar"><span class="burger" aria-hidden="true"></span>Contents</button>
<div class="layout">
  <nav class="sidebar" id="docsSidebar" aria-label="Documentation">
    <div class="docsDrawerHead">
      <span class="docsDrawerTitle">Contents</span>
      <button type="button" class="docsDrawerClose" id="docsDrawerClose" aria-label="Close documentation menu">&times;</button>
    </div>
    <label class="docsFilter"><span class="srOnly">Filter pages</span>
      <input type="search" id="docsFilter" placeholder="Filter pages..." autocomplete="off"></label>
    <ul>
__SIDEBAR__
    </ul>
    <p class="docsFilterEmpty" id="docsFilterEmpty" hidden>No page matches.</p>
  </nav>
  <main id="content">
__BODY__
__PREVNEXT__
  </main>
</div>
<div class="docsScrim" id="docsScrim" hidden></div>
<footer class="stamp">__STAMP__</footer>
<script>
(function () {
  var btn = document.getElementById("docsNavToggle");
  var bar = document.getElementById("docsSidebar");
  var scrim = document.getElementById("docsScrim");
  var closeBtn = document.getElementById("docsDrawerClose");
  if (!btn || !bar) return;
  function setOpen(open) {
    var hadFocus = bar.contains(document.activeElement);
    bar.classList.toggle("open", open);
    document.documentElement.classList.toggle("docsMenuOpen", open);
    if (scrim) scrim.hidden = !open;
    btn.setAttribute("aria-expanded", String(open));
    btn.setAttribute("aria-label", (open ? "Close" : "Open") + " documentation menu");
    if (open && closeBtn) closeBtn.focus();
    else if (!open && hadFocus) btn.focus();
  }
  btn.addEventListener("click", function () { setOpen(!bar.classList.contains("open")); });
  if (scrim) scrim.addEventListener("click", function () { setOpen(false); });
  if (closeBtn) closeBtn.addEventListener("click", function () { setOpen(false); });
  document.addEventListener("keydown", function (e) {
    if (!bar.classList.contains("open")) return;
    if (e.key === "Escape") { setOpen(false); btn.focus(); return; }
    if (e.key !== "Tab") return;
    var items = Array.prototype.filter.call(
      bar.querySelectorAll('a[href], button:not([disabled]), input:not([disabled])'),
      function (el) { return el.offsetParent !== null; });
    if (!items.length) return;
    var first = items[0], last = items[items.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  });
  bar.addEventListener("click", function (e) { if (e.target.closest("a")) setOpen(false); });
  // Touch: swipe right from the left side of the page to open the menu.
  var swipe = null;
  var swipeOpened = false;
  var swallowClick = false;
  function leftEdgeReached(e) {
    swipe = null;
    swipeOpened = false;
    if (bar.classList.contains("open")) return false;
    if (window.getComputedStyle(btn).display === "none") return false;
    if (e.touches.length !== 1) return false;
    var t = e.touches[0];
    if (t.clientX > Math.min(96, window.innerWidth * 0.3)) return false;
    if (e.target.closest && e.target.closest("input, textarea, select, .table-wrap, pre")) return false;
    swipe = { x: t.clientX, y: t.clientY };
    return true;
  }
  function swipeOpens(t) {
    if (!swipe) return false;
    var dx = t.clientX - swipe.x;
    var dy = t.clientY - swipe.y;
    if (dx >= 64 && dx > Math.abs(dy) * 1.5) {
      swipe = null;
      swipeOpened = true;
      setOpen(true);
      return true;
    }
    if (dx < -20 || Math.abs(dy) > 90) swipe = null;
    return false;
  }
  document.addEventListener("touchstart", function (e) { leftEdgeReached(e); }, { passive: true });
  document.addEventListener("touchmove", function (e) {
    if (e.touches.length === 1) swipeOpens(e.touches[0]);
  }, { passive: true });
  document.addEventListener("touchend", function (e) {
    if (e.changedTouches.length === 1) swipeOpens(e.changedTouches[0]);
    if (swipeOpened) {
      // Swallow the synthetic click under the finger so the swipe opens the
      // drawer without activating whatever link it lands on. Only a click at
      // the lift point is swallowed - the user's next deliberate click
      // elsewhere (the scrim, a link) must go through.
      var t = e.changedTouches[0];
      swallowClick = { x: t.clientX, y: t.clientY, until: Date.now() + 450 };
      swipeOpened = false;
    }
    swipe = null;
  }, { passive: true });
  document.addEventListener("touchcancel", function () { swipe = null; swipeOpened = false; }, { passive: true });
  document.addEventListener("click", function (e) {
    var s = swallowClick;
    if (!s) return;
    swallowClick = null;
    if (Date.now() > s.until) return;
    if (Math.abs(e.clientX - s.x) > 25 || Math.abs(e.clientY - s.y) > 25) return;
    e.preventDefault();
    e.stopPropagation();
  }, true);
  var input = document.getElementById("docsFilter");
  if (input) {
    input.addEventListener("input", function () {
      var q = input.value.trim().toLowerCase();
      var any = false;
      // Works for the flat page list and for grouped lists alike.
      bar.querySelectorAll("li").forEach(function (item) {
        if (!item.querySelector("a")) return;
        var hit = !q || item.textContent.toLowerCase().indexOf(q) !== -1;
        item.hidden = !hit;
        if (hit) any = true;
      });
      bar.querySelectorAll("li.group").forEach(function (group) {
        var shown = 0;
        group.querySelectorAll("li").forEach(function (item) {
          if (item.querySelector("a") && !item.hidden) shown++;
        });
        group.hidden = shown === 0;
      });
      var empty = document.getElementById("docsFilterEmpty");
      if (empty) empty.hidden = any;
    });
  }
})();
</script>
</body>
</html>
"""


def _sidebar_html(current_slug: str) -> str:
    items = []
    for slug, title, _ in PAGES:
        href = "/docs/" if slug == "index" else f"/docs/{slug}"
        current = ' aria-current="page"' if slug == current_slug else ""
        items.append(
            f'      <li><a href="{href}"{current}>{html.escape(title)}</a></li>'
        )
    return "\n".join(items)


def _prevnext_html(current_slug: str) -> str:
    slugs = [slug for slug, _, _ in PAGES]
    titles = {slug: title for slug, title, _ in PAGES}
    idx = slugs.index(current_slug)

    def link(slug: str) -> str:
        href = "/docs/" if slug == "index" else f"/docs/{slug}"
        return f'<a href="{href}">{html.escape(titles[slug])}</a>'

    prev = link(slugs[idx - 1]) if idx > 0 else "<span></span>"
    nxt = link(slugs[idx + 1]) if idx < len(slugs) - 1 else "<span></span>"
    return f'<nav class="prevnext" aria-label="Previous and next pages">{prev}{nxt}</nav>'


def _copy_asset(src: Path, dest: Path, copied: list[str], out_dir: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not (dest.exists() and src.resolve() == dest.resolve()):
        shutil.copyfile(src, dest)
    rel = dest.relative_to(out_dir).as_posix()
    if rel not in copied:
        copied.append(rel)


def _figure_html(
    logical: str, alt: str, paths: DocsPaths, out_dir: Path, copied: list[str]
) -> str:
    rel = FIGURE_SOURCES[logical]
    src = paths.vault_root / rel
    _copy_asset(src, out_dir / "assets" / src.name, copied, out_dir)
    return (
        f'<figure><img src="/static/docs/assets/{html.escape(src.name)}" '
        f'alt="{html.escape(alt, quote=True)}">'
        f"<figcaption>{html.escape(alt)}</figcaption></figure>"
    )


def _gallery_html(
    name: str, paths: DocsPaths, out_dir: Path, copied: list[str]
) -> str:
    src_dir = gallery_dirs(paths)[name]
    images = sorted(
        p
        for p in src_dir.iterdir()
        if p.is_file() and p.suffix.lower() in {".png", ".jpg", ".jpeg"}
    )
    blocks = []
    for img in images:
        _copy_asset(img, out_dir / "assets" / name / img.name, copied, out_dir)
        alt = img.stem.replace("_", " ").replace("-", " ")
        blocks.append(
            f'<figure><img src="/static/docs/assets/{name}/{html.escape(img.name)}" '
            f'alt="{html.escape(alt, quote=True)}">'
            f"<figcaption>{html.escape(alt)}</figcaption></figure>"
        )
    return "\n".join(blocks)


def _csv_table_html(csv_path: Path) -> str:
    with csv_path.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.reader(handle))
    if not rows:
        return ""
    head, body = rows[0], rows[1:]
    parts = ["<table><thead><tr>"]
    parts += [f"<th>{html.escape(col)}</th>" for col in head]
    parts.append("</tr></thead><tbody>")
    for row in body:
        parts.append("<tr>")
        parts += [f"<td>{html.escape(cell)}</td>" for cell in row]
        parts.append("</tr>")
    parts.append("</tbody></table>")
    return "".join(parts)


def scenario_table_html(csv_path: Path) -> str:
    return _csv_table_html(csv_path)


def sweep_table_html(csv_path: Path) -> str:
    return _csv_table_html(csv_path)


def milestone_table_html(plan_path: Path) -> str:
    rows: list[tuple[str, str, str]] = []
    for line in plan_path.read_text(encoding="utf-8").splitlines():
        if not re.match(r"\|\s*\d+\s*\|", line):
            continue
        cells = [c.strip().replace("**", "") for c in line.strip().strip("|").split("|")]
        if len(cells) >= 4:
            rows.append((cells[1], cells[2], cells[3]))
    parts = [
        "<table><thead><tr>"
        "<th>Milestone</th><th>Status</th><th>Blocked on</th>"
        "</tr></thead><tbody>"
    ]
    for milestone, status, blocked in rows:
        parts.append(
            f"<tr><td>{html.escape(milestone)}</td>"
            f"<td>{html.escape(status)}</td>"
            f"<td>{html.escape(blocked)}</td></tr>"
        )
    parts.append("</tbody></table>")
    return "".join(parts)


def layer_stats_html(layers_meta_path: Path, buildings_meta_path: Path) -> str:
    entries: list[tuple[str, str, str]] = []
    for meta_path in (layers_meta_path, buildings_meta_path):
        data = json.loads(meta_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            continue
        for key, value in data.items():
            if isinstance(value, (str, int, float, bool)) or value is None:
                entries.append((str(key), str(value), meta_path.name))
    entries.sort(key=lambda e: (e[0], e[2]))
    parts = [
        "<table><thead><tr>"
        "<th>Key</th><th>Value</th><th>Source file</th>"
        "</tr></thead><tbody>"
    ]
    for key, value, source in entries:
        parts.append(
            f"<tr><td>{html.escape(key)}</td>"
            f"<td>{html.escape(value)}</td>"
            f"<td>{html.escape(source)}</td></tr>"
        )
    parts.append("</tbody></table>")
    return "".join(parts)


def _bib_field(body: str, name: str) -> str:
    match = re.search(rf"{name}\s*=\s*\{{([^}}]*)\}}", body, re.IGNORECASE)
    return match.group(1).strip() if match else ""


def references_html(bib_path: Path, links_path: Path) -> str:
    items: list[str] = []
    bib_text = bib_path.read_text(encoding="utf-8")
    for match in re.finditer(r"@\w+\{[^,]+,(.*?)\n\}", bib_text, re.DOTALL):
        body = match.group(1)
        author = _bib_field(body, "author")
        title = _bib_field(body, "title")
        year = _bib_field(body, "year")
        text = " — ".join(p for p in [title] if p)
        if author or year:
            prefix = " ".join(p for p in [author, f"({year})" if year else ""] if p)
            text = f"{prefix} — {text}" if text else prefix
        if text:
            items.append(html.escape(text))
    links_text = links_path.read_text(encoding="utf-8")
    for block in re.split(r"(?m)^\s*\d+\.\s+", links_text)[1:]:
        entry = " ".join(block.strip().split())
        if entry.startswith("#") or entry.startswith("Save/bookmark"):
            continue
        urls = re.findall(r"https?://\S+", entry)
        text = html.escape(entry)
        for url in urls:
            text += f' (<a href="{html.escape(url, quote=True)}">{html.escape(url)}</a>)'
        items.append(text)
    return "<ol>" + "".join(f"<li>{item}</li>" for item in items) + "</ol>"


def report_links_html(
    report_pdf: Path, report_docx: Path, animation_mp4: Path, assets_dir: Path
) -> str:
    assets_dir.mkdir(parents=True, exist_ok=True)
    labelled = [
        ("Demonstration report (PDF)", report_pdf),
        ("Demonstration report (DOCX)", report_docx),
        ("Day-scenario animation (MP4)", animation_mp4),
    ]
    items = []
    for label, src in labelled:
        shutil.copyfile(src, assets_dir / src.name)
        href = f"/static/docs/assets/{quote(src.name)}"
        items.append(
            f'<li><a href="{html.escape(href, quote=True)}">{html.escape(label)}</a>'
            f" ({html.escape(src.name)})</li>"
        )
    return "<ul>" + "".join(items) + "</ul>"


def _generated_html(token: str, paths: DocsPaths, out_dir: Path, copied: list[str]) -> str:
    demo = _demo_dir(paths)
    if token == "scenario_table":
        return scenario_table_html(demo / "scenario_summary.csv")
    if token == "sweep_table":
        return sweep_table_html(demo / "sweep_unlit.csv")
    if token == "milestone_table":
        return milestone_table_html(paths.repo_root / "PLAN.md")
    if token == "layer_stats":
        data_dir = paths.repo_root / "website" / "static" / "data"
        return layer_stats_html(
            data_dir / "layers.meta.json", data_dir / "buildings.meta.json"
        )
    if token == "references":
        return references_html(
            paths.vault_root / "Kapan Thesis References" / "references.bib",
            paths.vault_root / "reference-links.md",
        )
    if token == "report_links":
        result = report_links_html(
            demo / "Kapan ABM Demonstration Report.pdf",
            demo / "Kapan ABM Demonstration Report.docx",
            demo / "animation" / "day_scenario.mp4",
            out_dir / "assets",
        )
        for name in (
            "Kapan ABM Demonstration Report.pdf",
            "Kapan ABM Demonstration Report.docx",
            "day_scenario.mp4",
        ):
            rel = f"assets/{name}"
            if rel not in copied:
                copied.append(rel)
        return result
    raise ValueError(f"Unknown placeholder: {{{{{token}}}}}")


def _process_placeholders(
    text: str, source_file: str, paths: DocsPaths, out_dir: Path, copied: list[str]
) -> str:
    def replace(match: re.Match) -> str:
        token = match.group(1).strip()
        if token.startswith("figure:"):
            spec = token[len("figure:") :]
            logical, _, alt = spec.partition("|")
            logical = logical.strip()
            if logical not in FIGURE_SOURCES:
                raise ValueError(
                    f"Unknown placeholder: {{{{{token}}}}} in {source_file}"
                )
            return _figure_html(logical, alt.strip(), paths, out_dir, copied)
        if token.startswith("gallery:"):
            name = token[len("gallery:") :].strip()
            if name not in gallery_dirs(paths):
                raise ValueError(
                    f"Unknown placeholder: {{{{{token}}}}} in {source_file}"
                )
            return _gallery_html(name, paths, out_dir, copied)
        if token in GENERATED_TOKENS:
            return _generated_html(token, paths, out_dir, copied)
        raise ValueError(
            f"Unknown placeholder: {{{{{token}}}}} in {source_file}"
        )

    return _TOKEN_RE.sub(replace, text)


def _wrap_tables(html_text: str) -> str:
    """Wrap every table in a horizontal-scroll container (no nested tables exist)."""
    return html_text.replace("<table>", '<div class="table-wrap"><table>').replace(
        "</table>", "</table></div>"
    )


def build_docs(
    repo_root: Path,
    vault: str | None = None,
    workspace: str | None = None,
    out_dir: Path | None = None,
) -> BuildReport:
    paths = resolve_paths(repo_root, vault=vault, workspace=workspace)
    missing = [str(p) for p in required_inputs(paths) if not p.exists()]
    if missing:
        raise MissingInputsError(missing)

    out = (
        Path(out_dir).resolve()
        if out_dir is not None
        else paths.repo_root / "website" / "static" / "docs"
    )
    out.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    stamp = (
        f"Built {datetime.now(timezone.utc).isoformat()} from vault "
        f"{html.escape(str(paths.vault_root))} — generated file, do not edit by hand."
    )

    for slug, title, source in PAGES:
        src_path = paths.repo_root / "website" / "docs-src" / source
        text = src_path.read_text(encoding="utf-8")
        text = _process_placeholders(text, source, paths, out, copied)
        body = _wrap_tables(render_markdown(text))
        page_html = (
            TEMPLATE.replace("__TITLE__", html.escape(title))
            .replace("__STYLES__", STYLES)
            .replace("__SIDEBAR__", _sidebar_html(slug))
            .replace("__BODY__", body)
            .replace("__PREVNEXT__", _prevnext_html(slug))
            .replace("__STAMP__", stamp)
        )
        (out / f"{slug}.html").write_text(page_html, encoding="utf-8")

    return BuildReport(
        pages=[slug for slug, _, _ in PAGES],
        assets=sorted(copied),
        out_dir=out,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Build the Kapan documentation pages under website/static/docs/."
    )
    parser.add_argument("--vault", help="Path to the Masters Thesis vault root")
    parser.add_argument(
        "--workspace", help="Path to the Agentic Simulation Thesis workspace"
    )
    parser.add_argument("--out", help="Output directory (default: website/static/docs)")
    args = parser.parse_args(argv)

    repo_root = Path(__file__).resolve().parents[1]
    try:
        report = build_docs(
            repo_root=repo_root,
            vault=args.vault,
            workspace=args.workspace,
            out_dir=Path(args.out) if args.out else None,
        )
    except MissingInputsError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(f"Wrote {len(report.pages)} pages to {report.out_dir}:")
    for slug in report.pages:
        print(f"  /docs/{'' if slug == 'index' else slug} ({slug}.html)")
    print(f"Copied {len(report.assets)} assets:")
    for asset in report.assets:
        print(f"  {asset}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
