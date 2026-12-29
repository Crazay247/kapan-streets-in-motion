"""Tests for SYNTHETIC local price learning and listing rates."""
import numpy as np
import pandas as pd
import pytest

from khusibu_abm.loader import load_inputs
from khusibu_abm.model import LandMarket, MarketScenario, simulate
from khusibu_abm.learning_experiment import run
from khusibu_abm.synthetic import write_synthetic_dataset


@pytest.fixture(scope="module")
def inputs(tmp_path_factory):
    path = tmp_path_factory.mktemp("synthetic_learning")
    generated = write_synthetic_dataset(path)
    return load_inputs(path), generated["manifest"]["open_space_site_lonlat"]


def test_defaults_and_zero_learning_reproduce_original(inputs):
    data, site = inputs
    default = simulate(data, MarketScenario(*site), 1000)
    explicit = simulate(data, MarketScenario(*site, listing_rate=1, price_learning=False), 1000)
    frozen = simulate(data, MarketScenario(*site, price_learning=True, learning_speed=0), 1000)
    pd.testing.assert_frame_equal(default, explicit)
    pd.testing.assert_frame_equal(default, frozen)


def test_listing_subsets_are_seeded_and_nested(inputs):
    data, site = inputs
    small = LandMarket(data, MarketScenario(*site, listing_rate=.10), 1000)
    medium = LandMarket(data, MarketScenario(*site, listing_rate=.25), 1000)
    again = LandMarket(data, MarketScenario(*site, listing_rate=.10), 1000)
    assert small.listed.sum() == 20
    assert medium.listed.sum() == 50
    assert np.all(~small.listed | medium.listed)
    assert np.array_equal(small.listed, again.listed)
    for _ in range(4):
        small.step()
    assert not np.any(small.results()["sold"].to_numpy() & ~small.listed)
    empty = simulate(data, MarketScenario(*site, listing_rate=0), 1000)
    assert not empty.sold.any()


def test_learning_updates_only_nearby_unsold_and_future_quotes(inputs):
    data, site = inputs
    model = LandMarket(data, MarketScenario(*site, price_learning=True,
                       learning_speed=1, learning_radius_m=25), 1000)
    sold = model.sellers[0]
    sold.sold_price = sold.reference * 1.5
    sold.sale_round = 1
    model.available[0] = False
    model.round_index = 1
    near = int(np.flatnonzero((model.plot_distances[0] > 0) & (model.plot_distances[0] < 25))[0])
    far = int(np.flatnonzero(model.plot_distances[0] >= 25)[0])
    original = model.sellers[near].reservation
    model._learn_from_sales()
    assert model.sellers[near].reservation == pytest.approx(original * 1.5)
    assert model.sellers[far].reservation == pytest.approx(model.base_reservations[far])
    assert model.broker.news[1, near] == pytest.approx(model.base_news[1, near] * 1.5)
    assert model.broker.news[1, far] == pytest.approx(model.base_news[1, far])


@pytest.mark.parametrize("kwargs", [
    {"listing_rate": -0.1}, {"listing_rate": 1.1}, {"learning_speed": 1.1},
    {"learning_radius_m": 0}, {"learning_speed": float("nan")},
])
def test_invalid_parameters(kwargs):
    with pytest.raises(ValueError):
        MarketScenario(85, 27, **kwargs)


def test_experiment_reports_bands_and_zero_bonus_learning(inputs):
    data, site = inputs
    per_seed, summary = run(data, site, seeds=[1000])
    assert set(summary.label) == {"SYNTHETIC"}
    assert set(summary.listing_rate) == {.1, .25, 1}
    assert set(summary.band) == {"0-75", "75-150", "150-250", "250-inf", "all"}
    assert set(summary.comparison) == {"open_space", "learning"}
    assert len(per_seed) == 60
    assert (summary.seeds == 1).all()
    assert (summary.mean_sales_alternative >= 0).all()
