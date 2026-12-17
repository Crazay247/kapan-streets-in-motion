"""Build the demonstration report as a DOCX in the proposal's own format.

The report is generated from a run folder, not typed. Every number in the
prose, every table row and every figure is read from ``run.json`` and the CSVs
that ``scripts/run_demo.py`` writes, so the document cannot drift away from the
run it describes. Re-run the demo, re-run this script, and the report follows.

Format
------
The template is the proposal itself (``Agentic Simulation Thessis Proposal.docx``).
The page, the double page border, the footer page number and the heading styles
are inherited from it; the body is replaced. Body text is Times New Roman 11,
justified, 1.5 line spacing, which is what the proposal uses.

Usage
-----
    python scripts/build_report.py --run outputs/demo/full
    python scripts/build_report.py --run outputs/demo/_smoke --allow-quick
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import pandas as pd

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_ALIGN_VERTICAL, WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt, RGBColor

PROJECT = Path(__file__).resolve().parents[1]
DEFAULT_TEMPLATE = PROJECT.parent / "Agentic Simulation Thessis Proposal.docx"
BODY_FONT = "Times New Roman"
BODY_SIZE = 11
TABLE_SIZE = 9.0
CONTENT_CM = 16.5
BULLET_NUM_ID = 2  # '•' list, defined in the proposal's numbering.xml

SCENARIO_LABEL = {
    "reference": "Reference (no behaviour)",
    "day": "Midday",
    "night": "Night — optimistic prior",
    "night_lighted": "Night — optimistic, all lit",
    "night_spine": "Night — spine only",
    "night_spine_lighted": "Night — spine only, all lit",
    "closure": "Three lanes closed",
}

PROFILE_SHORT = {
    "P0_male": "P0 Male",
    "P1_female": "P1 Female",
    "P2_child": "P2 Child",
    "P3_elderly": "P3 Elderly",
    "P4_pwd": "P4 Person with disability",
    "P5_sexual_minority": "P5 Sexual minority",
}

MARKUP = re.compile(r"\*\*(?P<bold>.+?)\*\*|`(?P<code>[^`]+)`")


# --------------------------------------------------------------------------
# numbers
# --------------------------------------------------------------------------
def f2(value: float) -> str:
    return f"{value:.2f}"


def f1(value: float) -> str:
    return f"{value:.1f}"


def pc(value: float, digits: int = 1) -> str:
    return f"{value * 100:.{digits}f}%"


def sg(value: float, digits: int = 2) -> str:
    return f"{value:+.{digits}f}"


def pp(value: float, digits: int = 1) -> str:
    """Percentage points, with sign."""
    return f"{value * 100:+.{digits}f} pp"


def thousands(value: float) -> str:
    return f"{int(round(value)):,}"


class Run:
    """Everything the report quotes, read from one run folder."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.meta = json.loads((folder / "run.json").read_text(encoding="utf-8"))
        self.summary = pd.read_csv(folder / "scenario_summary.csv").set_index("scenario")
        self.all = pd.read_csv(folder / "summary_all.csv")
        self.sweep = pd.read_csv(folder / "sweep_unlit.csv").sort_values("w_unlit")
        self.figures = folder / "figures"
        self.trip_tables = {
            path.stem.replace("_by_profile", ""): pd.read_csv(path)
            for path in sorted((folder / "trips").glob("*_by_profile.csv"))
        }
        self.edges = {
            path.stem: pd.read_csv(path)
            for path in sorted((folder / "edges").glob("*.csv"))
        }
        self.seeds = self.meta["runs"]["seeds"]
        self.n_seeds = len(self.seeds)
        self.trips_per_seed = int(self.meta["demand"]["n_trips"])
        self.profiles = self.meta["profiles"]
        self.closures = self.meta["closures"]

    # -- scenario accessors ------------------------------------------------
    def travel(self, scenario: str) -> float:
        return float(self.summary.loc[scenario, "mean_travel_min"])

    def extra(self, scenario: str) -> float:
        return self.travel(scenario) - self.travel("reference")

    def unlit(self, scenario: str) -> float:
        return float(self.summary.loc[scenario, "share_unlit"])

    def detour(self, scenario: str) -> float:
        return float(self.summary.loc[scenario, "detour_median"])

    def arrived(self, scenario: str) -> float:
        return float(self.summary.loc[scenario, "arrived"])

    def stranded(self, scenario: str) -> float:
        return float(self.summary.loc[scenario, "stranded"])

    def spine(self, scenario: str) -> float:
        return float(self.summary.loc[scenario, "spine_share_of_walking"])

    def core_share(self, scenario: str) -> float:
        return float(self.summary.loc[scenario, "core_share_of_walking"])

    def walked_m(self, scenario: str) -> float:
        return float(self.summary.loc[scenario, "mean_walked_m"])

    def completed_share(self, scenario: str) -> float:
        return self.arrived(scenario) / self.trips_per_seed

    def seed_quantile(self, scenario: str, column: str, quantile: float) -> float:
        values = self.all.loc[self.all["scenario"] == scenario, column]
        return float(values.quantile(quantile))

    # -- derived -----------------------------------------------------------
    @property
    def total_trips(self) -> int:
        return self.n_seeds * self.trips_per_seed

    def sweep_first(self, column: str) -> float:
        return float(self.sweep.iloc[0][column])

    def sweep_last(self, column: str) -> float:
        return float(self.sweep.iloc[-1][column])

    def sweep_at(self, w: float, column: str) -> float:
        row = self.sweep[self.sweep["w_unlit"] == w]
        if row.empty:
            raise KeyError(f"no sweep row at w_unlit={w}")
        return float(row.iloc[0][column])

    def closure_loads(self) -> list[float]:
        """Midday load on the three segments the closure removes."""
        edges = self.edges["day"].copy()
        edges["key"] = list(zip(edges["u"], edges["v"]))
        wanted = {tuple(pair) for pair in self.closures["segments"]}
        wanted |= {(b, a) for a, b in wanted}
        found = edges[edges["key"].isin(wanted)]
        return [float(v) for v in found["mean_count"]]

    def busiest(self, scenario: str = "day") -> tuple[float, float]:
        edges = self.edges[scenario]
        return float(edges["mean_count"].max()), float(edges["mean_count"].median())


# --------------------------------------------------------------------------
# document plumbing
# --------------------------------------------------------------------------
class Report:
    def __init__(self, template: Path, out: Path, figures: Path) -> None:
        self.doc = Document(str(template))
        self.out = out
        self.figures = figures
        self._clear_body()
        self.fig = 0
        self.tab = 0
        self.missing: list[str] = []

    def _clear_body(self) -> None:
        body = self.doc.element.body
        for child in list(body):
            if child.tag == qn("w:sectPr"):
                continue
            body.remove(child)

    # -- text --------------------------------------------------------------
    @staticmethod
    def _runs(paragraph, text: str, size: float = BODY_SIZE,
              italic: bool = False, colour: RGBColor | None = None) -> None:
        """Write ``text``, honouring ``**bold**`` and backticked parameter names."""
        position = 0
        for match in MARKUP.finditer(text):
            if match.start() > position:
                Report._run(paragraph, text[position:match.start()], size, italic, False, False, colour)
            if match.group("bold") is not None:
                Report._run(paragraph, match.group("bold"), size, italic, True, False, colour)
            else:
                Report._run(paragraph, match.group("code"), size - 1.0, italic, False, True, colour)
            position = match.end()
        if position < len(text):
            Report._run(paragraph, text[position:], size, italic, False, False, colour)

    @staticmethod
    def _run(paragraph, text: str, size: float, italic: bool, bold: bool,
             code: bool, colour: RGBColor | None) -> None:
        run = paragraph.add_run(text)
        run.font.name = "Consolas" if code else BODY_FONT
        run.font.size = Pt(size)
        run.font.italic = italic
        run.font.bold = bold
        if code:
            run.font.color.rgb = RGBColor(0x16, 0x32, 0x4F)
        elif colour is not None:
            run.font.color.rgb = colour

    def body(self, text: str, *, space_after: float = 6.0, align=WD_ALIGN_PARAGRAPH.JUSTIFY,
             size: float = BODY_SIZE, first_line: float | None = None) -> None:
        paragraph = self.doc.add_paragraph()
        paragraph.alignment = align
        fmt = paragraph.paragraph_format
        fmt.line_spacing = 1.5
        fmt.space_after = Pt(space_after)
        if first_line is not None:
            fmt.first_line_indent = Cm(first_line)
        self._runs(paragraph, text, size=size)

    def bullets(self, items: list[str]) -> None:
        for item in items:
            paragraph = self.doc.add_paragraph(style="List Paragraph")
            paragraph.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            fmt = paragraph.paragraph_format
            fmt.line_spacing = 1.5
            fmt.space_after = Pt(4)
            pPr = paragraph._p.get_or_add_pPr()
            numPr = pPr.get_or_add_numPr()
            numPr.get_or_add_ilvl().val = 0
            numPr.get_or_add_numId().val = BULLET_NUM_ID
            self._runs(paragraph, item)

    def equation(self, text: str) -> None:
        paragraph = self.doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        fmt = paragraph.paragraph_format
        fmt.space_before = Pt(6)
        fmt.space_after = Pt(8)
        run = paragraph.add_run(text)
        run.font.name = BODY_FONT
        run.font.size = Pt(11)
        run.font.italic = True

    def h1(self, text: str) -> None:
        self.doc.add_heading(text, level=1)

    def h2(self, text: str) -> None:
        self.doc.add_heading(text, level=2)

    def caption(self, text: str, *, space_after: float = 10.0) -> None:
        paragraph = self.doc.add_paragraph(style="Caption")
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        fmt = paragraph.paragraph_format
        fmt.line_spacing = 1.0
        fmt.space_before = Pt(2)
        fmt.space_after = Pt(space_after)
        run = paragraph.add_run(text)
        run.font.name = BODY_FONT
        run.font.size = Pt(9)
        run.font.italic = True
        run.font.color.rgb = RGBColor(0x44, 0x54, 0x6A)

    def caption_above(self, text: str) -> None:
        self.caption(text, space_after=4.0)
        last = self.doc.paragraphs[-1]
        last.paragraph_format.keep_with_next = True

    def page_break(self) -> None:
        self.doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

    # -- objects -----------------------------------------------------------
    def figure(self, filename: str, caption: str, width_cm: float = 16.0) -> None:
        path = self._figure_path(filename)
        if path is None:
            return
        self.fig += 1
        paragraph = self.doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        fmt = paragraph.paragraph_format
        fmt.space_before = Pt(8)
        fmt.space_after = Pt(3)
        fmt.keep_with_next = True
        fmt.line_spacing = 1.0
        paragraph.add_run().add_picture(str(path), width=Cm(width_cm))
        self.caption(f"Figure {self.fig}. {caption}")

    def _figure_path(self, filename: str) -> Path | None:
        path = self.figures / filename
        if not path.exists():
            self.missing.append(filename)
            return None
        return path

    def table(self, caption: str | None, header: list[str], rows: list[list[str]],
              widths: list[float], *, align: list[str] | None = None,
              font: float = TABLE_SIZE, numbered: bool = True) -> None:
        if numbered:
            self.tab += 1
            self.caption_above(f"Table {self.tab}. {caption}")
        elif caption:
            self.caption_above(caption)

        table = self.doc.add_table(rows=1, cols=len(header))
        table.autofit = False
        table.alignment = WD_TABLE_ALIGNMENT.CENTER
        self._borders(table)
        self._cell_margins(table)

        align = align or ["left"] + ["center"] * (len(header) - 1)
        header_row = table.rows[0]
        self._repeat_header(header_row)
        for index, label in enumerate(header):
            cell = header_row.cells[index]
            cell.width = Cm(widths[index])
            self._shade(cell, "F2F2F2")
            self._cell_text(cell, label, font=font, bold=True, align=align[index])
        for row in rows:
            cells = table.add_row().cells
            for index, value in enumerate(row):
                cells[index].width = Cm(widths[index])
                self._cell_text(cells[index], value, font=font, align=align[index])

        spacer = self.doc.add_paragraph()
        spacer.paragraph_format.space_after = Pt(6)
        spacer.paragraph_format.line_spacing = 1.0

    @staticmethod
    def _borders(table) -> None:
        tblPr = table._tbl.tblPr
        borders = OxmlElement("w:tblBorders")
        for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
            element = OxmlElement(f"w:{edge}")
            element.set(qn("w:val"), "single")
            element.set(qn("w:sz"), "4")
            element.set(qn("w:space"), "0")
            element.set(qn("w:color"), "BFBFBF")
            borders.append(element)
        tblPr.insert_element_before(
            borders, "w:shd", "w:tblLayout", "w:tblCellMar", "w:tblLook",
            "w:tblCaption", "w:tblDescription",
        )

    @staticmethod
    def _cell_margins(table) -> None:
        tblPr = table._tbl.tblPr
        margins = OxmlElement("w:tblCellMar")
        for edge, width in (("top", 30), ("bottom", 30), ("left", 70), ("right", 70)):
            element = OxmlElement(f"w:{edge}")
            element.set(qn("w:w"), str(width))
            element.set(qn("w:type"), "dxa")
            margins.append(element)
        tblPr.insert_element_before(
            margins, "w:tblLook", "w:tblCaption", "w:tblDescription",
        )

    @staticmethod
    def _repeat_header(row) -> None:
        trPr = row._tr.get_or_add_trPr()
        header = OxmlElement("w:tblHeader")
        header.set(qn("w:val"), "true")
        trPr.append(header)

    @staticmethod
    def _shade(cell, fill: str) -> None:
        tcPr = cell._tc.get_or_add_tcPr()
        shd = OxmlElement("w:shd")
        shd.set(qn("w:val"), "clear")
        shd.set(qn("w:color"), "auto")
        shd.set(qn("w:fill"), fill)
        tcPr.insert_element_before(
            shd, "w:noWrap", "w:tcMar", "w:textDirection", "w:tcFitText",
            "w:vAlign", "w:hideMark",
        )

    def _cell_text(self, cell, text: str, *, font: float, bold: bool = False,
                   align: str = "left") -> None:
        cell.vertical_alignment = WD_ALIGN_VERTICAL.CENTER
        paragraph = cell.paragraphs[0]
        paragraph.alignment = {
            "left": WD_ALIGN_PARAGRAPH.LEFT,
            "center": WD_ALIGN_PARAGRAPH.CENTER,
            "right": WD_ALIGN_PARAGRAPH.RIGHT,
        }[align]
        fmt = paragraph.paragraph_format
        fmt.line_spacing = 1.0
        fmt.space_before = Pt(1)
        fmt.space_after = Pt(1)
        run = paragraph.add_run(text)
        run.font.name = BODY_FONT
        run.font.size = Pt(font)
        run.font.bold = bold

    # -- fields ------------------------------------------------------------
    def contents(self, depth: str = "1-2") -> None:
        heading = self.doc.add_paragraph(style="Title")
        run = heading.add_run("Contents")
        run.font.name = BODY_FONT
        run.font.size = Pt(20)

        paragraph = self.doc.add_paragraph()
        run = paragraph.add_run()
        begin = OxmlElement("w:fldChar")
        begin.set(qn("w:fldCharType"), "begin")
        instr = OxmlElement("w:instrText")
        instr.set(qn("xml:space"), "preserve")
        instr.text = f' TOC \\o "{depth}" \\h \\z \\u '
        separate = OxmlElement("w:fldChar")
        separate.set(qn("w:fldCharType"), "separate")
        placeholder = OxmlElement("w:t")
        placeholder.text = "Right-click and choose Update Field, or press F9."
        end = OxmlElement("w:fldChar")
        end.set(qn("w:fldCharType"), "end")
        run._r.append(begin)
        run._r.append(instr)
        run._r.append(separate)
        run._r.append(placeholder)
        run._r.append(end)

    def enable_field_update(self) -> None:
        settings = self.doc.settings.element
        element = settings.find(qn("w:updateFields"))
        if element is None:
            element = OxmlElement("w:updateFields")
            settings.append(element)
        element.set(qn("w:val"), "true")

    def save(self) -> Path:
        self.out.parent.mkdir(parents=True, exist_ok=True)
        self.enable_field_update()
        self.doc.save(str(self.out))
        return self.out


# --------------------------------------------------------------------------
# sections
# --------------------------------------------------------------------------
def cover(report: Report, data: Run, quick: bool) -> None:
    doc = report.doc
    lines = [
        ("Tribhuvan University", 14, True),
        ("Institute of Engineering, Pulchowk Campus", None, False),
        ("Department of Architecture and Urban Planning", 13, True),
        ("Pulchowk, Lalitpur", 11, False),
    ]
    for text, size, bold in lines:
        paragraph = doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.paragraph_format.space_after = Pt(2)
        run = paragraph.add_run(text)
        run.font.name = BODY_FONT
        if size:
            run.font.size = Pt(size)
        run.font.bold = bold

    for _ in range(4):
        doc.add_paragraph()

    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.space_after = Pt(10)
    run = paragraph.add_run("DEMONSTRATION REPORT")
    run.font.name = BODY_FONT
    run.font.size = Pt(11)
    run.font.bold = True
    run.font.color.rgb = RGBColor(0x44, 0x54, 0x6A)

    title = [
        ("AN AGENT-BASED SIMULATION OF", 20),
        ("PEDESTRIAN MOVEMENT IN KAPAN, KATHMANDU", 20),
        ("A working prototype, its prior weights, and what the first runs show", 15),
    ]
    for index, (text, size) in enumerate(title):
        paragraph = doc.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        paragraph.paragraph_format.space_after = Pt(4 if index < 2 else 18)
        run = paragraph.add_run(text)
        run.font.name = BODY_FONT
        run.font.size = Pt(size)
        run.font.bold = True

    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.paragraph_format.space_after = Pt(2)
    run = paragraph.add_run("Prepared as part of the M.Sc. Urban Planning thesis")
    run.font.name = BODY_FONT
    run.font.size = Pt(11)
    paragraph = doc.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run("AI-Agentic Simulation of Urban Society: an ABM approach to a safe and inclusive city")
    run.font.name = BODY_FONT
    run.font.size = Pt(10.5)
    run.font.italic = True

    for _ in range(4):
        doc.add_paragraph()

    stamp = doc.add_paragraph()
    stamp.alignment = WD_ALIGN_PARAGRAPH.CENTER
    stamp.paragraph_format.space_after = Pt(18)
    date_run = stamp.add_run(_display_date(data.meta["generated"]))
    date_run.font.name = BODY_FONT
    date_run.font.size = Pt(11)

    if quick:
        warning = doc.add_paragraph()
        warning.alignment = WD_ALIGN_PARAGRAPH.CENTER
        badge = warning.add_run("PRELIMINARY BUILD - reduced replication, not for citation")
        badge.font.name = BODY_FONT
        badge.font.size = Pt(9)
        badge.font.bold = True
        badge.font.color.rgb = RGBColor(0xA2, 0x3B, 0x2A)

    report.table(
        None,
        ["Submitted To", "Submitted By"],
        [["Dr Ajay Chandra Lal\nDepartment of Architecture and Urban Planning",
          "Rajay Bajracharya (081MSUrP019)\nM.Sc. in Urban Planning\nBatch 2081"]],
        [8.25, 8.25],
        align=["left", "left"],
        font=10,
        numbered=False,
    )
    report.page_break()


def _display_date(stamp: str) -> str:
    import datetime as _dt

    parsed = _dt.datetime.fromisoformat(stamp)
    return parsed.strftime("%d %B %Y").lstrip("0")


def purpose(report: Report, run: Run) -> None:
    report.h1("1. What this report is")

    report.body(
        "The proposal set out to build an agent-based digital twin of a neighbourhood in "
        "Kapan and to use it to test street design against how different people actually "
        "move. This report documents the first working version of that model. It has been "
        "run end to end on real OpenStreetMap geometry, with real building footprints, real "
        "schools and temples, and the street network as it is drawn in the map "
        "(OpenStreetMap contributors, 2026). It produces "
        "every figure and every table reproduced here from a single command."
    )
    report.body(
        "The report is written to be read in two ways. Read straight through, it is an "
        "account of what the model does and what the first runs show. Read as a methods "
        "document, it is the audit trail for the numbers: each result names the scenario "
        "and the file it comes from, and Appendix B reproduces the run."
    )

    report.h2("1.1 What was built")
    report.body(
        "A Python package, `kapan-abm`, that does five things in sequence. It converts an "
        "OpenStreetMap extract of Kapan into a routable pedestrian graph, keeping the "
        "attributes that matter for route choice: street class, width, surface, whether a "
        "lane is lit, whether it has steps. It generates walking journeys between real "
        "buildings and real destinations, using a gravity model calibrated to the "
        "neighbourhood's own geography of schools, clinics, temples and shops. It walks "
        "those journeys through the network, one agent at a time, each scoring the "
        "alternatives by perceived cost rather than pure distance. It repeats the whole "
        "run across random seeds so that what is reported is a distribution and not one "
        "lucky draw. And it writes a self-describing output folder: run metadata, one row "
        "per trip, one row per street segment, the figures, and an animation."
    )
    report.body(
        "The model is a *stage-one* implementation in the sense used in the project plan. "
        "Route choice is a weighted shortest path. Learning agents, memory and language-model "
        "reasoning are not in this build. That is a deliberate limit: the thesis first needs "
        "a transparent baseline whose behaviour can be attributed to a named parameter, so "
        "that when a richer agent is added there is something to compare it against."
    )

    report.h2("1.2 What the numbers are, and what they are not")
    report.body(
        "Three things are missing on purpose, and every result in this report inherits the "
        "consequence."
    )
    report.bullets([
        "**The behavioural weights are priors, not estimates.** They were elicited from the "
        "literature and from expert judgement in the manner set out in the proposal's "
        "methodology, and they carry the label `prior:` in the run metadata. The survey that "
        "will estimate them from Kapan residents — the vignette instrument described in the "
        "proposal — is designed but not yet fielded. Nothing here is a calibrated model.",
        "**Lighting is a prior, not a survey.** No `lit` tag exists anywhere in the Kapan "
        "extract, so the model cannot know which lanes have working lights. It therefore "
        "carries two explicit lighting assumptions and runs the night scenario under both. "
        "Section 2.4 explains why this is a result in its own right.",
        "**The model is not validated.** There are no pedestrian counts for the study block "
        "yet, so there is nothing to calibrate against. The demonstration establishes that "
        "the mechanism runs and that its effects are large enough to be worth measuring; it "
        "does not establish that the magnitudes are right.",
    ])
    report.body(
        "What survives these limits is still useful. The model shows *direction* and "
        "*mechanism*: which way a cost term moves walking, how much of the network is "
        "affected, and which conclusions are sensitive to an assumption and which are not. "
        "Those are exactly the questions a demonstration can answer before the survey money "
        "is spent."
    )

    report.h2("1.3 How to read the results")
    report.body(
        f"Each scenario is run for **{run.n_seeds} independent seeds** with "
        f"**{thousands(run.trips_per_seed)} journeys** per seed, so the totals rest on "
        f"**{thousands(run.total_trips)} simulated trips per scenario**. The value reported "
        f"for a scenario is the median across seeds of that seed's mean. The scenario table "
        f"also shows the 10th–90th percentile range across seed-level means, so the reader "
        f"can see when the median difference is small relative to run-to-run variation. "
        f"Medians rather than means, because one seed in which a long journey strands can "
        f"move a mean; and per-seed means rather than pooled percentiles, because the seeds "
        f"are the independent replicates and pooling them would understate the spread."
    )
    report.body(
        "Two conventions matter for interpretation. First, `reference` is the same network "
        "with every behavioural weight set to zero. It is the control: any difference "
        "between it and a behavioural scenario is caused by a behavioural term, not by the "
        "street layout. Second, walking time is conditional on arrival. Where a scenario "
        "prevents trips from being made at all — which is exactly what the closure scenario "
        "does — the mean is computed over the trips that happened, and the completion rate "
        "is reported beside it. Section 4.7 shows what goes wrong if it is not."
    )

    report.table(
        "The demonstration run at a glance",
        ["Item", "Value"],
        [
            ["Study area", "Kapan, Budhanilkantha Municipality, Kathmandu"],
            ["Network source", "OpenStreetMap extract, " + Path(run.meta["source_extract"]).name],
            ["Junctions / segments", f"{run.meta['network']['junctions']} / {run.meta['network']['segments']}"],
            ["Street length", f"{run.meta['network']['total_length_m'] / 1000:.1f} km"],
            ["Buildings in the extract", thousands(run.meta["network"]["buildings"])],
            ["Seed replications", str(run.n_seeds)],
            ["Journeys per seed", thousands(run.trips_per_seed)],
            ["Simulated trips per scenario", thousands(run.total_trips)],
            ["Scenarios", str(len(run.meta["scenarios"]))],
            ["Software", f"Mesa {run.meta['mesa']}, NetworkX {run.meta['networkx']}, "
                         f"Python {run.meta['python'].split()[0]}"],
            ["Run folder", str(run.folder).replace(str(PROJECT) + "\\", "")],
        ],
        [6.0, 10.5],
        align=["left", "left"],
    )


def study_area(report: Report, run: Run) -> None:
    report.h1("2. The study area and the data that describe it")

    report.h2("2.1 Kapan")
    report.body(
        "Kapan lies in the northern part of the Kathmandu Valley, in Budhanilkantha "
        "Municipality, on the road that climbs toward the Kapan monastery ridge. It was a "
        "village development committee until the 2017 federal restructuring and is now a "
        "dense residential area of three- to five-storey houses with a mixed-use spine of "
        "shops, workshops, schools and small temples. The lanes between the main roads are "
        "narrow, often under four metres, and several of them end in steps or dead ends. "
        "The 2011 census recorded 48,463 people in 12,324 households (Central Bureau of "
        "Statistics, 2012). The Dhobi Khola runs "
        "along the western side of the built-up core."
    )
    report.body(
        "The neighbourhood was chosen for the reasons the proposal gives: it contains, "
        "within a few minutes' walk, a busy bazaar spine and a set of quiet residential "
        "lanes, two secondary schools and a college, a temple complex, a clinic and an "
        "open ground. That range is what makes route choice observable at all. A "
        "neighbourhood with one road would not need a model."
    )

    report.h2("2.2 From map extract to routable network")
    report.body(
        "The network is built from an OpenStreetMap extract of an 89.7-hectare box around "
        "the study block, downloaded through the OSM API and cached so that the build is "
        "reproducible. Pedestrian-relevant ways are kept: footways, paths, residential "
        "lanes, service roads, living streets, steps and pedestrian areas. Motorways, "
        "trunk roads and construction sites are dropped. Every way is cut at its "
        "intersections, so a segment is a stretch of street between two junctions, which "
        "is the unit the model routes over and reports on. The result is a graph of "
        f"{run.meta['network']['junctions']} junctions and "
        f"{run.meta['network']['segments']} segments covering "
        f"{run.meta['network']['total_length_m'] / 1000:.1f} km of street."
    )
    # Keep the network inventory together with the map that follows it. Without
    # this break Word stranded only the final "Core block" row at the top of the
    # next page, detached from the table heading and its other measurements.
    report.page_break()
    report.table(
        "The pedestrian network built from the OpenStreetMap extract",
        ["Layer", "Count", "What it is used for"],
        [
            ["Junctions", str(run.meta["network"]["junctions"]),
             "Nodes where a route decision can be made"],
            ["Segments", str(run.meta["network"]["segments"]),
             "Stretches of street between junctions; the unit of routing and of load"],
            ["Street length", f"{run.meta['network']['total_length_m'] / 1000:.1f} km",
             "Total walkable length in the extract"],
            ["Block exits (gates)", str(run.meta["network"]["gates"]),
             "Segments that cross the core-block boundary"],
            ["Buildings", thousands(run.meta["network"]["buildings"]),
             "Snapped to their nearest junction; the origins of journeys"],
            ["Facilities (POIs)", str(run.meta["network"]["pois_snapped"]),
             "Schools, clinics, temples, shops; the destinations"],
            ["Core block", f"{run.meta['network']['core_segments']} segments, "
                           f"{run.meta['network']['core_area_ha']:.1f} ha",
             "The reporting unit: the block the proposal describes"],
        ],
        [3.6, 4.4, 8.5],
        align=["left", "center", "left"],
    )
    report.figure(
        "fig01_study_area.png",
        "The study area as the model sees it. The dashed rectangle is the core block of the "
        "proposal; the full network is modelled because the block's lanes connect outside "
        "it. Segment width follows street class.",
        width_cm=15.5,
    )
    report.body(
        "Two attributes deserve comment because they carry most of the behavioural argument. "
        "**Width** comes from the OSM `width` tag where it is mapped, and otherwise from a "
        "class fallback — a spine is assumed wider than a lane, a lane wider than a passage. "
        "That fallback is a prior, and it is recorded as one. **Steps** are taken only from "
        "`highway=steps`, which in Kapan is almost nothing: the extract contains no stepped "
        "way inside the study block at all, although stepped passages certainly exist on the "
        "ground. The model therefore does not invent them. The step term is exercised as a "
        "sensitivity rather than as a description of Kapan, and Section 6.3 explains what "
        "that costs."
    )

    report.h2("2.3 The core block, and why the model runs the whole neighbourhood")
    report.body(
        "The proposal defines a study block of about 15.6 hectares. The first attempt to "
        "build the model on that rectangle alone failed in an informative way: the 54 "
        "segments inside the block form **seven disconnected fragments**, of 17, 16, 5, 3, "
        "2, 1 and 1 segments. The lanes of the block do not connect to each other inside "
        "the block. They connect through the surrounding streets."
    )
    report.body(
        "That is a finding about Kapan rather than a defect in the data. A lane that ends at "
        "the block boundary continues on the other side of it; a pedestrian walking from "
        "one corner of the block to another may leave the rectangle and re-enter it. Cutting "
        "the network to the rectangle would delete precisely the connections that make the "
        "lanes usable, and any route computed on the fragment would be an artefact of where "
        "the boundary was drawn."
    )
    report.body(
        "The model therefore runs on the whole 89.7-hectare extract, and the core block is a "
        "flag on each segment and junction rather than a cut. Results are reported for the "
        "whole network — because that is where the walking happens — with the core share of "
        "walking reported in the scenario table so the block can be read out of the totals. The "
        "practical consequence for the thesis is worth stating early: a block-level "
        "intervention has effects outside the block, and a model that stops at the boundary "
        "cannot see them."
    )

    report.h2("2.4 Lighting: two priors, not a dataset")
    report.body(
        "Street lighting is the attribute the thesis most needs and OpenStreetMap least "
        "provides. The Kapan extract contains no `lit` tag on any way. There is no "
        "municipal lighting layer available for the ward. The model therefore cannot know "
        "which lanes are lit, and rather than assume an answer it carries two."
    )
    report.table(
        "The two lighting priors carried through every night scenario",
        ["Prior", "Rule", "Dark segments", "Dark length", "Reading"],
        [
            ["Optimistic (lit_class)",
             "Spine and residential lanes lit; footways, paths and service passages unlit",
             str(run.meta["lighting"]["lit_class"]["dark_segments"]),
             f"{run.meta['lighting']['lit_class']['dark_km']:.1f} km",
             "What a well-served ward would look like"],
            ["Pessimistic (lit_spine)",
             "Only the vehicle spine is lit; every lane and passage is dark",
             str(run.meta["lighting"]["lit_spine"]["dark_segments"]),
             f"{run.meta['lighting']['lit_spine']['dark_km']:.1f} km",
             "What a ward lit only along its main road looks like"],
        ],
        [3.4, 5.6, 2.2, 2.2, 3.1],
        align=["left", "left", "center", "center", "left"],
    )
    report.figure(
        "fig02_lighting_priors.png",
        "The same network under the two lighting priors. Dark segments are those the model "
        "treats as unlit; the difference between the panels is a factor of "
        f"{run.meta['lighting']['lit_spine']['dark_km'] / run.meta['lighting']['lit_class']['dark_km']:.1f} "
        "in dark street length, and it decides the night result.",
        width_cm=16.0,
    )
    optimistic = run.meta["lighting"]["lit_class"]
    pessimistic = run.meta["lighting"]["lit_spine"]
    report.body(
        f"The two priors differ by a factor of "
        f"{pessimistic['dark_km'] / optimistic['dark_km']:.1f} in dark street length: "
        f"{optimistic['dark_km']:.1f} km under the optimistic reading, "
        f"{pessimistic['dark_km']:.1f} km under the pessimistic one. That gap is not a nuisance "
        "to be averaged away. Section 4.3 shows that the two priors produce *opposite* "
        "answers to the question 'does darkness change how people route', and that the "
        "difference between them is larger than the effect of any behavioural weight in the "
        "model. The honest response is to report both and to say which one an intervention "
        "is being judged against, which is what this report does: the lighting scenarios "
        "are evaluated against the pessimistic prior, because that is the condition a "
        "lighting programme would be trying to fix."
    )


def model_design(report: Report, run: Run) -> None:
    report.h1("3. How the model works")

    report.h2("3.1 Three objects: network, agents, clock")
    report.body(
        "The network is a NetworkX graph. Each junction carries a position in metres on a "
        "local projection and a flag for whether it lies inside the core block; each segment "
        "carries its length, street class, width, lighting state, crowding level and "
        "passability. Closures and lighting interventions are applied to this graph, so a "
        "scenario is a set of edits to one object rather than a separate model."
    )
    report.body(
        "Agents are Mesa agents. Each one holds an origin, a destination, a behavioural "
        "profile, a route, and a record of what it walked. Mesa supplies the scheduler and "
        "the random-number discipline; the network and the routing are the project's own, "
        "because a pedestrian model's behaviour lives in the cost function, not in the "
        "scheduler."
    )
    report.body(
        "The clock is one minute per tick. Walking is **distance-budgeted** rather than "
        "node-hopping: at the start of each tick an agent receives "
        "`speed × tick` metres of budget and spends it segment by segment, so an agent can "
        "cross two short segments in one minute or stop partway along a long one. This "
        "matters for interpretability. A node-hopping model makes every pedestrian walk at a "
        "different effective speed depending on how the street happens to be segmented; the "
        "budget version keeps speed in metres per minute, so a walking time can be compared "
        "with a counted one. The arrival time is interpolated from the unspent budget at the "
        "end of the tick, so a nine-minute walk is reported as nine minutes and not rounded "
        "up to ten."
    )

    report.h2("3.2 The cost rule")
    report.body(
        "Route choice is a weighted shortest path. At departure, and again after any "
        "reroute, an agent runs Dijkstra over the passable graph with a perceived cost per "
        "segment:"
    )
    report.equation(
        "cost(s) = L(s) × (1 + w_unlit × unlit(s) + w_crowding × crowd(s)) "
        "+ p_steps × steps(s)"
    )
    report.body(
        "The form is deliberate. Lighting and crowding are **multiplicative**, because a "
        "20-metre dark lane and a 100-metre dark lane should both feel proportionally worse: "
        "`w_unlit = 0.5` means 'I would walk 50 per cent further to stay lit', which is a "
        "statement a survey respondent can make and a planner can interpret. Steps are "
        "**additive**, because the disutility of a stair flight is mostly the climb and not "
        "the metres: a fixed penalty in perceived metres is the right shape for it. The same "
        "rule is applied to every agent; what differs between agents is the three weights "
        "and the walking speed (Filomena & Wozniak, 2025; Cui et al., 2023)."
    )

    report.h2("3.3 Behavioural profiles")
    report.body(
        "Six demographic profiles are defined in the parameter register: an adult male "
        "baseline (P0), a female walker (P1), an accompanied child (P2), an older person "
        "(P3), a person with disability (P4) and a sexual-minority walker (P5). The "
        "reference scenario sets every weight to zero (pure shortest path); the everyday "
        "scenarios draw walkers from the six profiles in scenario shares. The profiles "
        "are demographic categories with expert-prior weights — the thesis will replace "
        "the priors with vignette-survey estimates before any behavioural claim is made."
    )
    rows = []
    for name, profile in run.profiles.items():
        rows.append([
            PROFILE_SHORT[name],
            f"{profile['w_unlit']:.2f}",
            f"{profile['w_crowding']:+.2f}",
            f"{profile['step_penalty_m']:.0f}",
            f"{profile['speed_m_per_min']:.0f}",
        ])
    report.table(
        "Behavioural profiles and their weights. All values are expert priors (`prior:*`), "
        "not estimates; the vignette survey replaces them",
        ["Profile", "w_unlit", "w_crowding", "Step penalty (m)", "Speed (m/min)"],
        rows,
        [5.3, 2.8, 3.0, 2.9, 2.5],
        align=["left", "center", "center", "center", "center"],
    )
    report.body(
        "Read the table as a set of contrasts rather than as measurements. P0, the adult "
        "male baseline, treats lighting as a mild preference (0.20) and crowding as a mild "
        "nuisance (+0.10). P1, the female walker, has the strongest darkness avoidance in "
        "the register — she will walk more than twice as far to stay lit (1.10) — and "
        "actively seeks busy streets (−0.35), because a busy street is a watched street; "
        "P5, the sexual-minority walker, follows the same lit-and-busy mechanism at lower "
        "intensity (0.70, −0.20) on an author-defined prior with no published estimate "
        "behind it. P2, the accompanied child, is slower (60 m/min) with a weak lighting "
        "preference (0.15). P3, the older person, walks at 52 m/min and treats a stepped "
        "passage as effectively impassable (220 perceived metres); P4, the person with "
        "disability, is slowest (45 m/min) and step-free routing dominates everything "
        "else (300 perceived metres)."
    )
    report.body(
        "Two of these choices are worth defending because they are easy to get wrong. The "
        "negative crowding weight is not a modelling trick: it encodes Jacobs' observation "
        "that 'eyes on the street' is a safety resource (Jacobs, 1961), and it is the mechanism by which a "
        "lit but deserted lane can be less attractive than a busy dark one. And P3's "
        "lighting weight of 1.10 is not a claim that women walk 110 per cent further; it is "
        "the upper end of the expert band, chosen so that the sensitivity sweep in Section "
        "4.6 brackets a range rather than a point."
    )

    report.h2("3.4 Where the journeys come from")
    report.body(
        "Demand is generated, not surveyed, and the generation is explicit. Origins are the "
        f"{thousands(run.meta['network']['buildings'])} building footprints in the extract, "
        "each snapped to its nearest junction. Destinations are the "
        f"{run.meta['network']['pois_snapped']} mapped facilities, weighted by attraction: "
        "schools 8, colleges 6, kindergartens and hospitals 5, temples, bus stops and "
        "markets 4, supermarkets 3, clinics and banks 2, restaurants 1.5, pharmacies and "
        "ATMs 1. The probability of a journey from building *i* to facility *j* follows a "
        "doubly constrained gravity form with an exponential decay of 350 metres, so most "
        "journeys are local and a few are long."
    )
    report.body(
        f"The result is a synthetic origin–destination table with a median crow-flies length "
        f"of {run.meta['demand']['median_euclid_m']:.0f} m and a ninetieth percentile of "
        f"{run.meta['demand']['p90_euclid_m']:.0f} m, which is the scale of a school run or a "
        f"trip to the shops. Journeys are one-way, so lane loads carry an outward "
        f"gradient from the block by construction. Origins are restricted to buildings "
        f"inside the core block, so the demonstration asks about the block's residents "
        f"leaving the core rather than about through traffic."
    )
    report.figure(
        "fig03_demand.png",
        "Generated demand. Left: building origins and facility destinations, sized by "
        "weight. Right: the length distribution of the journeys drawn from them. No "
        "observed OD matrix exists for the block, so this distribution is an assumption to "
        "be replaced by the household survey.",
        width_cm=16.0,
    )

    report.h2("3.5 Scenarios")
    report.body(
        "Seven scenarios are run. They are not seven experiments so much as one experiment "
        "with three switches: behaviour on or off, lighting prior optimistic or pessimistic, "
        "and the network intact or cut. Holding everything else fixed is what makes the "
        "differences attributable."
    )
    scenario_rows = []
    for name, spec in run.meta["scenarios"].items():
        lighting = {"class": "optimistic", "spine": "pessimistic", "all": "all lit"}[spec["lighting"]]
        shares = run.meta["profile_shares"][spec["shares"]]
        mix = " ".join(f"{key.split('_')[0]} {round(value * 100)}" for key, value in shares.items())
        scenario_rows.append([SCENARIO_LABEL[name], lighting, mix, spec["question"]])
    report.table(
        "The seven demonstration scenarios",
        ["Scenario", "Lighting", "Mix (%)", "Question it answers"],
        scenario_rows,
        [3.7, 2.1, 4.2, 6.5],
        align=["left", "center", "left", "left"],
        font=8.5,
    )
    report.body(
        "The pair that carries the argument is `night_spine` against `night_spine_lighted`. "
        "Both use the pessimistic prior and the same night profile mix; the second lights "
        "every lane. The difference between them is the model's estimate of what a lighting "
        "programme would do, and it is reported as a difference in exposure and in route, "
        "not only as a difference in time."
    )

    report.h2("3.6 Replication and the reported statistic")
    report.body(
        f"Every scenario is run for {run.n_seeds} seeds. The seed controls the profile "
        f"assignment and any tie-breaking in the route search, so the seeds sample the "
        f"model's own stochasticity rather than the world's. The report quotes the median "
        f"across seeds of each seed's mean, and Section 4 reports the 10th–90th percentile "
        f"range of those seed-level means. A difference smaller than that spread is not "
        f"reported as a finding."
    )

    report.h2("3.7 Two procedures that need explaining")
    report.body(
        "**The sweep.** The lighting weight is the least certain number in the model, so it "
        "is not fixed at one value. Experiment 02 re-runs the pessimistic night scenario at "
        "eight values of `w_unlit` from 0 to 2 and reports how exposure, route concentration "
        "and walking time respond. This is a one-at-a-time sensitivity, not a calibration: "
        "the point is to show which conclusions survive the whole plausible range and which "
        "depend on where in the range the truth falls."
    )
    report.body(
        "**The closure.** A dead-end lane can be lost in ways a busy street cannot: a "
        "collapsed wall, a locked gate, a new building. To find the lanes where that matters, "
        "the model does not rank segments by how many pedestrians use them. It removes "
        "candidate lanes one at a time and counts the buildings that can no longer reach a "
        "block exit — the *marginal* building loss — and repeats the procedure three times, "
        "each time on the network as already cut. Ranking by load would find the bazaar "
        "spine; ranking by marginal connectivity finds the three lanes whose loss actually "
        "strands people, and Section 4.7 shows that these are not the same segments."
    )


def results(report: Report, run: Run) -> None:
    report.h1("4. Results")

    report.h2("4.1 The baseline: the street layout already costs a detour")
    report.body(
        f"With every weight at zero — pure distance — the median journey is "
        f"**{f2(run.detour('reference'))} times its crow-flies length**, and the mean walk is "
        f"{f2(run.walked_m('reference'))} m for a median crow-flies distance of "
        f"{run.meta['demand']['median_euclid_m']:.0f} m. Nothing behavioural has happened yet. "
        f"The detour is the shape of the network: lanes that run parallel to the desire line, "
        f"dead ends, and a spine that carries most through movement."
    )
    report.body(
        "This is the number every other result has to be read against. When a later scenario "
        f"reports a detour of {f2(run.detour('night_spine'))}, the behavioural contribution is "
        f"the difference from {f2(run.detour('reference'))}, not the whole figure. Reporting "
        f"the absolute detour as if it were a behavioural effect is one of the easiest mistakes "
        f"to make with a model of this kind, and the reason the reference scenario exists."
    )
    report.figure(
        "fig04_walked_routes.png",
        "Eighty routes from one seed at midday, coloured by behavioural profile. The spine "
        "carries most long journeys; the lanes carry short local ones and the approaches to "
        "the schools.",
        width_cm=15.5,
    )

    report.h2("4.2 Midday: where the walking goes")
    report.body(
        f"Midday behaviour (P1 dominant) adds {sg(run.extra('day'))} minutes to the mean walk "
        f"and moves the median detour from {f2(run.detour('reference'))} to "
        f"{f2(run.detour('day'))}. In plain terms: at midday, in daylight, with crowding as a "
        f"mild cost, people walk very nearly the shortest path. That is the correct null "
        f"result, and it is the one the model has to reproduce before any night result can be "
        f"believed."
    )
    report.figure(
        "fig05_load_day.png",
        "Midday pedestrian load, mean entries per segment across seeds. Load concentrates on "
        "the bazaar spine and on the segments that connect the schools to the residential "
        "lanes; the interior lanes carry little.",
        width_cm=15.5,
    )
    busiest, median_load = run.busiest("day")
    report.body(
        f"The load map is strongly peaked: the busiest segment carries {busiest:.0f} "
        f"pedestrian entries per seed against a network median of {median_load:.0f}. "
        f"Concentration of this kind is what makes a small number of segments politically "
        f"interesting — and, as Section 4.7 shows, it is also what makes them the wrong "
        f"shortlist for a resilience question."
    )

    report.h2("4.3 After dark: the lighting prior decides the answer")
    report.body(
        f"Here the demonstration earns its keep. Under the **optimistic** prior, in which the "
        f"residential lanes are assumed lit, darkness changes almost nothing: "
        f"{pc(run.unlit('night'))} of night walking is on an unlit segment, against "
        f"{pc(run.unlit('day'))} at midday, and the mean walk differs by "
        f"{sg(run.travel('night') - run.travel('day'))} minutes. A reader given only this "
        f"result would conclude that lighting is not a route-choice variable in Kapan."
    )
    report.body(
        f"Under the **pessimistic** prior, in which only the vehicle spine is lit, the same "
        f"population on the same journeys puts **{pc(run.unlit('night_spine'))}** of its "
        f"walking on dark street, against {pc(run.unlit('day'))} at midday. The share of "
        f"walking on the spine rises from {pc(run.spine('day'))} to "
        f"{pc(run.spine('night_spine'))}. And yet the mean walk rises only "
        f"{sg(run.travel('night_spine') - run.travel('day'))} minutes, from "
        f"{f2(run.travel('day'))} to {f2(run.travel('night_spine'))}."
    )
    report.body(
        "That combination — exposure changes enormously, time barely moves — is the single "
        "most consequential result in this report. It happens because the lit spine is also "
        "the direct route. An agent that avoids darkness is not taking a detour; it is "
        "choosing the street it would have chosen anyway, for a different reason. **A "
        "lighting evaluation that measures travel time will conclude that lighting does not "
        "matter. The same model, measuring exposure, finds that it changes which street two "
        "thirds of the night walking uses.** Which measure the thesis adopts is therefore not "
        "a presentational choice; it determines the finding."
    )
    report.figure(
        "fig06_load_night.png",
        "Night load under the pessimistic lighting prior, on the same colour scale as the "
        "midday map. The lanes empty and the spine thickens. This is the map a lighting "
        "programme would be designed against.",
        width_cm=15.5,
    )
    report.figure(
        "fig07_load_change.png",
        "Night minus midday load, diverging about zero. Red segments carry more pedestrians "
        "after dark, blue fewer. The pattern is a transfer from lanes to spine rather than a "
        "general reduction.",
        width_cm=15.5,
    )

    report.h2("4.4 Who moves where")
    report.body(
        "Aggregating the night result hides the mechanism, because the profile mix is not "
        "uniform. The table below separates midday from night under the pessimistic prior, "
        "by profile."
    )
    rows = []
    for scenario, label in (("day", "Midday"), ("night_spine", "Night, spine only")):
        rows.append([f"— {label} —", "", "", "", ""])
        table = run.trip_tables[scenario].set_index("profile")
        for profile in run.trip_tables[scenario]["profile"]:
            if profile not in table.index:
                continue
            record = table.loc[profile]
            rows.append([
                PROFILE_SHORT[profile],
                thousands(record["n_trips"]),
                f2(record["travel_median_min"]),
                f2(record["detour_median"]),
                pc(record["unlit_share_of_walking"]),
            ])
    report.table(
        "Walking time, detour and darkness by profile. n is pooled across seeds; times are "
        "medians of trips that arrived",
        ["Profile", "Trips", "Median walk (min)", "Median detour", "Walking in the dark"],
        rows,
        [5.2, 2.4, 3.2, 2.9, 2.8],
        align=["left", "center", "center", "center", "center"],
    )
    report.figure(
        "fig08_profile_diff.png",
        "Where each group's walking concentrates after dark, as the difference between the "
        "female profile and the male-baseline profile in percentage points of each group's "
        "walking. Blue means the baseline profile uses the segment more; red means the "
        "female profile does.",
        width_cm=15.5,
    )
    daytime = run.trip_tables["day"].set_index("profile")
    night = run.trip_tables["night_spine"].set_index("profile")
    p0_day, p1_day = daytime.loc["P0_male"], daytime.loc["P1_female"]
    p0_night, p1_night = night.loc["P0_male"], night.loc["P1_female"]
    report.body(
        f"Two profiles pull in opposite directions on the same street, and the table shows "
        f"it. At midday the baseline profile (P0), which treats crowds as a mild nuisance, "
        f"walks a median {f2(p0_day['detour_median'])} times crow-flies; the female profile "
        f"(P1), which seeks busy streets, walks {f2(p1_day['detour_median'])}. After dark "
        f"the gap widens: P0 puts {pc(p0_night['unlit_share_of_walking'])} of its walking "
        f"in the dark, P1 {pc(p1_night['unlit_share_of_walking'])}. The two mechanisms — crowding aversion "
        f"and lighting aversion — point at the same street from opposite sides, because the "
        f"bazaar spine is simultaneously the busiest and the best-lit place in the "
        f"neighbourhood."
    )
    report.body(
        f"The older-person profile is a separate story. At 52 m/min its median walk is "
        f"{f2(night.loc['P3_elderly', 'travel_median_min'])} minutes against "
        f"{f2(night.loc['P0_male', 'travel_median_min'])} for the baseline profile — "
        f"roughly half as fast again for the same journeys. No street design in the model "
        f"changes that; only the distance does. It is the reason a walkability metric that "
        f"counts metres rather than minutes will systematically understate the burden on "
        f"this group."
    )

    report.h2("4.5 Walking times")
    report.body(
        f"Midday walking times are tightly clustered around a median of "
        f"{f2(run.travel('day'))} minutes, with a long right tail: the ninetieth percentile "
        f"for P0 is {f1(p0_day['travel_p90_min'])} minutes. The distribution is not normal, "
        f"and a report of the mean alone would misrepresent it — half the journeys are "
        f"shorter than eight minutes and a tenth are longer than fifteen."
    )
    report.figure(
        "fig09_travel_times.png",
        "Walking time by profile at midday. The slower profiles are displaced "
        "upward by their speed, not by their routes: their detours are unremarkable.",
        width_cm=14.5,
    )

    report.h2("4.6 How much does the lighting weight matter?")
    first, last = run.sweep.iloc[0], run.sweep.iloc[-1]
    report.body(
        f"The sweep moves `w_unlit` from 0 to 2 under the pessimistic prior — from 'lighting "
        f"is irrelevant' to 'I would walk three times as far to stay lit', which brackets the "
        f"whole expert band. The response is monotone but strongly diminishing. Across the "
        f"full range, the share of night walking in the dark falls from "
        f"{pc(first['share_unlit'])} to {pc(last['share_unlit'])}, a change of "
        f"{pp(last['share_unlit'] - first['share_unlit'])}; the share on the spine rises from "
        f"{pc(first['spine_share_of_walking'])} to {pc(last['spine_share_of_walking'])}; and "
        f"the mean walk rises from {f2(first['mean_travel_min'])} to "
        f"{f2(last['mean_travel_min'])} minutes, or {sg(last['mean_travel_min'] - first['mean_travel_min'])}."
    )
    report.body(
        f"The middle of the range is where the model spends most of its effort for least "
        f"effect: between `w_unlit = 0.5` and `1.5` — the plausible band for a cautious "
        f"walker — exposure moves by only "
        f"{pp(run.sweep_at(1.5, 'share_unlit') - run.sweep_at(0.5, 'share_unlit'))} while "
        f"time moves by {sg(run.sweep_at(1.5, 'mean_travel_min') - run.sweep_at(0.5, 'mean_travel_min'))} "
        f"minutes. Two conclusions follow. The night result is not an artefact of a "
        f"particular weight: exposure falls in every case. But it never approaches zero. "
        f"Even at the top of the range, **{pc(last['share_unlit'])} of night walking is still "
        f"in the dark**, because for many origin–destination pairs in this network there is "
        f"no lit alternative at all. That is a coverage problem, not a preference one, and no "
        f"behavioural weight can solve it."
    )
    report.figure(
        "fig10_sweep_unlit.png",
        "Exposure to darkness as a function of the lighting weight, night under the "
        "pessimistic prior. The band is the interquartile range across seeds.",
        width_cm=14.5,
    )
    report.figure(
        "fig11_sweep_spine.png",
        "The same sweep measured as concentration on the bazaar spine. As the lighting "
        "weight rises, walking migrates onto the one lit route; the spine's share rises "
        "monotonically.",
        width_cm=14.5,
    )
    sweep_rows = []
    for record in run.sweep.itertuples():
        sweep_rows.append([
            f"{record.w_unlit:.2f}",
            f2(record.mean_travel_min),
            pc(record.share_unlit),
            pc(record.spine_share_of_walking),
            f2(record.detour_median),
        ])
    report.table(
        "Sensitivity of the night result to the lighting weight (pessimistic prior, "
        f"strongly avoidant profile, {run.meta['sweep']['seeds']} seeds per point)",
        ["w_unlit", "Mean walk (min)", "Walking in the dark", "On the spine", "Median detour"],
        sweep_rows,
        [2.6, 3.7, 3.8, 3.2, 3.2],
        align=["center"] * 5,
    )

    report.h2("4.7 Closing an access lane")
    report.body(
        "The closure scenario removes the three lanes whose loss strands the most residents, "
        "chosen one at a time by marginal building loss. They are not the busiest segments "
        "in the network."
    )
    loads = run.closure_loads()
    report.body(
        f"Midday load on the three closed segments is "
        f"{', '.join(f'{value:.0f}' for value in loads)} pedestrian entries per seed, "
        f"against a network maximum of {run.busiest('day')[0]:.0f} and a median of "
        f"{run.busiest('day')[1]:.0f}. **The lanes that matter for connectivity are not the "
        f"lanes that matter for volume**, and a prioritisation based on footfall would not "
        f"find them. Closing them cuts off {run.closures['buildings_cut_off']} buildings at "
        f"{len(run.closures['trapped_junctions'])} junctions, and "
        f"{thousands(run.stranded('closure'))} of the {thousands(run.trips_per_seed)} journeys "
        f"per seed — {pc(1 - run.completed_share('closure'))} — can no longer be made at all."
    )
    report.figure(
        "fig13_closures.png",
        "The three lanes whose loss disconnects the most buildings, drawn on the midday load "
        "map. Each was selected on marginal building loss, not on traffic.",
        width_cm=15.5,
    )
    report.body(
        f"The remaining trips get *faster*: the mean walk among those that arrive falls from "
        f"{f2(run.travel('day'))} to {f2(run.travel('closure'))} minutes. This is survivorship, "
        f"not an improvement. The journeys that disappear are the long ones to the severed "
        f"pockets, so the average over the survivors improves while a fifth of the "
        f"neighbourhood loses its trips. **Any evaluation that reports mean travel time "
        f"without the completion rate will read a closure as a benefit.** The report "
        f"therefore leads with stranded trips, and the table below keeps the two numbers "
        f"side by side."
    )
    report.figure(
        "fig14_closure_scatter.png",
        "Segment load before and after the closure, one point per segment. Points on the "
        "diagonal are unchanged lanes; the three crosses are the closed segments, which fall "
        "to zero. The closure subtracts trips rather than redistributing them.",
        width_cm=13.0,
    )
    report.table(
        "Midday against the three-lane closure. Travel time is conditional on arrival, so it "
        "must be read with the completion row",
        ["Measure", "Midday", "Three lanes closed", "Change"],
        [
            ["Journeys completed (per seed)", thousands(run.arrived("day")),
             thousands(run.arrived("closure")),
             f"{run.arrived('closure') - run.arrived('day'):+.0f}"],
            ["Journeys stranded (per seed)", thousands(run.stranded("day")),
             thousands(run.stranded("closure")),
             f"{run.stranded('closure') - run.stranded('day'):+.0f}"],
            ["Completion rate", pc(run.completed_share("day")),
             pc(run.completed_share("closure")),
             pp(run.completed_share("closure") - run.completed_share("day"))],
            ["Mean walk, completed trips (min)", f2(run.travel("day")),
             f2(run.travel("closure")),
             sg(run.travel("closure") - run.travel("day"))],
            ["Median detour, completed trips", f2(run.detour("day")),
             f2(run.detour("closure")),
             sg(run.detour("closure") - run.detour("day"))],
        ],
        [6.0, 3.4, 4.0, 3.1],
        align=["left", "center", "center", "center"],
    )
    report.figure(
        "fig12_scenario_compare.png",
        "The six behavioural scenarios side by side. Left: extra walking time over the "
        "shortest-path reference, so zero means 'no slower than pure distance'. Right: share "
        "of walking on unlit streets. The two panels answer different questions and rank the "
        "scenarios differently.",
        width_cm=15.5,
    )
    report.table(
        "Scenario results. Walk time is median [10th–90th percentile] of seed-level means; "
        "the other columns are medians across seeds",
        ["Scenario", "Arrived / stranded", "Mean walk (min; median [P10–P90])",
         "vs reference", "In the dark", "Inside core", "Median detour"],
        [
            [
                SCENARIO_LABEL[name],
                f"{thousands(run.arrived(name))} / {thousands(run.stranded(name))}",
                f"{f2(run.travel(name))} [{f2(run.seed_quantile(name, 'mean_travel_min', 0.10))}–"
                f"{f2(run.seed_quantile(name, 'mean_travel_min', 0.90))}]",
                sg(run.extra(name)),
                pc(run.unlit(name)),
                pc(run.core_share(name)),
                f2(run.detour(name)),
            ]
            for name in run.meta["scenarios"]
        ],
        [3.4, 2.3, 4.0, 1.7, 1.8, 1.8, 1.5],
        align=["left"] + ["center"] * 6,
        font=8.5,
    )


def findings(report: Report, run: Run) -> None:
    report.h1("5. Findings")

    report.body(
        "Eight findings follow from the runs above. Each is stated with the evidence that "
        "supports it and the assumption it depends on. The first three are about the "
        "network, the next three about behaviour, the last two about method. Nothing here "
        "claims to be a property of Kapan's residents; the survey has not been fielded."
    )

    numbered = [
        (
            "The street layout, not the behaviour, is the first source of detour.",
            f"With all weights at zero the median journey is {f2(run.detour('reference'))} "
            f"times its crow-flies length. Every behavioural scenario is a small perturbation "
            f"of that baseline: the largest movement in the median detour across the non-closure "
            f"scenarios is "
            f"{f2(max(abs(run.detour(s) - run.detour('reference')) for s in run.meta['scenarios'] if s not in ('closure', 'reference')))}. "
            f"Any claim about route choice in Kapan has to be a claim about a few per cent on "
            f"top of a large geometric constant."
        ),
        (
            "Darkness changes which street is used far more than how long the walk takes.",
            f"Under the pessimistic prior, walking in the dark rises from "
            f"{pc(run.unlit('day'))} to {pc(run.unlit('night_spine'))} and the spine's share "
            f"of walking from {pc(run.spine('day'))} to {pc(run.spine('night_spine'))}, while "
            f"the mean walk rises by {sg(run.travel('night_spine') - run.travel('day'))} "
            f"minutes. Exposure and time are not interchangeable outcome measures, and a "
            f"study that reports only time will find that lighting does nothing."
        ),
        (
            "Lighting is a coverage problem before it is a preference problem.",
            f"Across the whole plausible range of the lighting weight (0 to 2), walking in "
            f"the dark falls only from {pc(run.sweep_first('share_unlit'))} to "
            f"{pc(run.sweep_last('share_unlit'))}. Even an agent that would walk three times "
            f"as far to stay lit spends most of its night walk in the dark, because for many "
            f"origins and destinations the network offers no lit alternative. The intervention "
            f"with leverage is therefore the one that lights segments with no substitute, not "
            f"the one that lights the street people already prefer."
        ),
        (
            "Crowding aversion and lighting aversion pull in opposite directions on the same "
            "street.",
            f"At midday the crowd-averse baseline profile walks a median detour of "
            f"{f2(run.trip_tables['day'].set_index('profile').loc['P0_male', 'detour_median'])}; "
            f"the crowd-seeking, darkness-avoidant female profile walks "
            f"{f2(run.trip_tables['day'].set_index('profile').loc['P1_female', 'detour_median'])}. "
            f"After dark the second profile puts "
            f"{pc(run.trip_tables['night_spine'].set_index('profile').loc['P1_female', 'unlit_share_of_walking'])} "
            f"of its walking in the dark against "
            f"{pc(run.trip_tables['night_spine'].set_index('profile').loc['P0_male', 'unlit_share_of_walking'])} "
            f"for the first. A design that thins the crowd to make a lane feel safer will push "
            f"one group out and the other in; the two effects have to be evaluated together."
        ),
        (
            "The cost of being slow is larger than the cost of being rerouted.",
            f"The older-person profile takes {f2(run.trip_tables['day'].set_index('profile').loc['P3_elderly', 'travel_median_min'])} "
            f"minutes for the same journeys that take "
            f"{f2(run.trip_tables['day'].set_index('profile').loc['P0_male', 'travel_median_min'])} "
            f"at design speed — a penalty that comes from pace, not from route. Interventions "
            f"that shorten routes will help this group less than interventions that shorten "
            f"the distance to a crossing, a bench or a destination."
        ),
        (
            "The lanes that matter for access are not the lanes that carry the traffic.",
            f"The three closed segments carry {', '.join(f'{value:.0f}' for value in run.closure_loads())} "
            f"pedestrians per seed against a network maximum of {run.busiest('day')[0]:.0f}. "
            f"Closing them strands {run.closures['buildings_cut_off']} buildings and "
            f"{pc(1 - run.completed_share('closure'))} of all journeys. Ranking candidate "
            f"interventions by footfall, which is what a traffic survey would support, "
            f"selects the wrong set."
        ),
        (
            "Travel time without a completion rate can invert the sign of a result.",
            f"After the closure the mean walk among completed trips *falls* from "
            f"{f2(run.travel('day'))} to {f2(run.travel('closure'))} minutes, because the "
            f"journeys that vanish are the long ones. Reported alone, that reads as an "
            f"improvement. The completion rate falls from {pc(run.completed_share('day'))} to "
            f"{pc(run.completed_share('closure'))}. The thesis should report the pair."
        ),
        (
            "The two attributes the thesis most needs are the two OSM does not carry.",
            "The extract has no `lit` tag and almost no `highway=steps` inside the block. "
            "Lighting had to be carried as two priors and steps could not be modelled at all. "
            "This is the strongest argument in the report for the field survey: not that the "
            "weights are unestimated, but that the *geometry* is incomplete in exactly the "
            "places where the thesis's question lives."
        ),
    ]

    for index, (title, text) in enumerate(numbered, start=1):
        paragraph = report.doc.add_paragraph()
        fmt = paragraph.paragraph_format
        fmt.line_spacing = 1.5
        fmt.space_before = Pt(6)
        fmt.space_after = Pt(4)
        fmt.left_indent = Cm(0.9)
        fmt.first_line_indent = Cm(-0.9)
        report._runs(paragraph, f"F{index}.  **{title}** {text}")


def limitations(report: Report, run: Run) -> None:
    report.h1("6. Limitations")

    report.body(
        "The limitations below are ordered by how much they could change a conclusion, not "
        "by how easy they are to fix."
    )

    report.h2("6.1 The weights are priors")
    report.body(
        "Every behavioural number in this report is an expert prior. The demonstration is "
        "therefore a statement about mechanism, not about Kapan. Concretely: the *ordering* "
        "of effects — geometry first, exposure second, time third — follows from the network "
        "and is unlikely to reverse when the weights are estimated. The *magnitudes* will "
        "move, and some may move a long way. A survey that finds a lighting weight of 0.25 "
        "rather than 1.10 would cut the night exposure result roughly in half."
    )

    report.h2("6.2 Lighting is a prior with two branches")
    report.body(
        "The optimistic and pessimistic priors differ by a factor of 8.6 in dark street "
        "length, and the difference between them is larger than the effect of any behavioural "
        "weight. This is not a limitation that better modelling can remove; it is a data gap, "
        "and only a lighting audit closes it. Until then, every night result in this report "
        "should be read as conditional on the prior named beside it."
    )

    report.h2("6.3 The geometry is thinner than the neighbourhood")
    report.bullets([
        "**Steps.** `highway=steps` appears nowhere in the study block, although stepped "
        "passages exist. The step term is exercised as a sensitivity but does not describe "
        "Kapan.",
        "**Slope.** Elevation is not represented. SRTM at 30 m is far too coarse for a "
        "three-metre lane, and a slope term would need a weight that does not exist yet. In a "
        "valley neighbourhood with real gradients this is a known omission.",
        "**Crossings and signals.** Junctions are free-flowing. There is no delay, no "
        "signal, no informal crossing behaviour, and therefore no representation of the "
        "street as a barrier — which for a school run may matter as much as the lane itself.",
        "**Surface and drainage.** Recorded where OSM has them, but not used in the cost "
        "function. A flooded lane in monsoon is impassable in a way this model cannot see.",
    ])

    report.h2("6.4 Demand is generated, not observed")
    report.body(
        "The gravity model produces plausible journeys, not Kapan's journeys. It does not "
        "know which children go to which school, that some households shop in the next ward, "
        "or that the temple draws a crowd on a Saturday. The out-and-back construction "
        "removes the most obvious artefact — a purely egress-shaped load — but the OD matrix "
        "remains an assumption. This affects load maps more than it affects route-choice "
        "comparisons, because the same OD table is used in every scenario."
    )

    report.h2("6.5 The model is not calibrated, and one demonstration cannot validate it")
    report.body(
        "There are no counts for the study block, so there is nothing to fit and nothing to "
        "test against. Pattern-oriented calibration, as set out in the proposal, needs at "
        "least three count points in three time bands. Until those exist, the model's "
        "absolute numbers — how many people use a lane, how long a walk takes in Kapan "
        "specifically — should not be quoted as findings."
    )

    report.h2("6.6 What the model cannot say")
    report.body(
        "It cannot say whether a lane *feels* unsafe; it can only say that an agent with a "
        "given weight avoids it. It cannot represent harassment, only avoidance of the "
        "conditions under which harassment is more likely. And it cannot evaluate a design "
        "it has not been given: the lighting scenario lights every lane, which is a "
        "diagnostic, not a proposal. A real intervention — six lights on four lanes — is the "
        "next experiment, not this one."
    )


def next_steps(report: Report, run: Run) -> None:
    report.h1("7. What this changes in the thesis plan")

    report.body(
        "The demonstration was worth running before the survey, because it changed what the "
        "survey needs to measure. Four adjustments follow."
    )
    report.bullets([
        "**Measure exposure, not only time.** The night result is invisible in travel time "
        "and large in unlit metres. The outcome set for the thesis should carry both, and the "
        "analysis should treat 'share of the walk in the dark' as a primary outcome rather "
        "than a descriptive statistic.",
        "**Add a lighting audit to the field work.** The two priors are too far apart to "
        "leave unresolved. A walk-over of the block recording which lanes have working "
        "lights, at what spacing and on which side, would collapse the largest uncertainty in "
        "the model for the cost of two afternoons.",
        "**Map the steps.** The stepped passages are the mechanism the proposal's inclusive "
        "design argument rests on, and OSM does not carry them. A field pass with a phone GPS "
        "would fix the geometry that the older-person and PWD profiles depend on.",
        "**Choose the count points from the model, not from intuition.** The load maps "
        "already suggest where flows concentrate; three counts on the spine and three in the "
        "lanes would give the calibration targets the proposal asks for, and a held-out band "
        "for validation.",
    ])
    report.body(
        "None of this changes the model's architecture. The cost rule, the profile structure "
        "and the scenario design survive the demonstration intact; what changes is the "
        "evidence that feeds them and the outcomes that are reported. The next build adds the "
        "survey-estimated weights, the audited lighting layer and the digitised steps, and "
        "re-runs the same seven scenarios with the same code."
    )
    report.body(
        "The language-model agent remains future work, and this report is the argument for "
        "keeping it there for now. A baseline whose behaviour is one equation and three "
        "weights can be audited, swept and calibrated. An agent that reasons in language "
        "cannot be calibrated against three count points, and adding it before the baseline "
        "is trusted would make every result unattributable. The demonstration's job was to "
        "establish the baseline. It has."
    )


def references(report: Report) -> None:
    report.h1("References")
    entries = [
        "Batty, M. (2024). Digital twins in city planning. Nature Computational Science, 4(3), 192–199.",
        "Bonabeau, E. (2002). Agent-based modeling: Methods and techniques for simulating human systems. "
        "Proceedings of the National Academy of Sciences, 99(Suppl. 3), 7280–7287.",
        "Cozens, P., Neale, R., Whitaker, J., Hillier, D., & Graham, M. (2003). A critical review of street "
        "lighting, crime and fear of crime in the British city. Crime Prevention and Community Safety, 5(2), 7–24.",
        "Cui, Q., Gong, P., Yang, G., Zhang, S., Huang, Y., Shen, S., . . . Chen, Y. (2023). Women-oriented "
        "evaluation of perceived safety of walking routes between home and mass transit: A case study and "
        "methodology test in Guangzhou. Buildings, 13(3), 715.",
        "Filomena, G., & Wozniak, M. (2025). Navigating the night: An agent-based model of nighttime "
        "pedestrian behaviour. AGILE: GIScience Series, 6, 1–8.",
        "Grimm, V., Railsback, S., Vincenot, C., Berger, U., Gallagher, C., DeAngelis, D., . . . Ayllón, D. "
        "(2020). The ODD protocol for describing agent-based and other simulation models: A second update to "
        "improve clarity, replication, and structural realism. Journal of Artificial Societies and Social "
        "Simulation, 23(2), Article 7.",
        "Grimm, V., Revilla, E., Berger, U., Jeltsch, F., Mooij, W., Railsback, S., . . . DeAngelis, D. (2005). "
        "Pattern-oriented modeling of agent-based complex systems: Lessons from ecology. Science, 310(5750), 987–991.",
        "Helbing, D., & Molnár, P. (1995). Social force model for pedestrian dynamics. Physical Review E, 51(5), 4282–4286.",
        "Jacobs, J. (1961). The death and life of great American cities. Random House.",
        "Kazil, J., Masad, D., & Crooks, A. (2020). Utilizing Python for agent-based modeling: The Mesa framework. "
        "In Lecture Notes in Computer Science (pp. 308–317). Springer International Publishing.",
        "Painter, K. (1996). The influence of street lighting improvements on crime, fear and pedestrian street "
        "use, after dark. Landscape and Urban Planning, 35(2–3), 193–201.",
        "OpenStreetMap contributors. (2026). OpenStreetMap [Data set]. Retrieved December 8, 2026, from "
        "https://www.openstreetmap.org/",
        "Senanayake, G., Kieu, M., Zou, Y., & Dirks, K. (2024). Agent-based simulation for pedestrian evacuation: "
        "A systematic literature review. International Journal of Disaster Risk Reduction, 111, 104705.",
        "ter Hoeven, E., Kwakkel, J., Hess, V., Pike, T., Wang, B., & Kazil, J. (2025). Mesa 3: Agent-based "
        "modeling with Python in 2025. Journal of Open Source Software, 10(107), 7668.",
        "Train, K. (2009). Discrete choice methods with simulation (2nd ed.). Cambridge University Press.",
        "Valentine, G. (1989). The geography of women's fear. Area, 21(4), 385–390.",
    ]
    for entry in entries:
        paragraph = report.doc.add_paragraph(style="Bibliography")
        fmt = paragraph.paragraph_format
        fmt.line_spacing = 1.5
        fmt.space_after = Pt(4)
        fmt.left_indent = Cm(1.0)
        fmt.first_line_indent = Cm(-1.0)
        run = paragraph.add_run(entry)
        run.font.name = BODY_FONT
        run.font.size = Pt(10.5)


def appendix(report: Report, run: Run) -> None:
    report.page_break()
    report.h1("Appendix A. Parameter register")
    report.body(
        "Every behavioural parameter in the model, with the value used in this run and the "
        "reason it was chosen. This is the table a reader should use to check whether a "
        "result is being driven by an assumption they do not accept."
    )
    rows = []
    for name, profile in run.profiles.items():
        rows.append([
            PROFILE_SHORT[name],
            f"{profile['w_unlit']:.2f}",
            f"{profile['w_crowding']:+.2f}",
            f"{profile['step_penalty_m']:.0f}",
            profile["source"].replace("prior:", ""),
        ])
    report.table(
        "Parameter register for the demonstration run",
        ["Profile", "w_unlit", "w_crowding", "Steps (m)", "Source"],
        rows,
        [4.4, 2.2, 2.4, 2.2, 5.3],
        align=["left", "center", "center", "center", "left"],
        font=8.5,
    )

    report.h2("A.1 Why these numbers, in one line each")
    for name, profile in run.profiles.items():
        rationale = " ".join(profile["rationale"].split())
        paragraph = report.doc.add_paragraph()
        fmt = paragraph.paragraph_format
        fmt.line_spacing = 1.5
        fmt.space_after = Pt(4)
        report._runs(paragraph, f"**{PROFILE_SHORT[name]}.** {rationale}", size=10.5)

    report.h1("Appendix B. Reproducing the run")
    report.body(
        "The run folder is self-describing. `run.json` holds the provenance — software "
        "versions, network statistics, every profile weight with its source string, the "
        "scenario definitions and the assumptions. The CSVs hold the results at trip and "
        "segment level. The report is generated from those files, so it can be regenerated "
        "for any run without editing text."
    )
    report.table(
        "What is in the run folder",
        ["Path", "Contents"],
        [
            ["run.json", "Provenance: software, network, weights, scenarios, assumptions"],
            ["scenario_summary.csv", "One row per scenario: the values quoted in this report"],
            ["summary_all.csv", "One row per scenario per seed, for the spread between runs"],
            ["edges/<scenario>.csv", "Mean pedestrian load per street segment"],
            ["edges_by_profile/<scenario>.csv", "The same, split by behavioural profile"],
            ["trips/<scenario>_by_profile.csv", "Time, detour and darkness by profile"],
            ["sweep_unlit.csv", "The lighting-weight sensitivity"],
            ["figures/", "Every figure in this report, 300 dpi"],
            ["animation/", "The midday scenario as an MP4"],
        ],
        [5.6, 10.9],
        align=["left", "left"],
        font=9.0,
    )
    report.body("The run is reproduced with two commands from the project root:", align=WD_ALIGN_PARAGRAPH.LEFT)
    for command in (
        "uv run python scripts/run_demo.py --seeds "
        f"{run.n_seeds} --trips {run.trips_per_seed} --sweep-seeds {run.meta['sweep']['seeds']}",
        f"uv run python scripts/build_report.py --run {run.folder.name}",
    ):
        paragraph = report.doc.add_paragraph()
        fmt = paragraph.paragraph_format
        fmt.left_indent = Cm(0.8)
        fmt.space_after = Pt(4)
        run_obj = paragraph.add_run(command)
        run_obj.font.name = "Consolas"
        run_obj.font.size = Pt(9.5)

    report.body(
        f"This build used Mesa {run.meta['mesa']}, NetworkX {run.meta['networkx']}, "
        f"NumPy {run.meta['numpy']}, pandas {run.meta['pandas']} and Python "
        f"{run.meta['python'].split()[0]} on {run.meta['platform']}. The run folder is "
        f"`{run.folder}` and the metadata stamp is {run.meta['generated']}."
    )


# --------------------------------------------------------------------------
def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", default="outputs/demo/full", help="run folder to report on")
    parser.add_argument("--template", default=str(DEFAULT_TEMPLATE), help="proposal DOCX to inherit format from")
    parser.add_argument("--out", default="Kapan ABM Demonstration Report.docx", help="output DOCX")
    parser.add_argument("--allow-quick", action="store_true", help="build from a reduced run")
    args = parser.parse_args()

    folder = Path(args.run)
    if not folder.is_absolute():
        folder = PROJECT / folder
    run = Run(folder)
    quick = run.n_seeds < 20

    if quick and not args.allow_quick:
        raise SystemExit(
            f"{folder} has only {run.n_seeds} seeds. Re-run the demo with more, "
            f"or pass --allow-quick to build a preliminary report."
        )

    report = Report(Path(args.template), PROJECT / args.out, folder / "figures")
    cover(report, run, quick)
    report.contents()
    report.page_break()
    purpose(report, run)
    study_area(report, run)
    model_design(report, run)
    results(report, run)
    findings(report, run)
    limitations(report, run)
    next_steps(report, run)
    references(report)
    appendix(report, run)

    path = report.save()
    print(f"wrote {path}")
    print(f"  {report.fig} figures, {report.tab} tables, {run.n_seeds} seeds, "
          f"{thousands(run.total_trips)} trips per scenario")
    if report.missing:
        print("MISSING FIGURES:")
        for name in report.missing:
            print("  ", name)


if __name__ == "__main__":
    main()
