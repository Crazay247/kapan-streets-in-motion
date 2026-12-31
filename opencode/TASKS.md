# Khusibu tasks, in order

## Already built (do not rebuild)
Loader and unit conversion, five data templates, a labelled synthetic 200-plot dataset, a Mesa seller/buyer/broker market, paired open-space runs, optional price learning and personas, and a studies landing page.

## Known weaknesses to fix
1. `model.py` sets each plot's reference price to assessed rate x 1.9. The market/government gap is what question 1 measures, so it cannot be a fixed input.
2. Reservation (0.88), open-space bonus (20%, 250 m) and buyer preferences are assumptions.
3. `assessed_rates.csv` allows one rate per plot, so change over time cannot be measured.
4. The market needs a rate and a transaction for every plot. Real data will not have that.
5. There is no regression code yet.

## Phase A: can be done now, on synthetic data

### A1. Data schema
- `assessed_rates.csv`: add `rate_year`; unique on (plot_id, rate_year).
- `transactions.csv`: add required `price_type` (recorded_sale, asking, valuation, recalled) and `source_code`.
- `plots.geojson`: add `area_group` (khusibu, other_pooled, non_pooled) and `block_id`. Keep it consistent with the existing `khusibu` flag.
- Add `price_index.csv` (year, index, source) for inflation adjustment.
- Record the pooling start and end years in a config file.
- Update loader, templates, synthetic generator, data README and tests.
Done when: bad or missing values are all listed in one error, and regenerated synthetic data loads.

### A2. Price-gap analysis (question 1)
- `gap.py`: government and market price per m2 by year, period (before, just after, today), area group and price type; nominal and inflation-adjusted; also NPR per aana.
- Report the gap and ratio with sample size. Show "no data" for empty cells; never interpolate.
- Compare pooled with non_pooled change only when both periods exist for both groups.
Done when: tests reproduce hand-calculated values.

### A3. GIS variables
- `features.py`: plot area, shape compactness, road width, corner, distance to river, services and open space, using a projected CRS (UTM 45N, EPSG:32645).
- `sunlight.py`: read `sun_hours` per plot if supplied; otherwise compute from building footprints and heights for stated dates. Without heights, leave it missing.
Done when: distances match a hand-checked example and every variable records its source.

### A4. Hedonic regression (question 2)
- `hedonic.py` with statsmodels: log price per m2 on the A3 variables plus year effects. One price type per model, or price type as a control, stated in the output.
- Robust or block-clustered errors, VIF, residual Moran's I; fit a spatial model if residuals cluster.
- Cross-validate by holding out whole blocks. Compare with a median-price baseline.
- Refuse to fit below 10 observations per predictor and say why.
- Save coefficients, intervals, metrics and data hash to file.
Done when: it recovers known coefficients from a synthetic test.

### A5. Connect the market to evidence
- Move all behaviour numbers to `config/khusibu_market.yaml` with a source field.
- Replace the 1.9 multiplier with predictions from the fitted regression.
- Allow plots without a transaction or a direct rate (use polygon area and a documented rate zone).
- Keep the old settings runnable as a labelled "synthetic demo" preset.
Done when: existing tests pass and no hard-coded price ratio remains in the evidence preset.

### A6. Calibration and validation
- Calibrate on some blocks only; test on others. Report price error against the regression alone and the median baseline.
- Sensitivity runs on every ASSUMPTION value.
Done when: held-out results are saved, including unfavourable ones.

### A7. Scenarios (question 3)
- Baseline, wider road, new service, new open space, river corridor improved or degraded, reduced sunlight.
- Take effect sizes and their intervals from the regression. If an interval includes zero, say so.
- Same 100 seeds for each pair. Report ranges, not single forecasts.
Done when: zero change gives zero difference.

### A8. Figures and method document
- Price over time, price-gap map, price against river distance, coefficient plot, predicted against observed, scenario ranges. Each shows source, sample size and SYNTHETIC if applicable.
- `docs/khusibu_model_odd.md` following the ODD protocol.
- One command that rebuilds all outputs.

## Phase B: needs real data

### B1. Pilot check (person collects, agent reports)
Two to three weeks: aim for 30 current prices and at least one year of pre-pooling government rates. The agent reports coverage by price type, period, block and area group, and what each question can support.
Stop here and agree the scope with the supervisor.

### B2. Real run
Load `data/khusibu/raw/`, run A2 to A8, aiming for 100 or more priced plots. Fill provenance in the data register. Review every result for implausible values before using it.

Fallbacks: no pre-pooling market prices, then compare government rates over time and today's gap only. Too few sales, then model asking prices and say so. Fewer still, then ranked preferences from interviews and an exploratory model.

## Phase C: website and thesis (optional website)

### C1. Khusibu page
Maps, charts and scenario ranges from exported summaries only, with the warning visible. Follow PLAYBOOK.md (asset version, service worker cache, 1440x900 and 390x844 checks). Never publish raw records.

### C2. Thesis support
Draft tables and method text in `docs/thesis/` from saved outputs only. Every number must trace to an output file. Unread sources are marked [UNVERIFIED]. The student writes the interpretation and checks every citation.
