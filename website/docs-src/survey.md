# Field survey & questionnaire

Two instruments, one purpose: replace expert priors with estimated values.
The observation side measures **how many** walkers use which lane; the
questionnaire measures **how they choose**. Neither exists yet: every number
in the model is currently a prior (see the evidence register), so this page is
the protocol to change that.

## 1. Route-choice questionnaire (stated preference)

### What it estimates

The behavioural weights the model already uses: `w_unlit` (lighting),
`w_crowding` (comfort or safety in a crowd), `step_penalty_m` (stairs),
`w_uphill`/`w_downhill` (gradient) - plus a night-safety interaction (a crowd
in a dark lane versus a lit one).

### Design

Each respondent answers **8 paired-choice tasks**: two routes between the
same points, described by attributes only (no images needed, no personal
data). One option is always the reference route.

| Attribute | Levels |
|---|---|
| Length | reference, +10 %, +25 %, +40 % |
| Lighting | fully lit, patchy, unlit |
| Steps | no steps, one stepped passage |
| Gradient | flat, +8 % climb |
| Crowd (evening only) | empty, a few people, a busy lane |
| Time of day | midday, after dark |

Each task shows: route A/B with a small schematic bar (length, a light icon,
steps, a slope arrow), and the question *"Which would you take?"* plus a
five-point comfort rating for the unchosen option.

### The task set (paste-ready)

All tasks share one origin and destination, 400 m apart in a straight line.
Route A is the reference in every task, so the pairs isolate one trade-off
each. Put one task per screen in the form tool.

| # | Time | Route A (reference) | Route B | What it estimates |
|---|---|---|---|---|
| 1 | Midday | 450 m, fully lit, no steps, flat | 500 m (+11 %), fully lit | `w_length` (baseline: do people care at all?) |
| 2 | Midday | 450 m, fully lit, no steps, flat | 560 m (+25 %), fully lit | length sensitivity (curve shape) |
| 3 | Midday | 450 m, fully lit, no steps, flat | 450 m, a 120 m unlit stretch | `w_unlit`, mild |
| 4 | Midday | 450 m, fully lit, no steps, flat | 450 m, fully unlit | `w_unlit`, strong |
| 5 | Midday | 450 m, fully lit, no steps, flat | 450 m, one stepped passage (30 m of steps) | `step_penalty_m` |
| 6 | Midday | 450 m, fully lit, no steps, flat | 450 m, flat, then an 8 % climb | `w_uphill` |
| 7 | After dark | 450 m, lit, a steady flow of passers-by | 450 m, unlit, a group of about six people standing at an alley entrance | night safety: crowd as reassurance vs threat |
| 8 | After dark | 450 m, unlit, empty | 500 m (+11 %), lit, a few passers-by | `w_unlit` at night plus the cost of a lit detour |

After each task, one fixed question: *"How comfortable would you feel walking
the route you did not choose?"* (1 not at all - 5 very).

The two evening tasks are deliberately worded with neutral descriptions
("a group of about six people standing at an alley entrance"): the survey
estimates how people read that situation, it does not assert who is
threatening.

### Draft question (paste-ready)

> **Consent.** This is a student research survey about walking choices in
> Kathmandu. It takes about 6 minutes. No names, no location tracking, no
> personal data are collected; responses are anonymous and aggregated.
> Participation is voluntary and you may stop at any time. [Start]
>
> **About you (optional, used only for grouping).** Age band (under 18 /
> 18-29 / 30-49 / 50-64 / 65+); gender (woman / man / other / prefer not to
> say); do you use a wheelchair, stick or other mobility aid? (yes / no);
> how often do you walk in this neighbourhood? (daily / weekly / rarely).
>
> **Task 1 of 8.** It is midday. Both routes start and end at the same
> points, 400 m apart as the crow flies.
> - **Route A**: 450 m, fully lit, no steps, flat.
> - **Route B**: 500 m (+11 %), a 120 m unlit stretch, flat.
>
> Which would you take? [A] [B] - How comfortable would you feel on the
> other one? (1 not at all - 5 very) [1..5]
>
> *(Tasks vary one attribute pair at a time; the last two are set after dark
> and include crowd descriptions such as "a group of about six people
> standing in an unlit alley entrance" versus "a steady flow of passers-by on
> a lit street".)*

### Sampling

- **Target:** 100-150 responses (the register's power notes; ~120 was the
  proposal figure). Quota: at least 40 women, 20 people over 50, 10 with a
  mobility aid - otherwise the weights are one group's.
- **Pilot:** 10 responses first; cut any task people find confusing.
- **Recruitment:** classmates, local walkers at the study block (with
  permission), club networks - never children without guardians.
- **Ethics:** anonymous, adults only, consent text above, no photos, stored
  as a plain CSV without identifiers.

### Analysis (outside this repository)

Conditional logit per attribute (`Choice ~ length + unlit + steps + gradient
+ crowd`), reported as ratios in metres ("a respondent would walk X m further
to stay lit"). Only fitted estimates with confidence intervals enter
`docs/evidence_register.md` - never the raw priors relabelled as estimates.

## 2. Field observation (revealed counts)

The full protocol is in `docs/field_observation_framework.md` (seven street
strata, candidate segments, weekday windows, exclusion rules, ethics). The
short version:

1. **Pick 6-10 segments** across typologies (spine, core lane, footway,
   service passage, a degree-4 crossing, a gathering space, a dead end).
2. **Count for two hours** at 07:30-09:30, 12:00-14:00 or 16:30-18:30, on
   two weekdays, recording direction, weather, minute and counter initials.
3. **Record speeds and density** on 10 m windows and 5-minute snapshots.
4. **Audit lighting, steps and widths** in one dusk walk-over of the block.

Counts land in the counts contract (`data/observed_counts_template.csv`)
and feed `scripts/calibrate.py`; fitted shares are validated on held-out
segments.

## 3. What to prepare

**Before the field day**

- [ ] Ethics/consent text approved by the supervisor; question form (KoboToolbox, Google Forms or paper).
- [ ] Vignette task sheets printed (8 tasks x both times of day), counters and tally sheets.
- [ ] Permission letters for the block / institution gates.
- [ ] Phone power bank, clipboards, watch, weather check; a partner where safe.
- [ ] A pilot of 10 questionnaires + 1 count hour to fix the forms.

**After**

- [ ] Responses exported to CSV (no identifiers), counts typed into the counts contract.
- [ ] `scripts/calibrate.py --observed <counts> --simulated outputs/.../edges.csv`
- [ ] Questionnaire analysis (R: `mlogit`/`survival::clogit`), then update the evidence register and rebuild the docs.

## Honest limits

- Stated preference says what people *say* they would do; counts say what the
  street *shows*. The thesis uses both, separately labelled.
- ~120 responses supports a pooled weight vector and one or two contrasts at
  most (see the roadmap's open decision 4) - not per-profile weights.
- Per-profile speeds are not identifiable from counts (everyone walks in the
  same aggregate); they stay priors.
