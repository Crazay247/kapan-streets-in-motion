# Field-observation framework

**Status: no observations have been collected.** This document is the
methodology and the recording formats for the field campaign that would
calibrate and validate the model. It invents no data. Templates live in
`data/observation_templates/` (plus the existing counts contract at
`data/observed_counts_template.csv`); `data/raw/field/` is git-ignored and
field notes never enter the repository.

Designed 2026-12-17 against the processed network (341 junctions, 397
segments, 66 core segments) as part of the Stage 2 audit.

## 1. What the model can consume, and what it cannot

| Observation | Model input it could replace / inform | Register ID | Executable pathway today |
|---|---|---|---|
| Directional segment counts | Validation and calibration target (edge loads) | - | **Yes** - `scripts/calibrate.py` (share metrics, train/hold-out split, refuses the "calibrated" label on non-real data) |
| Pooled walking speed | Default walk speed (72 m/min) - one aggregate value only | MOV-01 / RC-08 | No - documented analysis below; per-profile speeds are **not identifiable** from aggregate counts |
| Density / occupancy | Interaction rule (free density, slope, floor) | MOV-08 / INT-01 | No - needs the interaction layer on and its own calibration
| Junction turns | Route-choice weights (revealed preference) | RC-03..RC-07 | No - no mechanism to consume them yet
| Lighting transect | The two lighting priors (`lit_class`, `lit_spine`) | NET-05 / NET-06 | No - would replace priors by observed `lit` values in the network table
| Width / steps audit | Widths (330 fallbacks), steps flag (0 mapped) | NET-03 / NET-07 | No - manual update of the processed table + OSM
| Street crossings / gap acceptance | **No mechanism exists** - the model has no crossing delay | - | Gap documented, not invented

If a proposed improvement needs data that does not exist, this document
records the requirement; the model does not pretend to have it.

## 2. Sampling design

### 2.1 Strata (what to observe)

One station per stratum inside or at the edge of the core block, two where
the budget allows. Examples are real segments from the processed network
(ids from `data/processed/kapan_block.csv`), to be confirmed on site.

| # | Stratum | Why | Example candidate |
|---|---|---|---|
| S1 | Commercial spine | Busiest, lit under both priors; destination-heavy | `j360702785-j3652892995` (101 m, 6.0 m, Sar Raj Bahadur Road) |
| S2 | Residential lane | The everyday case; 49 core lanes | `j1887607909-j6225656983` (241 m, 3.5 m) |
| S3 | Footway passage | Pedestrian-only, narrow, unlit under the optimistic prior | `j11364113207-j11364113212` (57 m, 1.5 m) |
| S4 | Service passage | Vehicles and walkers share it | `j2169403409-j3482097432` (67 m, 2.5 m) |
| S5 | Intersection | Route choice is visible as turns | degree-4 junctions `j2169403481`, `j1523344433`, `j1887840233`; degree-3 `j3529887429` |
| S6 | Gathering space | The handball ground is the one named green place | junctions nearest the ground polygon |
| S7 | Bottleneck / dead end | 25 degree-1 junctions in the core; closure matters | a degree-1 lane end, e.g. chosen on site |

Minimum viable (as already stated in `data/README.md`): 6-10 segments × two
time windows × two repeats on different weekdays.

### 2.2 Time windows

- **Weekday windows:** 07:30-09:30 (morning peak), 12:00-14:00 (midday),
  16:30-18:30 (evening). At least two of the three per station.
- **Weekend:** one Saturday window per stratum where possible.
- Repeats on two different weekdays; never pool weekdays with weekends.
- 15-minute count bins within each window, recorded with exact start/end.

### 2.3 Conditions to record and to exclude

Record: weather (clear / rain / fog / dust), temperature feel, festival or
strike day, market day, road works, closure.
Exclude from pooling (and say why): rain during the window, festival days,
a road closure, or anything that visibly changes the street's use. Monsoon
(June-September) and winter differ; do not mix seasons.

## 3. Observation methods

### 3.1 Directional counts (S1-S7)

Manual tally per 15 minutes, each direction separately (u→v, v→u), one
counter per station. A clicker app or tally sheet is fine; the recording
format is the counts contract (`data/observed_counts_template.csv`), with
one row per segment per 15-minute bin (the harness sums every row per
segment, and requires `data_kind=real` for any "calibrated" label).

### 3.2 Walking speed

Mark a 10 m stretch on a straight, unobstructed part of the segment. Time
each walker entering the first mark until leaving the second; record
seconds only (never identity, appearance or group membership). One row per
timed walker in `speeds_template.csv`.

Analysis (documented, not implemented until data exist): per stratum and
direction, mean and 95 % CI of speed; pooled mean only if strata agree.
With a within-stratum SD of about 0.2 m/s, n = 60 timed walkers gives a 95 %
half-width of ≈ 0.05 m/s - the minimum target per stratum. Aggregate speed
can replace the default walk speed; it **cannot** identify per-profile
speeds, because profile membership is not observable in the field.

### 3.3 Density / occupancy

Every 5 minutes, one photo or one manual count of the people visible on a
fixed 20 m stretch, with the visible area recorded. Photos must be
taken so faces are not identifiable (down-angle, distance) and deleted
once counted. Row format: `density_template.csv`. Only aggregate
density feeds the interaction rule; it never identifies a person.

### 3.4 Junction turns (route choice)

At S5 junctions, for 15 minutes, record each walker's incoming and
outgoing segment (`from_u,from_v,to_u,to_v`), tallied. This is the only
revealed-preference signal the field can give; it needs its own analysis
before it could constrain weights. Format: `junction_turns_template.csv`.

### 3.5 Lighting transect (highest value per hour)

One dusk walk-over along every core segment (66 segments, 3.6 km, ~1.5 h),
recording lit / unlit / partial and the visible lamp source. This is the
single assumption (`NET-05`, `NET-06`) that changes every night result, and
it is cheap to observe. Format: `lighting_template.csv`. After the audit,
real `lit` values can be written into the network table (the OSM extract has
none) - documented as a manual data update, not silently.

### 3.6 Width and steps audit

Tape-measure width and record steps (yes/no, flight count, surface) for
every core segment (66): about 4-6 person-hours. Format:
`width_steps_template.csv`. Prioritise the 330 class-fallback widths.

## 4. Recording formats

All templates share the counts contract's conventions:

- one row per observation unit, exact timestamps (`YYYY-MM-DDTHH:MM`);
- `data_kind` = `template` in the shipped example rows, `real` for field
  data, `synthetic` for generated test data - anything but `real` can never
  be labelled calibrated;
- `observer` initials only - names and phone numbers stay in field notes,
  never in the repository;
- `weather` recorded per row;
- junction ids exactly as in `data/processed/kapan_block.csv` (either order
  for edges; the harness canonicalises).

## 5. Ethics and privacy

- Aggregate counts of people in public space only: no faces, plates,
  names, phone signals or app data. No individual is followed.
- Photos are down-angle, brief, and deleted after counting.
- Counters identify themselves if asked ("a student counting pedestrians")
  and stop if anyone objects.
- The vignette survey (a separate instrument) needs its own consent and
  ethics approval; it is not part of this observation campaign.
- Follow the institution's research-ethics requirement for human-subject
  observation; record the approval reference in the eventual field notes.

## 6. Limitations of the design

- 6-10 counted segments give a weak rank correlation at best; counts are a
  first check, not proof of validation.
- One neighbourhood, one season: nothing here generalises to Kathmandu.
- Observer bias and visibility at night are real; the lighting transect is
  the least subjective observation and the counts the most.
- Speeds measured on a 10 m stretch include stopping; note it.
- No observation can directly tell which *profile* a walker belongs to -
  profile weights stay survey-based (stated-choice), never field-identified.

## 7. Minimum viable campaign (effort)

| Item | People | Person-hours |
|---|---|---|
| Counts: 8 stations × 2 windows × 2 days × 1 h of counting inside each window | 2-4 | 32 |
| Speeds: 6 strata × 60 timed walkers (~2 h per stratum) | 2 | 12 |
| Density snapshots (piggybacked on the count windows) | 1 | 4 |
| Junction turns: 2 junctions × 2 windows × 2 days × 1 h | 2 | 8 |
| Lighting transect (66 core segments at dusk) | 2 | 3 |
| Width/steps audit (66 core segments) | 1 | 6 |
| Total | | **~65 person-hours** plus travel |

## 8. What happens when data arrives

1. Counts → `scripts/calibrate.py` with `data_kind=real`; the harness reports
   share metrics on a recorded train/hold-out split and may then say
   "calibrated_on_real_data". Fitting a weight (e.g. `w_unlit`) to counts is
   a **new** procedure that must be pre-registered, kept separate from the
   hold-out, and reported with its own uncertainty - not silently tuned.
2. Speeds → replace MOV-01 with the pooled estimate and CI in the evidence
   register; per-profile speeds stay priors.
3. Density → calibrate the interaction rule only after turning it on as a
   documented variant; compare against the off baseline.
4. Lighting → replace the priors with observed `lit` values, re-run every
   night scenario, and say in the thesis that the priors are superseded.
5. Turns → analyse first; only then decide whether a route-choice weight can
   be informed by them.

Every step updates `docs/evidence_register.md` (evidence class and source)
in the same commit as the data.
