# Thesis & proposal

**Full proposal title:** *Agentic Simulation of Urban Society: An AI
Agent-Based Modelling Approach to a Safe and Inclusive City, with a Case
Study of a Neighbourhood in Kapan, Kathmandu.*
Submitted by Rajay Bajracharya (081MSUrp019), M.Sc. in Urban Planning,
Batch 2081, Department of Architecture and Urban Planning, IOE Pulchowk
Campus, Tribhuvan University (proposal dated December 2026). The shorter
working title used across the code and this website is *AI Agentic
Simulation of Pedestrian Movement in Kapan*.

This page summarises the submitted proposal. The proposal documents
themselves live in the thesis vault and are not republished here.

## The problem

Kathmandu's streets carry traffic and most of public life at once — vending,
waiting, worship, school runs — and that overlap makes them unequal. A lane
that feels ordinary to one person at eight in the evening can feel unusable
to a woman on her own, to someone walking with a stick, or to a teenager who
would rather not be seen: the "geography of fear" (Valentine, 1989), whose
mechanism is unchanged — people who expect harassment plan around it, and
the planning shows up as shorter journeys and costlier routes. The same
lane carries a second, physical risk: on soft valley sediments, in a dense
neighbourhood of uneven building stock, the narrow lane that is avoided at
night is also the lane that fills with debris after an earthquake.

Planning practice has two instruments for questions like these — land-use
maps and perception surveys — and both describe conditions without being
able to test a proposal. Neither can say whether adding four streetlights,
widening a lane or keeping a second exit open would change who walks
where, differently for different people. Agent-based modelling supplies
that missing test step, and a digital twin keeps the representation in
correspondence with a real place as it changes — which is why the study's
first phase is survey work rather than code, and why its known weakness
(borrowed behavioural parameters, rare validation) is designed against
from the start.

## Research questions

1. How do street layout, time of day and crowding shape the routes different
   social groups take through a dense Kathmandu neighbourhood — and how far
   does the built environment, rather than the groups' own capabilities,
   account for differences in earthquake evacuation outcomes?
2. Which lanes do women, older people, children, people with disabilities
   and sexual and gender minorities avoid or under-use, at which times, and
   which built-environment features cause the avoidance?
3. How do evacuation times and the number of agents delayed or trapped
   differ between groups under a scenario earthquake/flood?
4. Which design changes improve everyday safety and evacuation outcomes at
   the same time — and which improve one at the expense of the other?

## Objectives

**Primary:** develop and test an agent-based digital twin that simulates
the everyday movement and hazard response of different social groups in a
selected Kapan neighbourhood, and derive design recommendations from the
results.

**Secondary:** define agent types and estimate behavioural weights from a
structured field survey and published evidence rather than assumption;
build the digital twin from open geodata, field mapping and a lighting and
facility survey; simulate quiet daytime, peak bazaar and night-time
conditions and identify group-specific avoidance; simulate an earthquake
scenario and compare evacuation outcomes across groups; test design
interventions in the model and translate results into planning
recommendations.

## Research design

The study adopts a realist ontology — streets, crowds and hazards exist
independently of their description, but their significance for safety is
produced through the interaction of physical form, social norms and
expectation — with a post-positivist, pragmatic paradigm: measurable,
falsifiable relationships between street form and behaviour, tested by
whether the model helps a planner decide. The approach is quantitative and
simulation-based, with a small structured survey supplying the behavioural
parameters: the survey is the calibration instrument, not the research
itself, and its size (~120 respondents) is set by the number of parameters
to estimate. Fieldwork and modelling overlap deliberately, in seven
stages:

{{figure:fig3_research_design|Research design}}

1. **Literature and method review** — ABM practice, pedestrian evacuation,
   gender and night-time safety, and the Nepali evidence base.
2. **Site and data** — field walk, base map, lighting and facility survey,
   pedestrian counts.
3. **Behavioural survey** — structured questionnaire (n ≈ 120) with route
   vignettes and safety ratings.
4. **Digital twin and agents** — QGIS geometry, the Python/Mesa model,
   behavioural archetypes.
5. **Scenarios and calibration** — day, peak, night and hazard scenarios,
   pattern-matched against counts.
6. **Validation and intervention tests** — held-out counts, sensitivity,
   lighting and exit tests.
7. **Findings and recommendations** — group-differentiated maps,
   evacuation results, design rules.

## Status against the proposal

Implemented so far (stages 4–5, demonstration only): the real-network
model, its seven scenarios, the ensemble demonstration run, and this
website. Still ahead: the field counts and lighting audit (stage 2), the
vignette survey and weight estimation (stage 3), calibration and
validation against held-out counts (stages 5–6), and any hazard model
beyond the current lane-closure diagnostic (stage 5). The proposal's
limitations stand as written: one neighbourhood only, coefficients not
transferable without re-estimation, a simplified earthquake representation
when it is built, and wider uncertainty for groups whose Kathmandu data
is thin and qualitative.

## Sources

- `Agentic Simulation Thessis Proposal.docx` (thesis vault) — title page,
  §§1–10: introduction, background, need and importance, problem
  statement, research questions and objectives, research design,
  methodology, study area, expected outputs, limitations and assumptions.
- `figures/fig3_research_design.png` (thesis vault) — research-design
  diagram above.
