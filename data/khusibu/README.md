# Khusibu study data register

The Khusibu study is the second study in this repository: a land price and land
sales model for the land-pooled neighbourhood of Khusibu inside the Nayabazar
land pooling area, Kathmandu. This folder holds the inputs it is allowed to
read.

> **Status: no real Khusibu data is in this repository yet.** The templates in
> `templates/` are empty headers with no rows or geometry. The separate
> `synthetic/` folder contains a seeded demonstration dataset. All its
> features and records are invented and must never be presented as real data.

Real inputs supplied by the author go in `data/khusibu/raw/`. That folder is
git-ignored while the files may carry owner names or other personal details;
do not commit them until their licence and permission are confirmed, and then
record the full provenance below.

## Inputs the study needs

Place these six files in `data/khusibu/raw/` with exactly these names. Every
one is required; the loader fails loudly if any is missing.

| File | What | Source | Collected by | Date | Licence | Used for | Status |
|---|---|---|---|---|---|---|---|
| `plots.geojson` | Plot polygons for the Nayabazar land pooling area, each marked whether it lies in Khusibu | Nayabazar land pooling office / field survey / author's GIS layer — **to be supplied** | TBD | TBD | TBD (confirm before publishing) | Plot map, plot size cross-check, area-based splits | **Missing** |
| `transactions.csv` | Malpot land sale records: plot id, sale date, area, road width, total price | Department of Land Management / Malpot office records or author's transcription — **to be supplied** | TBD | TBD | TBD (public administrative records; confirm reuse terms) | Hedonic regression (Phase 3) and sales model (Phase 4) | **Missing** |
| `assessed_rates.csv` | Government / Malpot assessed land rate per plot and year (or nearest rate zone) | Malpot / land valuation office or author's compilation — **to be supplied** | TBD | TBD | TBD | Seller reservation anchor (Phase 4) | **Missing** |
| `price_index.csv` | Annual price index for inflation adjustment: year, index, source | Nepal Rastra Bank price indices — **source to be recorded** | TBD | TBD | TBD | Real (inflation-adjusted) price series | **Missing** |
| `roads.geojson` | Road centrelines or road edges in the land pooling area | Author's GIS layer or land pooling office drawings — **to be supplied** | TBD | TBD | TBD | Road-width context, map figure, scenario road widening | **Missing** |
| `amenities.geojson` | Amenities and public spaces (schools, temples, shops, parks, open space, river-related features) | Author's GIS layer or field mapping — **to be supplied** | TBD | TBD | TBD | Distance/preference attributes, new public-space scenario | **Missing** |

Distance to the centre and distance to the Bishnumati River are Phase 3
regressors. Supply them as optional columns in `transactions.csv` (see below)
or we compute them from the supplied layers and the confirmed reference
centre/river line when that reference is agreed; they are never guessed.

## File schemas

All GeoJSON files must be a `FeatureCollection` in **WGS84 longitude/latitude
(EPSG:4326)**; projected coordinates in metres (e.g. UTM) are rejected.
All figures are in **NPR** (Nepalese rupees). Dates are ISO `YYYY-MM-DD`.

### `plots.geojson`

One `Polygon` or `MultiPolygon` Feature per plot. Required properties:

| Property | Type | Meaning |
|---|---|---|
| `plot_id` | text | Unique plot identifier. Must match `plot_id` in the CSVs. |
| `khusibu` | yes/no | `yes` if the plot is inside the Khusibu study area, `no` if it is elsewhere in the Nayabazar land pooling area. |
| `area_group` | text | One of `khusibu`, `other_pooled`, `non_pooled`. Must match the `khusibu` flag: `khusibu=yes` only with `area_group=khusibu`. |
| `block_id` | text | Block identifier used for held-out calibration/validation splits. |

Other properties are kept as supplied. Rings must be closed and positions must
lie in WGS84 longitude/latitude bounds.

### `transactions.csv`

Required columns:

| Column | Type | Meaning |
|---|---|---|
| `plot_id` | text | Plot identifier; must exist in `plots.geojson`. |
| `sale_date` | ISO date | Date of the recorded sale, e.g. `2024-05-17`. |
| `area` | number > 0 | Land area in the unit named in `area_unit`. |
| `area_unit` | unit | One of `ropani`, `aana`, `paisa`, `dam`, `m2`. |
| `road_width_m` | number > 0 | Width of the road the plot frontages, in metres. |
| `price_npr` | number > 0 | Total sale price in NPR. Zero and negative prices are rejected. |
| `price_type` | text | One of `recorded_sale`, `asking`, `valuation`, `recalled`. Price types are never mixed unlabelled. |
| `source_code` | text | Provenance code for the price (e.g. `malpot`, `broker_interview`, `owner_interview`). No personal names. |

Optional columns (if the column is present it must be filled on every row;
leave the column out if the value is not available):

| Column | Type | Meaning |
|---|---|---|
| `corner` | yes/no | Whether the plot is a corner plot (faces two roads). |
| `dist_centre_m` | number > 0 | Straight-line distance from the plot to the agreed centre point, metres. |
| `dist_river_m` | number > 0 | Straight-line distance from the plot to the Bishnumati River centreline, metres. |

One transaction per plot per sale date. Extra columns (e.g. `source`, `notes`)
are kept unchanged and ignored by the checks. Do **not** include owner, seller
or buyer names, citizenship numbers or contact details in the CSV.

### `assessed_rates.csv`

| Column | Type | Meaning |
|---|---|---|
| `plot_id` | text | Plot identifier; must exist in `plots.geojson`, one row per plot and year. |
| `assessed_rate` | number > 0 | Assessed land rate in NPR **per `rate_unit`**. |
| `rate_unit` | unit | Unit the rate is quoted per: `ropani`, `aana`, `paisa`, `dam` or `m2`. |
| `rate_year` | four-digit year | Year the rate applies to. Unique on (`plot_id`, `rate_year`). |

Extra columns are kept unchanged.

### `price_index.csv`

Annual index for inflation adjustment. Required columns:

| Column | Type | Meaning |
|---|---|---|
| `year` | four-digit year | Calendar year. One row per year. |
| `index` | number > 0 | Index value for that year. |
| `source` | text | Source of the series (exact series and base year to be recorded). |

Years missing from this file stay missing in adjusted series. They are never interpolated.

Pooling start and end years for period definitions live in
`config/khusibu_study.json` with their sources recorded.

### `roads.geojson`

`LineString` or `MultiLineString` Features (road centrelines or edges) in WGS84.
Properties are optional and kept as supplied (suggested: `name`, `road_width_m`).

### `amenities.geojson`

`Point`, `MultiPoint`, `LineString`, `MultiLineString`, `Polygon` or
`MultiPolygon` Features in WGS84. Properties are optional and kept as supplied
(suggested: `name`, `category`).

## Units

Every conversion from source units to square metres happens in one place:
`src/khusibu_abm/units.py`. Source values are converted when loading.

| Unit | Square metres | Relation |
|---|---|---|
| 1 ropani | 508.73704704 | 16 aana = 64 paisa = 256 dam = 5,476 sq ft |
| 1 aana | 31.79606544 | 1/16 ropani |
| 1 paisa | 7.94901636 | 1/64 ropani |
| 1 dam | 1.98725409 | 1/256 ropani |
| 1 m2 | 1 | accepted for records already in square metres |

The loader writes `area_m2` and `price_per_m2` for every transaction, and
`assessed_rate_npr_per_m2` for every assessed rate. Quoted compound figures
(e.g. `0-5-2-1` ropani-aana-paisa-dam) can be converted with
`khusibu_abm.units.compound_to_m2`; put a single numeric figure in `area` and
the matching unit in `area_unit`.

## What the loader rejects

`khusibu_abm.loader.load_inputs` collects every problem and raises one
`KhusibuInputError` listing them all. It rejects:

- a missing data directory or any of the six files;
- a missing required column, a duplicate or empty column name, or a row with
  the wrong number of cells;
- an empty file or header-only template (templates are not data);
- an empty plot/layer `FeatureCollection` or non-`FeatureCollection` GeoJSON;
- a bad `sale_date` (must be a real `YYYY-MM-DD` date);
- an empty, non-numeric, zero or negative `area`, `price_npr`,
  `road_width_m`, `assessed_rate`, `dist_centre_m` or `dist_river_m`;
- an unknown `area_unit` or `rate_unit`, or a unit such as `sq_ft`;
- a plot geometry that is not `Polygon`/`MultiPolygon`, a non-closed or
  malformed ring, or coordinates outside WGS84 longitude/latitude;
- a missing/empty `plot_id` or `khusibu` value that is not yes/no; duplicate
  `plot_id`s; duplicate assessed rates for one plot and year;
- a bad `price_type` (not `recorded_sale`, `asking`, `valuation` or
  `recalled`), an empty `source_code`, a bad `rate_year`, a bad or duplicate
  price-index year, a zero price index, a bad `area_group`, a missing
  `block_id`, or an `area_group` inconsistent with the `khusibu` flag;
- two transactions for the same plot on the same sale date;
- any `plot_id` in `transactions.csv` or `assessed_rates.csv` that is not in
  `plots.geojson`.

## How to run the check

From the repository root, once the six files are in `data/khusibu/raw/`:

```powershell
.venv\Scripts\python.exe -m khusibu_abm.loader data/khusibu/raw
```

The command prints a summary (plot count, Khusibu plots, transaction count,
sale years, which optional Phase 3 columns are present) and exits 0; on any
problem it prints every problem to stderr and exits 1. A template folder fails
loudly, as it should: the templates are empty headers.

## Templates

`templates/` holds the exact column/field names to copy into `data/khusibu/raw/`:

- `transactions_template.csv` — header only
- `assessed_rates_template.csv` — header only
- `price_index_template.csv` — header only
- `plots_template.geojson` — empty `FeatureCollection` with the required
  property names in its note
- `roads_template.geojson` — empty `FeatureCollection`
- `amenities_template.geojson` — empty `FeatureCollection`

Do not fill templates in place; copy them next to `raw/` and record the
provenance in the register table above.

## Gaps and open questions

- **All six real input files are missing** (plot polygons, Malpot transaction
  records, assessed rates, price index, road layer, amenity layer).
- **Reference definitions still to confirm:** which point is "the centre" for
  `dist_centre_m` (Nayabazar centre versus Kathmandu city centre), which
  Bishnumati River centreline is authoritative, which assessment year the
  rates belong to, and what delimits Khusibu inside the Nayabazar land pooling
  area (the `khusibu` flag source).
- **Licence and permission** for each supplied file are blank until the source
  confirms them; do not publish raw records carrying names or personal data.
- **Small samples:** sales in Khusibu may be few; never fill gaps by
  inventing transactions, prices or plots.
- **The loader fixture is test-only:** it lives inside the test file, is
  named synthetic on purpose, and must never be copied into `raw/` or shown as
  a Khusibu result.

## Rules

- A dataset that is not recorded in this register does not go into a run.
- Never fabricate a Khusibu input, transaction, price or plot; guesses are
  labelled as assumptions in the model, never entered as data.
- Keep raw files untouched; the loader writes nothing to disk.
- When a real file arrives, update its row above (source, collector, date,
  licence, rows/coverage) and add any known gaps before running the loader.
- This study must not import the Kapan model (`src/kapan_abm`); the two
  studies share the website shell only.

## SYNTHETIC market demonstration

The `synthetic/` folder contains 200 invented plots, transactions and assessed
rates, seven roads, six amenities and a manifest. Plot IDs start with `SYN-`.
The coordinates and prices are illustrative. They do not describe observed
Khusibu properties or sales.

Regenerate the inputs and run the paired experiment from the repository root.

```powershell
.venv\Scripts\python.exe -m khusibu_abm.synthetic --out data/khusibu/synthetic
.venv\Scripts\python.exe -m khusibu_abm.loader data/khusibu/synthetic
.venv\Scripts\python.exe -m khusibu_abm.run --seeds 100 --out outputs/khusibu_synthetic
```

The Mesa market uses one seller per plot, fixed buyer budgets, size and
centre preferences, and noisy broker quotes. Sellers anchor reservation
prices to assessed rates using an assumed multiplier. Buyers bargain on one
available plot per round. The proposed open space raises willingness to pay
by up to 20%, declining linearly to zero at 250 m. The CLI accepts
`--bonus`, `--fade-distance`, `--rounds` and `--seed-start` to vary these
assumptions. The same random draws are used in both scenarios for each seed.

The output contains per-seed results, a summary and metadata. Price changes
use plots sold in both scenarios, calculated as a percentage of the baseline
price per square metre. The summary gives the median and percentiles across
per-seed medians for each distance band. Sales counts show how the set of
transactions changes. Competition and matching can affect prices beyond the
bonus radius. All results are SYNTHETIC and uncalibrated.

### SYNTHETIC price learning and listing experiments

The market defaults to all plots listed and price learning off, preserving
the original experiment. Set `listing_rate` to a fraction between 0 and 1
to select a seeded subset of plots. The 10% subset is contained in the
25% subset for the same seed.

With `price_learning=True`, the broker and unsold listed sellers update
after each round. The signal is the log of the sale price divided by the
plot's original reference price, weighted linearly by distance within
`learning_radius_m`. The local log adjustment moves toward that signal by
`learning_speed` each round. It persists when no new nearby sale is observed.
The adjustment multiplies the original broker quotes and seller minimums.
Buyer budgets and the underlying valuation reference remain fixed.

Run the paired experiment from the repository root.

```powershell
.venv\Scripts\python.exe -m khusibu_abm.learning_experiment --seeds 100 --seed-start 1000 --learning-speed 0.25 --learning-radius 150 --out outputs/khusibu_synthetic
```

The summary and per-seed CSVs report fixed distance bands. The
`open_space` comparison measures 20% against 0% bonus within each learning
setting. The `learning` comparison measures learning on against off at each
bonus. Price changes use plots sold in both runs. Sales counts include all
sales in each run. Summary price changes are medians of seed-level medians.
All values are SYNTHETIC and uncalibrated.

### SYNTHETIC numeric personas

`synthetic/personas.json` defines six buyer and six seller profiles. Each
profile contains numeric settings only. Names identify the invented profiles.
A separate seeded random stream assigns profiles approximately evenly across
agents. Buyer budgets are in NPR. Size, centre and open-space weights govern
preferences. Seller minimums are in NPR per square metre and are multiplied
by plot area. Urgency controls how quickly each party moves toward its limit
during bargaining. All settings are illustrative assumptions.

Personas are off by default. Run the paired comparison with

```powershell
.venv\Scripts\python.exe -m khusibu_abm.persona_experiment --seeds 100 --seed-start 1000 --out outputs/khusibu_synthetic
```

The experiment fixes listing rate at 25%, learning on, and fade distance at
250 m. Open-space comparisons use 20% against 0% within each persona setting.
Persona comparisons use personas on against off at each bonus. Price changes
compare plots sold in both runs. Sales counts include all completed sales.
The summary reports the median of seed-level medians and P10–P90 spread.
The market visits buyers sequentially and allows one purchase per buyer.
It does not run an auction or collect competing bids for a plot.
All data, profiles and results are SYNTHETIC.

### EXPERIMENTAL buyer competition

The `buyers_compete` switch remains off by default. This rule sharply reduces
sales because buyers choose simultaneously and losing buyers do not try
another plot in the same round. Buyers can try another plot in a later round.
The resulting sales sample is selective, so competition results are excluded
from website exports and should not be used to estimate the park effect.

Historical competition outputs are archived in `outputs/khusibu_experimental/`.
The experimental runner writes there by default. Keep it separate from the
SYNTHETIC outputs used in the website handoff.
