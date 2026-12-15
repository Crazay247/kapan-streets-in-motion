# Kapan simulation UI — design plan (Phase 4 record)

Status: implemented incrementally across the 2026-12-15 sessions (page split,
bottom sheet, demonstration badge, contrast tokens, slope view, figure
export, help overlay). This note records the two directions considered, the
choice, and what remains deliberately deferred, so the redesign is auditable
rather than a series of unrecorded tweaks.

## Audience and job

A thesis committee, municipal planners and community organisations watching a
live demonstration. The page's one job: show the real Mesa model running,
make the six profiles and their scenarios legible, and never let a viewer
mistake demonstration priors for measured behaviour.

## Direction A — Cartographic quiet (chosen)

Take the visual language from the subject: a printed planning sheet.
Warm paper ground, near-black ink, hairline rules, tabular figures, one
accent reserved for data. The 3D terrain scene is the hero; chrome is
small, square-cornered and quiet. Colour meaning comes from the map itself
(Okabe–Ito profile colours, vermillion/blue slope diverging scale, the
amber "modified priors" sandbox tag) and its provenance badge.

## Direction B — Instrument console (rejected)

A dark control-room page: near-black background, glowing profile colours,
glass panels and monospace telemetry. It would look striking in a demo but
prints poorly for a thesis, fights the white OSM city model, makes the
amber provenance labelling harder to keep honest, and reads as a product
dashboard rather than a research instrument. Rejected.

## Tokens (as implemented in `website/static/css/sim.css`)

| Token | Value | Role |
|---|---|---|
| `--paper` | `#f5f4ef` | page ground |
| `--panel` | `#ffffff` | panels/header |
| `--ink` | `#171613` | primary text |
| `--ink-soft` | `#3c3a35` | secondary text |
| `--muted` | `#655f55` | captions (AA on white/panel) |
| `--faint` | `#6f6a5f` | micro-labels (AA on white/panel) |
| `--line` / `--line-2` | `#e9e6df` / `#dbd7cd` | hairlines |
| Profile colours | Okabe–Ito (`#0072B2` `#009E73` `#E69F00` `#D55E00` `#CC79A7` `#56B4E9`) | the six walkers, unchanged |
| Sandbox amber | `#8a5a00` on `#fff2d1` | modified-priors labelling |

Type: system sans stack (`--sans`) with tabular numerals for every count;
no display face — the map carries the personality.

## Layout

Desktop (≥1024 px), map hero with a 316 px results rail:

```text
┌──────────────────────────────────────────────────────────────┐
│ brand   [Demonstration model: priors…]        clock  Docs    │
├────────────┬─────────────────────────────────────────────────┤
│ cases      │                                                 │
│ ledger     │              3D terrain scene                   │
│ Mesa live  │        (badges/legend quiet in corners)         │
│ lab (hid.) │                                                 │
│ data note  │                                                 │
├────────────┴─────────────────────────────────────────────────┤
│ play step reset ⭳ Fig ?  layers  speed  Day/Night   stats   │
└──────────────────────────────────────────────────────────────┘
```

Mobile (≤900 px): stage first, transport dock second, cases/people/results
in a bottom sheet (`Cases, people & results` handle) with safe-area
insets; 44 px targets (`--tap`). The sheet, not a second design, is the
mobile information architecture.

## Principles

1. **The map is the hero.** Everything else is small, quiet and aligned;
   decoration that carries no information was cut (the earlier card wall
   and long sidebar scroll are gone or collapsed).
2. **Provenance is permanent.** The demonstration badge sits in the header
   at all times, the data note states OSM/illustrative/prior status in the
   rail, and any lab-modified run adds its own badge everywhere it can be
   exported.
3. **Motion answers actions.** Camera damping and pawn interpolation only;
   `prefers-reduced-motion` snaps the camera and kills animation.
4. **Structure encodes information.** Numbered cases, tabular ledger,
   hairline-separated charts — no identical shadow cards.

## Delivered against the Phase 4 checklist

- Page split into `static/css/sim.css` + `static/js/sim.js` ES module
  (no bundler), behaviour unchanged, separate commits.
- Permanent demonstration badge linking to the simulation guide.
- Contrast tokens darkened (`--muted`, `--faint`) after Lighthouse flagged
  32 small-text failures at Accessibility 96 (2026-12-15 audit).
- Bottom-sheet mobile layout with safe-area foundations; skip link kept;
  full keyboard operation (arrows/WASD/Q/E, 1/2/3, R, Space/P, brackets,
  L/Esc) plus a `?` help overlay listing them.
- Slope-by-lane view (fine-DEM only; disabled with an explanatory title
  otherwise), lane tooltips with elevation/grade, on-screen relief source.
- **Save figure**: PNG at A4 landscape 300 dpi (3508×2480) with scale bar,
  north arrow, scenario/seed/minute, terrain source, date and the
  demonstration disclaimer baked into a caption strip.
- `/docs` pages share the same tokens (built by `scripts/build_docs.py`).

## Deliberately deferred

- Displaced terrain mesh + agent elevation following: blocked on a fine
  DEM supply (pipeline and heightmap exist; SRTM displacement would
  misrepresent lane relief). The slope overlay and source note are ready
  for it.
- Street-level eye mode exists via the freelook/Block preset; a dedicated
  follow-agent camera is future work, not a redesign prerequisite.
