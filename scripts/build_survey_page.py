"""Build the public survey page (website/static/survey.html) from its source.

Why a separate public page: the documentation site is generated locally and
never deployed (it mirrors the private thesis vault), but the questionnaire
has to be reachable online. This renders ``website/docs-src/survey.md`` with
the docs shell's mobile navigation (a Menu toggle and a dotted table of
contents that collapses on phones), matching the Learn-hub layout.

Usage::

    uv run python scripts/build_survey_page.py
"""

from __future__ import annotations

import html as html_lib
import re
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "website" / "docs-src" / "survey.md"
OUTPUT = ROOT / "website" / "static" / "survey.html"

CSS = """
:root { color-scheme: light;
  --paper:#ffffff; --panel:#ffffff; --ink:#1b1712; --ink-soft:#45403a;
  --muted:#5f5a52; --line:#e5e3dc; --line-2:#d4d0c6; --chip:#f5f5f2;
  --accent:#e11a6e; --accent-soft:#fbe9f1; --warn:#f0b429; --warn-soft:#fffaf0;
  --shadow-sm:0 1px 2px rgba(0,0,0,.05);
  --sans:ui-sans-serif,"Inter","Segoe UI Variable Text","Segoe UI",system-ui,-apple-system,"Helvetica Neue",Arial,sans-serif;
}
* { box-sizing:border-box; }
body { margin:0; font-family:var(--sans); font-size:16px; line-height:1.7; color:var(--ink);
       background:var(--paper); -webkit-font-smoothing:antialiased; }
a { color:var(--accent); text-decoration-color:transparent; text-underline-offset:3px; }
a:hover { text-decoration-color:var(--accent); }
header.top { display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:8px 14px;
  min-height:54px; padding:calc(8px + env(safe-area-inset-top)) 18px 8px;
  background:var(--panel); border-bottom:1px solid var(--line); position:sticky; top:0; z-index:5; }
header.top .brand { display:flex; align-items:center; gap:10px; font-weight:800; letter-spacing:.02em; }
header.top .brand .mark { width:10px; height:10px; border-radius:3px; flex:none;
  background:linear-gradient(135deg,var(--accent),var(--ink)); }
header.top nav { display:flex; gap:6px; }
header.top nav a { font-size:12px; font-weight:650; color:var(--ink-soft); text-decoration:none;
  border:1px solid var(--line-2); border-radius:999px; padding:6px 12px; background:var(--panel); white-space:nowrap; }
header.top nav a:hover { color:var(--ink); background:var(--chip); }
.docsNavToggle { display:none; font:inherit; font-size:12px; font-weight:700; color:var(--ink-soft);
  border:1px solid var(--line-2); border-radius:999px; background:var(--panel); padding:6px 14px; cursor:pointer; }
.layout { display:flex; align-items:stretch; justify-content:center; }
nav.toc { flex:0 0 250px; position:sticky; top:54px; align-self:flex-start; max-height:calc(100dvh - 54px);
  overflow-y:auto; scrollbar-width:thin; background:var(--panel); border-right:1px solid var(--line);
  padding:18px 10px 18px 18px; }
nav.toc ul { list-style:none; margin:0; padding:0; }
nav.toc li { margin:2px 0; }
nav.toc a { display:flex; align-items:center; gap:9px; padding:6px 10px; text-decoration:none;
  color:var(--ink-soft); border-radius:10px; font-size:14px; }
nav.toc a::before { content:""; width:8px; height:8px; border-radius:50%; background:var(--accent); opacity:.5; flex:none; }
nav.toc li:nth-child(5n+1) a::before { background:#f0b429; }
nav.toc li:nth-child(5n+2) a::before { background:#e11a6e; }
nav.toc li:nth-child(5n+3) a::before { background:#0e5aa8; }
nav.toc li:nth-child(5n+4) a::before { background:#1a8f4c; }
nav.toc li:nth-child(5n+5) a::before { background:#8e24aa; }
nav.toc a:hover, nav.toc a.active { background:var(--chip); color:var(--ink); }
nav.toc a.sub { font-size:13px; padding-left:20px; }
nav.toc a.sub::before { width:6px; height:6px; opacity:.35; }
main { flex:0 1 auto; min-width:0; width:min(48rem, 100%); margin:0 auto; padding:40px 28px 80px; overflow-wrap:anywhere; }
h1 { font-size:clamp(1.8rem,4vw,2.5rem); font-weight:800; line-height:1.15; margin:0 0 14px; }
h2 { font-size:1.4rem; font-weight:750; margin:40px 0 10px; scroll-margin-top:74px; }
h3 { font-size:1.1rem; font-weight:700; margin:26px 0 8px; scroll-margin-top:74px; }
p { margin:0 0 12px; }
blockquote { margin:18px 0; padding:12px 16px; border-left:4px solid var(--warn);
  background:var(--warn-soft); border-radius:0 10px 10px 0; color:var(--ink-soft); }
code { font-size:.88em; background:var(--chip); border:1px solid var(--line); border-radius:5px; padding:1px 5px; }
pre { background:var(--chip); border:1px solid var(--line); border-radius:10px; padding:14px 16px; overflow-x:auto; }
pre code { border:0; background:none; padding:0; }
.table-wrap { overflow-x:auto; border:1px solid var(--line); border-radius:14px; background:var(--panel);
  box-shadow:var(--shadow-sm); margin:14px 0; }
table { border-collapse:collapse; width:100%; font-size:14px; margin:0; }
th, td { padding:8px 12px; border-bottom:1px solid var(--line); text-align:left; vertical-align:top; }
th { background:var(--chip); font-weight:650; font-size:12.5px; }
tr:last-child td { border-bottom:0; }
ul, ol { padding-left:22px; }
li { margin:2px 0; }
hr { border:0; border-top:1px solid var(--line); margin:28px 0; }
footer.stamp { padding:14px 18px; border-top:1px solid var(--line); font-size:12.5px;
  color:var(--muted); background:var(--panel); }
@media (max-width:760px) {
  header.top { padding:calc(8px + env(safe-area-inset-top)) 12px 8px; }
  .docsNavToggle { display:inline-flex; align-items:center; min-height:44px; }
  header.top nav a { min-height:44px; display:inline-flex; align-items:center; }
  .layout { flex-direction:column; }
  nav.toc { position:static; width:100%; max-height:none; flex:none; border-right:0;
    border-bottom:1px solid var(--line); padding:8px 12px; display:none; }
  nav.toc.open { display:block; }
  nav.toc a { min-height:44px; padding:9px 12px; font-size:15px; border-radius:10px; }
  main { width:100%; padding:18px 16px calc(56px + env(safe-area-inset-bottom)); }
  h1 { font-size:1.6rem; }
  table { font-size:12.5px; }
  th, td { padding:7px 9px; }
  .table-wrap th:first-child, .table-wrap td:first-child { position:sticky; left:0; z-index:1; background:var(--panel); }
  .table-wrap th:first-child { background:var(--chip); }
}
"""


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _with_ids(body: str) -> tuple[str, list[tuple[int, str, str]]]:
    """Give h2/h3 elements ids and collect (level, id, text) for the menu."""
    entries: list[tuple[int, str, str]] = []

    def add(match: re.Match) -> str:
        level = int(match.group(1))
        text = re.sub(r"<[^>]+>", "", match.group(2)).strip()
        slug = _slug(text)
        entries.append((level, slug, text))
        return f'<h{level} id="{slug}">{match.group(2)}</h{level}>'

    return re.sub(r"<h([23])>(.*?)</h\1>", add, body, flags=re.S), entries


def _wrap_tables(body: str) -> str:
    # Wide attribute tables scroll inside their card on phones.
    return re.sub(r"(<table>.*?</table>)", r'<div class="table-wrap">\1</div>', body, flags=re.S)


def build() -> Path:
    source = SOURCE.read_text(encoding="utf-8")
    body = markdown.markdown(source, extensions=["tables", "fenced_code", "sane_lists"])
    body, entries = _with_ids(body)
    body = _wrap_tables(body)
    menu = "\n".join(
        f'      <li><a class="{"sub" if level == 3 else "top"}" href="#{slug}">'
        f"{html_lib.escape(text)}</a></li>"
        for level, slug, text in entries
    )
    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<link rel="icon" type="image/svg+xml" href="/static/favicon.svg">
<meta name="theme-color" content="#ffffff">
<title>Field survey &amp; questionnaire - Kapan Agents Based Modelling</title>
<style>{CSS}</style>
</head>
<body>
<header class="top">
  <span class="brand"><span class="mark" aria-hidden="true"></span>Kapan Agents Based Modelling</span>
  <button type="button" class="docsNavToggle" id="docsNavToggle" aria-expanded="false" aria-controls="surveyToc">Menu</button>
  <nav aria-label="Site"><a href="/">Simulation</a><a href="/docs">Documentation</a></nav>
</header>
<div class="layout">
  <nav class="toc" id="surveyToc" aria-label="On this page">
    <ul>
{menu}
    </ul>
  </nav>
  <main id="content">
{body}
  </main>
</div>
<footer class="stamp">Kapan Agents Based Modelling - M.Sc. Urban Planning thesis documentation. Every value is simulated or a stated prior unless named otherwise.</footer>
<script>
(function () {{
  var btn = document.getElementById("docsNavToggle");
  var bar = document.getElementById("surveyToc");
  if (!btn || !bar) return;
  function setOpen(open) {{
    bar.classList.toggle("open", open);
    btn.setAttribute("aria-expanded", String(open));
  }}
  btn.addEventListener("click", function () {{ setOpen(!bar.classList.contains("open")); }});
  document.addEventListener("keydown", function (e) {{
    if (e.key === "Escape" && bar.classList.contains("open")) {{ setOpen(false); btn.focus(); }}
  }});
  bar.addEventListener("click", function (e) {{ if (e.target.closest("a")) setOpen(false); }});
}})();
</script>
</body>
</html>
"""
    OUTPUT.write_text(page, encoding="utf-8")
    return OUTPUT


if __name__ == "__main__":
    path = build()
    print(f"wrote {path.relative_to(ROOT)} ({path.stat().st_size} bytes)")
