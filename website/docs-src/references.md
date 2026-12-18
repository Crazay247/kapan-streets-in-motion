# References

The bibliography below is generated at documentation-build time from the
thesis vault's bibliography files.

{{references}}

The source PDFs themselves live in `Kapan Thesis References\` in the
thesis vault and are not republished here; links above point to the
publishers' or repositories' copies where available. The proposal's own
reference list (its §11) is the fuller record — this page mirrors the
vault bibliography (`references.bib`) plus the curated link list, and
any divergence should be resolved in the vault files, then rebuilt.

## Sources

- `Kapan Thesis References/references.bib` (thesis vault) – structured
  bibliography entries above.
- `reference-links.md` (thesis vault) – curated APA entries with links.

## Related research (curated reading map)

_Added 2026-12-18. Web search was unavailable in the session that wrote this
section, so **no entry below was checked online**. Treat every citation as
`[verify]` - confirm authors, year, venue and DOI in the vault bibliography
or a database before quoting it. The generated bibliography above remains the
authoritative record._

### Pedestrian dynamics and movement

- Helbing & Molnár (1995), _Social force model for pedestrian dynamics_,
  Physical Review E 51(5):4282-4286. `[verify]` The canonical continuous
  crowd model; this project instead walks agents on a street graph with a
  perceived-cost route rule, so it is the contrast case.
- Fruin (1971), _Pedestrian Planning and Design_. `[verify]` Walking speeds,
  levels of service and the density-speed relationship our prior approximates.
- Whyte (1980), _The Social Life of Small Urban Spaces_. `[verify]` The
  observational roots of street-activity counting.

### Route choice, wayfinding and perceived safety

- Valentine (1989), _The geography of women's fear_, Area 21(4):385-390.
  Already cited in `thesis.md`; the behavioural basis for the lighting weight.
- Jacobs (1961), _The Death and Life of Great American Cities_ `[verify]` -
  "eyes on the street" and why lighting/crowding are not noise in a
  pedestrian model.

### Urban morphology and configuration

- Hillier & Hanson (1984), _The Social Logic of Space_. `[verify]` Space
  syntax: centrality and connectivity as predictors of movement, the direct
  neighbour of this model's centrality terms.
- Batty (2013), _The New Science of Cities_, MIT Press. `[verify]` Aggregated
  movement and flow as the object of urban modelling.

### Agent-based modelling methodology

- Grimm et al. (2020), the ODD protocol (already cited in `model.md`).
- Bonabeau (2002), _Agent-based modeling: methods and techniques for
  simulating human systems_, PNAS 99(suppl 3):7280-7287. `[verify]` Why ABM
  is the right tool for emergent pedestrian behaviour.

### Reproducible searches to run later

Run these in Google Scholar, Scopus or Web of Science when search access is
back, and merge the results into the vault `references.bib`:

| Theme | Search string |
|---|---|
| Pedestrian ABM | `("agent-based model" OR "multi-agent simulation") AND pedestrian AND ("street network" OR routing)` |
| Perceived safety | `pedestrian route choice AND (lighting OR "perceived safety") AND (gender OR women)` |
| Network-based walking | `pedestrian simulation AND network AND (betweenness OR centrality) AND urban` |
| Calibration | `pedestrian simulation AND calibration AND ("pedestrian counts" OR validation)` |
| Kathmandu context | `(Kathmandu OR Nepal) AND (pedestrian OR walkability) AND urban` |
| Density-speed | `"speed-density" AND pedestrian AND (Fruin OR Weidmann)` |
