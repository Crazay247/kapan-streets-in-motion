"""Tests for the optional SYNTHETIC buyer competition rule."""
from pathlib import Path

import pandas as pd
import pytest

from khusibu_abm.competition_experiment import run
from khusibu_abm.loader import load_inputs
from khusibu_abm.model import LandMarket, MarketScenario, competitive_price, simulate

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def inputs():
    data = load_inputs(ROOT / "data/khusibu/synthetic")
    return data, (85.314467013, 27.734909535)


def test_price_floor_and_winner_limit():
    assert competitive_price(None, 130, 120) is None
    assert competitive_price(110, 130, None) == 110
    assert competitive_price(110, 130, 120) == 120
    assert competitive_price(125, 130, 120) == 125
    assert competitive_price(110, 130, 140) == 130


def test_competing_buyers_choose_same_plot(inputs, monkeypatch):
    data, site = inputs
    market = LandMarket(data, MarketScenario(*site, buyers_compete=True), 1000)
    high, low = market.buyers[:2]
    for buyer in market.buyers[2:]:
        buyer.purchased = True
    seller = market.sellers[0]
    seller.reservation = 100
    market.broker.news[0, 0] = 110
    monkeypatch.setattr(market, "_choose_plot",
                        lambda buyer, quotes: (0, 130.0 if buyer is high else 120.0))
    market.step()
    assert high.purchased and not low.purchased
    assert seller.sold_price == pytest.approx(120)
    assert not market.available[0]


def test_default_is_sequential_and_reproducible(inputs):
    data, site = inputs
    default = simulate(data, MarketScenario(*site, price_learning=True), 1000)
    explicit = simulate(data, MarketScenario(*site, price_learning=True, buyers_compete=False), 1000)
    pd.testing.assert_frame_equal(default, explicit)
    config = MarketScenario(*site, buyers_compete=True, personas=True, price_learning=True)
    pd.testing.assert_frame_equal(simulate(data, config, 1000), simulate(data, config, 1000))


def test_comparison_reports_all_settings(inputs):
    data, site = inputs
    per_seed, summary = run(data, site, seeds=[1000])
    assert len(per_seed) == 40
    assert set(summary.label) == {"SYNTHETIC"}
    assert set(summary.comparison) == {"open_space", "competition"}
    assert set(summary.band) == {"0-75", "75-150", "150-250", "250-inf", "all"}
    assert set(summary.personas) == {False, True}
    assert set(summary.competition) == {False, True}
    assert (summary.mean_sales_alternative <= 50).all()
