# Study area: Kapan

Kapan lies in the northern part of the Kathmandu Valley, within
Budhanilkantha Municipality, on the road that climbs toward the Kapan
monastery ridge. A village development committee until the 2017 federal
restructuring, it is now a dense residential area of three- to five-storey
houses around a mixed-use spine of shops, workshops, schools and small
temples. Lanes between the main roads are narrow — often under four
metres — and several end in steps or dead ends. The Dhobi Khola runs along
the western side of the built-up core. The 2011 census recorded 48,463
people in 12,324 households for the area (Central Bureau of Statistics,
2012), making it a replicable dense residential settlement with a market,
feeder lanes, and monsoon flooding along the river in its hazard history.

{{figure:fig1a_valley|Kapan within the Kathmandu Valley}}

{{figure:fig1b_block|Study block and provisional boundary}}

## The block — and the modelled extent

The proposal selects a compact mixed-use study block in Kapan (around
27.734° N, 85.357° E, roughly ten hectares in the proposal's provisional
boundary, bounded by the bazaar spine to the east and the Dhobi Khola
corridor to the west) because it contains the contrasts the model needs:
a busy spine and quiet lanes within a hundred metres of each other, a
school and a temple generating predictable trips, at least one lane ending
in a dead end, and a western edge close enough to the river for flooding
to remain a future extension rather than a different site. The whole
block can be walked in about fifteen minutes, which matters for repeated
observation.

{{figure:fig2_study_block|Study block detail}}

The implemented model, however, does not run on that clipped block alone:
cut to the core rectangle, the street graph falls into disconnected
fragments and most trips would have nowhere to go. The demonstration
therefore models the surrounding neighbourhood network — **89.7 ha**,
341 junctions and 397 segments (20.8 km) derived from OpenStreetMap —
and flags the core-block segments separately (the core extent is
**15.6 ha**, 66 segments). Results are reported for the full network with
the core flag carried through, so core-block behaviour can be read on its
own. Whether this extent is the right model boundary for the validated
thesis model is one of the recorded open decisions (see Roadmap), to be
confirmed against the field survey.

{{figure:fig1_study_area|Study area}}

## What the maps do and do not show

OpenStreetMap is community-mapped, not a municipal survey: geometry,
widths and building footprints are a first pass awaiting field
verification, OSM carries no `lit` tags for Kapan (lighting in the model
is a stated prior, not an observation), and mapped steps exist only where
contributors recorded them. The data register page lists every dataset
with its source, coverage and caveats; the proposal's boundary,
land-use and street-width maps from the first field week will supersede
the provisional figures above when they are produced.

## Sources

- `figures/fig1a_valley.png`, `fig1b_block.png`, `fig2_study_block.png`,
  `fig1_study_area.png` (thesis vault) — figures above.
- `Agentic Simulation Thessis Proposal.docx` (thesis vault) — §§2, 8:
  background and study-area selection.
- `data/README.md` — network extent, segment/junction counts, and the
  disconnected-core finding recorded in `PLAN.md` (open decision 2).
