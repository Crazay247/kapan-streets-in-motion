# Per-walker heterogeneity (individual variation)

Status: implemented. **A labelled expert prior, not a measured distribution.**
There are no field pedestrian counts in this project, so every spread below is
an author-defined assumption, exactly like the profile weights themselves.
At `heterogeneity=0` nothing is drawn and the published baseline is
bit-identical (pinned by a golden test).

Code: `src/kapan_abm/variation.py`, wired in `src/kapan_abm/model.py`
(spawn) and `src/kapan_abm/agents.py` (pace, following gap, lane factor,
accompanied flag). The website runs `heterogeneity=0.25`; the thesis baseline
stays at 0.

## What varies

Two layers, deliberately separated by cost:

1. **Routing-level variants.** Each profile gets three preference sets -
   cautious / typical / bold - spaced symmetrically around its prior.
   Route trees are cached per preference set (`_route_trees`,
   `_weighted_graphs`), so the cache grows to at most `3 × profiles`
   entries instead of one per walker.
2. **Micro-variation.** Each walker samples a leader-following gap, a
   lane-offset factor and an accompanied flag. These cost no routing work.

The profile label is identity and is never changed by a variant: exports,
legend and live stats still see the six documented profiles, and the variant
name travels on the walker record (`trips.csv` column `variant`).

## Parameter register

Every value is `prior:author-defined` unless noted. `s` is the variant sign
(+1 cautious, 0 typical, −1 bold) and `h` the spread (`heterogeneity`).

| Parameter | Value at `h=0.25` | Source | Status |
|---|---|---|---|
| `w_unlit` scale | `1 + s·h·1.0` → ±25 % | author | prior |
| `w_crowding` scale | `1 + s·h·0.4` → ±10 % | author | prior |
| `w_uphill`, `w_downhill` scale | `1 + s·h·0.8` → ±20 % | author | prior |
| `step_penalty_m` scale | `1 + s·h·0.8` → ±20 % | author | prior |
| `speed_m_per_min` scale | `1 + s·h·0.4` → ±10 % | author | prior |
| Variant weights | cautious 0.25 · typical 0.5 · bold 0.25 | author | prior |
| Leader gap | uniform 2.2–3.3 m (baseline 3.0) | author | prior |
| Lane-offset factor | uniform 0.85–1.15 | author | prior |
| Accompanied share | child 1.0, elderly 0.25, female 0.20, sexual minority 0.15, male 0.10, PWD 0.10 | author | prior |
| Accompanied pace | ×0.95 | author | prior |
| Accompanied spacing | +0.5 m | author | prior |

Fields at zero, or missing (a profile with no speed of its own), are not
varied: there is no meaningful ± of "does not matter". Symmetric factors with
symmetric weights keep the weighted mean exactly at the profile prior.

## Random-number contract

Draws happen at spawn, in this order, and only when `h > 0`:

1. variant index (`choice` with the weights above),
2. leader gap (`uniform`),
3. lane factor (`uniform`),
4. accompanied flag (`random`).

At `h=0` none are drawn, so the published baseline's RNG stream is unchanged.
Same seed reproduces every walker's variant and micro-parameters
(`test_variation_is_deterministic_with_every_mechanism_on`).

## What this does not claim

- Not a measured distribution of Nepali pedestrian behaviour. It must stay
  labelled prior until a pedestrian survey exists.
- No real pairing: "accompanied" is a flag that shifts pace and spacing, not
  a child and adult walking together (that belongs to the interaction layer).
- No per-walker unique routing weights: the cache bound is deliberate.

## Verification

`tests/test_heterogeneity.py` (16 tests): off = golden baseline identical,
spread validated to `[0, 1]`, three variants per profile within brackets with
the weighted mean preserved, seeded micro-ranges, child always accompanied,
accompanied walkers slower, bounded cache, exported columns, full determinism.

40-seed ensemble comparison (day, 1200 trips/seed, 8 workers, website movement
mechanisms on, only heterogeneity changed):

| Metric | off | on (0.25) | change |
|---|---|---|---|
| mean travel | 8.660 min | 8.719 min | +0.7 % |
| p90 travel | 15.913 min | 15.957 min | +0.3 % |
| share unlit | 0.0163 | 0.0162 | −0.6 % |
| arrived / stranded | 48 000 / 0 | 48 000 / 0 | — |
| mean travelled | 501.6 m | 501.7 m | +0.0 % |
| runtime (8 workers) | 6.0 s | 7.4 s | +23 % |

The headline means barely move by construction (the variant mean is the
prior); the heterogeneity shows up in the tails and in who walks where, and
the runtime cost is the tripled routing cache.
