"""A2 price-gap tests with hand-calculated SYNTHETIC fixture values.

Hand calculations (independent of the code under test):
- KH 1990 recorded sales: 9,000 and 11,000 NPR/m2 -> median 10,000.
- KH 1990 government rates: 5,000 and 5,000 NPR/m2 -> median 5,000.
  Gap = 10,000 - 5,000 = 5,000; ratio = 2.0.
- Price index 1990 = 50, 2024 = 110, base year 2024:
  real market median = 10,000 / 50 * 110 = 22,000 NPR/m2 in 2024 prices.
- Per aana: 10,000 * 31.79606544 = 317,960.6544 NPR/aana.
- NP ratio before: 4,000 / 2,000 = 2.0. NP ratio today: 20,000 / 10,000 = 2.0.
- KH ratio today (recorded only): 50,000 / 22,000 = 2.2727...
  Difference-in-differences (KH change minus NP change) = 0.2727...
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from khusibu_abm.gap import (
    build_period_gap,
    build_yearly_gap,
    main,
    period_for_year,
    pooled_vs_nonpooled_change,
)
from khusibu_abm.loader import StudyConfig, load_inputs

CFG = StudyConfig(pooling_start_year=1995, pooling_end_year=2000, sources=("test",))

TX_HEADER = [
    "plot_id", "sale_date", "area", "area_unit", "road_width_m", "price_npr",
    "price_type", "source_code", "corner", "dist_centre_m", "dist_river_m",
]
TX_ROWS = [
    ["KH1", "1990-01-01", "100", "m2", "6", "900000", "recorded_sale", "malpot", "no", "100", "100"],
    ["KH2", "1990-06-01", "100", "m2", "6", "1100000", "recorded_sale", "malpot", "no", "100", "100"],
    ["KH1", "2024-01-01", "100", "m2", "6", "5000000", "recorded_sale", "malpot", "no", "100", "100"],
    ["KH2", "2024-02-01", "100", "m2", "6", "6000000", "asking", "broker_interview", "no", "100", "100"],
    ["NP1", "1990-01-01", "100", "m2", "6", "400000", "recorded_sale", "malpot", "no", "100", "100"],
    ["NP1", "2024-01-01", "100", "m2", "6", "2000000", "recorded_sale", "malpot", "no", "100", "100"],
    ["OP1", "2024-01-01", "100", "m2", "6", "3000000", "recorded_sale", "malpot", "no", "100", "100"],
]
AS_ROWS = [
    ["KH1", "5000", "m2", "1990"],
    ["KH2", "5000", "m2", "1990"],
    ["KH1", "20000", "m2", "2024"],
    ["KH2", "24000", "m2", "2024"],
    ["NP1", "2000", "m2", "1990"],
    ["NP1", "10000", "m2", "2024"],
    ["OP1", "15000", "m2", "2024"],
]
PI_ROWS = [
    ["1990", "50", "test"],
    ["1998", "80", "test"],
    ["2024", "110", "test"],
]


def _ring(x0):
    return [[x0, 27.73], [x0 + 0.0002, 27.73], [x0 + 0.0002, 27.7302],
            [x0, 27.7302], [x0, 27.73]]


def _plot(pid, kh, group, block, x0):
    return {
        "type": "Feature",
        "properties": {"plot_id": pid, "khusibu": kh, "area_group": group, "block_id": block},
        "geometry": {"type": "Polygon", "coordinates": [_ring(x0)]},
    }


def _write_csv(path, header, rows):
    with path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(header)
        w.writerows(rows)


@pytest.fixture()
def gap_dataset(tmp_path):
    d = tmp_path / "gap_fixture"
    d.mkdir()
    _write_csv(d / "transactions.csv", TX_HEADER, TX_ROWS)
    _write_csv(d / "assessed_rates.csv", ["plot_id", "assessed_rate", "rate_unit", "rate_year"], AS_ROWS)
    _write_csv(d / "price_index.csv", ["year", "index", "source"], PI_ROWS)
    plots = {"type": "FeatureCollection", "features": [
        _plot("KH1", "yes", "khusibu", "B1", 85.31),
        _plot("KH2", "yes", "khusibu", "B1", 85.3103),
        _plot("OP1", "no", "other_pooled", "B2", 85.3106),
        _plot("NP1", "no", "non_pooled", "B3", 85.3109),
    ]}
    (d / "plots.geojson").write_text(json.dumps(plots), encoding="utf-8")
    for name, geom in [
        ("roads.geojson", {"type": "LineString", "coordinates": [[85.31, 27.73], [85.311, 27.7301]]}),
        ("amenities.geojson", {"type": "Point", "coordinates": [85.3104, 27.7301]}),
    ]:
        fc = {"type": "FeatureCollection", "features": [
            {"type": "Feature", "properties": {"name": "test"}, "geometry": geom}]}
        (d / name).write_text(json.dumps(fc), encoding="utf-8")
    return load_inputs(d), d


def test_period_boundaries_from_config():
    assert period_for_year(1994, CFG) == "before"
    assert period_for_year(1995, CFG) == "just_after"
    assert period_for_year(2000, CFG) == "just_after"
    assert period_for_year(2001, CFG) == "today"


def test_yearly_gap_hand_calculated(gap_dataset):
    dataset, _ = gap_dataset
    yearly = build_yearly_gap(dataset, config=CFG)
    row = yearly[(yearly["area_group"] == "khusibu") & (yearly["year"] == 1990)
                 & (yearly["price_type"] == "recorded_sale")].iloc[0]
    assert row["n_market"] == 2
    assert row["market_median_npr_m2"] == pytest.approx(10_000)
    assert row["n_govt"] == 2
    assert row["govt_median_npr_m2"] == pytest.approx(5_000)
    assert row["gap_npr_m2"] == pytest.approx(5_000)
    assert row["ratio"] == pytest.approx(2.0)
    assert row["market_median_real_npr_m2"] == pytest.approx(22_000)
    assert row["gap_real_npr_m2"] == pytest.approx(11_000)
    assert row["market_median_npr_per_aana"] == pytest.approx(10_000 * 31.79606544)
    # No interpolation: no market row is invented for 1998.
    assert not ((yearly["area_group"] == "khusibu") & (yearly["year"] == 1998)).any()


def test_yearly_gap_keeps_price_types_separate(gap_dataset):
    dataset, _ = gap_dataset
    yearly = build_yearly_gap(dataset, config=CFG)
    today = yearly[(yearly["area_group"] == "khusibu") & (yearly["year"] == 2024)]
    recorded = today[today["price_type"] == "recorded_sale"].iloc[0]
    asking = today[today["price_type"] == "asking"].iloc[0]
    assert recorded["market_median_npr_m2"] == pytest.approx(50_000)
    assert asking["market_median_npr_m2"] == pytest.approx(60_000)
    assert recorded["govt_median_npr_m2"] == pytest.approx(22_000)


def test_period_gap_and_pooled_comparison(gap_dataset):
    dataset, _ = gap_dataset
    period = build_period_gap(dataset, config=CFG)
    kh_before = period[(period["area_group"] == "khusibu") & (period["period"] == "before")].iloc[0]
    kh_today = period[(period["area_group"] == "khusibu") & (period["period"] == "today")
                       & (period["price_type"] == "recorded_sale")].iloc[0]
    assert kh_before["ratio"] == pytest.approx(2.0)
    assert kh_today["ratio"] == pytest.approx(50_000 / 22_000)

    comp = pooled_vs_nonpooled_change(period)
    row = comp[comp["price_type"] == "recorded_sale"].iloc[0]
    assert row["status"] == "ok"
    # (50/22 - 2) - (2 - 2) = 0.2727...
    assert row["difference_in_differences"] == pytest.approx(50_000 / 22_000 - 2.0)


def test_pooled_comparison_reports_no_data_without_interpolation(gap_dataset):
    dataset, _ = gap_dataset
    period = build_period_gap(dataset, config=CFG)
    partial = period[~((period["area_group"] == "non_pooled") & (period["period"] == "before"))]
    comp = pooled_vs_nonpooled_change(partial)
    row = comp[comp["price_type"] == "recorded_sale"].iloc[0]
    assert row["status"] == "no_data"
    assert row["difference_in_differences"] != row["difference_in_differences"]  # NaN


def test_gap_cli_writes_labelled_outputs(gap_dataset, tmp_path):
    dataset, folder = gap_dataset
    out = tmp_path / "gap_out"
    assert main(["--data", str(folder), "--out", str(out)]) == 0
    yearly = (out / "yearly_gap.csv").read_text(encoding="utf-8")
    assert "khusibu" in yearly
    meta = json.loads((out / "metadata.json").read_text(encoding="utf-8"))
    assert meta["pooling_start_year"] == 1995
    assert meta["pooling_end_year"] == 2000
    assert "label" in meta
