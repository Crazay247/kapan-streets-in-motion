# Khusibu website prompt handoff

Use only the SYNTHETIC sensitivity, learning and persona summaries from
`outputs/khusibu_synthetic/` for the website. Keep the synthetic-data warning
visible with every result.

## Web export allowlist

- `SYNTHETIC_sensitivity_summary.csv`
- `SYNTHETIC_learning_summary.csv`
- `SYNTHETIC_personas_summary.csv`

## EXPERIMENTAL limitation

Buyer competition is off by default and excluded from web exports and controls.
It sharply cuts sales because losing buyers do not try another plot within
the same round. Do not quote the competition results or use them for the
website's park effect. Historical outputs are in `outputs/khusibu_experimental/`.
