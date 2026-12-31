# Khusibu land-market model: ODD protocol description

> Label: the model code is exercised on SYNTHETIC demonstration data.
> Behavioural values in `config/khusibu_market.yaml` are ASSUMPTIONs
> pending the buyer/seller/broker survey, except where a source is
> recorded. Nothing in this document is a Khusibu finding.

Model code: `src/khusibu_abm/model.py` (agents and bargaining),
`config/khusibu_market.yaml` (every behaviour number with its source),
`src/khusibu_abm/market_config.py` (preset loading),
`src/khusibu_abm/run.py` (paired SYNTHETIC open-space runs) and
`src/khusibu_abm/scenarios.py` (A7 hedonic-coefficient scenarios).

## 1. Overview

### 1.1 Purpose

The model simulates bargaining between plot sellers and buyers in a
land-pooled neighbourhood, mediated by a broker who passes noisy price
news. In the thesis it answers a narrow question: can stated bargaining
rules, with preference weights taken from survey evidence, reproduce
observed plot prices, and how do simulated prices move when a road,
service, open space, river corridor or sunlight changes? The model
cannot discover why people pay more, because its preferences are set
by the researcher. It tests stated rules.

### 1.2 Entities, state variables and scales

- **Seller** (one per plot): `plot_id`, plot `area` (m2), `reservation`
  price (NPR, the minimum the seller accepts), `reference` price (NPR,
  the plot valuation before bargaining), `distance` to the scenario
  open-space site (m), `centre_distance` (m), `sold_price`,
  `sale_round`, `urgency` (0 to 1, personas only).
- **Buyer** (one per plot count): `budget` (NPR),
  `preferred_area` (m2), `preference` (centre attraction weight),
  `size_weight`, `space_weight`, `urgency` (personas only),
  `attempted` plot set, `purchased` flag.
- **Broker** (one): a news matrix of quoted prices per round and plot.
- **Scales**: plots are the spatial units; there is no movement on a
  grid. Time is discrete bargaining rounds (4 by default). Money is
  NPR; prices are also reported per m2.

### 1.3 Process overview and scheduling

Initialisation draws all random values from one seeded generator, so
paired scenarios share budgets, preferences and visit orders. Each
round, buyers act in a seeded order: each searches for one untried
eligible plot, then bargains with its seller. A sale removes both
agents from further matching. Optional price learning (off by
default) updates broker news and unsold reservations between rounds
from the previous round's sales. The run ends after the configured
number of rounds.

## 2. Design concepts

- **Emergence**: transaction prices emerge from pairwise bargaining
  under budgets and reservation prices. No agent controls the price
  level; broker news shifts quotes.
- **Adaptation**: off by default. The optional learning submodel
  moves local price levels toward nearby sale signals in log space.
- **Objectives**: buyers maximise valuation relative to quote within
  budget; sellers concede from their ask toward their reservation.
- **Prediction**: none. Agents do not forecast.
- **Sensing**: buyers observe broker quotes, plot areas and distances.
  They do not observe other buyers' budgets.
- **Interaction**: one buyer bargains with one seller at a time
  (buyer competition is off by default, is EXPERIMENTAL, and is
  excluded from web exports; losing buyers cannot retry within the
  same round).
- **Stochasticity**: reservation prices, broker news, budgets,
  preferred sizes, centre preferences and visit orders are seeded
  random draws at initialisation. Scenario pairs share seed streams.
- **Collectives**: none.
- **Observation**: `results()` returns one row per plot: distance,
  area, sold flag, price (NPR and NPR/m2) and sale round. Downstream
  outputs (gap, calibration, scenarios) aggregate these rows.

## 3. Details

### 3.1 Initialization

Plots are sorted by `plot_id`. Area comes from the transaction median
where present, else from the polygon area. Rates use the latest
`rate_year` per plot, with a block-median rate-zone fallback recorded
per plot. Reference prices come from the preset:

- `synthetic_demo` (default, labelled SYNTHETIC demo): reference =
  latest rate x area x config multiplier (1.9 in the demo preset).
  This is a demonstration device, not evidence.
- `evidence`: reference = hedonic predicted NPR/m2 (A4) x area.
  Reference prices are required for every plot; no multiplier exists
  in this preset.

Reservation prices are lognormal around the reference price
(config median and spread). Broker news is the reference price times
lognormal noise per round and plot. Budgets are lognormal around the
median reference price. Preferred sizes are lognormal around the
median area. Centre preferences are uniform in the config range.
Visit orders are seeded permutations per round.

### 3.2 Input data

Loaded datasets (`load_inputs`) supplying plot polygons with
`khusibu`, `area_group`, `block_id`; transactions with area, price,
`price_type` and `source_code`; time-varying assessed rates; and the
price index. Market behaviour numbers come only from
`config/khusibu_market.yaml`. Optional personas come from a separate
SYNTHETIC-labelled `personas.json` and are off unless requested.

### 3.3 Submodels

**Search and valuation.** For buyer b and plot j, valuation is
reference x exp(intercept - size_weight x |log(area[j]/preferred)|) x
exp(-centre_preference x centre_distance[j] / scale), multiplied by
the open-space amenity factor (1 + bonus[j] x space_weight), where
bonus[j] = scenario bonus x max(0, 1 - distance[j]/fade_distance).
The buyer's cap is min(budget, valuation). A plot is eligible when
unsold, untried by this buyer, and cap >= quote x config fraction.
The buyer chooses the eligible plot with the highest
valuation x amenity / quote ratio.

**Bargaining.** First offer = min(cap, quote x config fraction);
first ask = max(reservation, quote x config fraction). Both sides
concede a config fraction of the remaining gap per round (plus an
urgency bonus when personas are on). A sale requires offer >= ask
within the config number of rounds; the price is the clipped midpoint
and must lie between reservation and cap.

**Broker news.** Quotes are reference prices with multiplicative
lognormal noise (config spread). Brokers neither set prices nor clear
the market; they only carry noisy valuations into bargaining.

**Optional learning.** After each round, sold prices relative to
their plot references form distance-weighted local log signals
(radius and speed from the scenario). Unsold reservations and next
round news are scaled by exp(learned factor). Off by default.

**Optional personas.** Six buyer and six seller profiles can replace
budgets, weights, minima and urgencies through a separate seeded
stream. Off by default for the evidence preset.

## Reproducibility

Same seed gives the same result. A zero-change scenario gives zero
difference. These are tested invariants, not hopes. Sensitivity to
every ASSUMPTION value is reported by A6; scenario effect sizes and
intervals come from A4 (A7).
