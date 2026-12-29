"""Synthetic land-market experiment using Mesa agents.

All monetary values are NPR. Behavioural parameters are assumptions for a
demonstration and have not been calibrated to Khusibu observations.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

import mesa
import numpy as np
import pandas as pd

from .loader import KhusibuDataset
from .spatial import dataset_origin, geometry_centroid_local, lonlat_to_local


@dataclass(frozen=True)
class MarketScenario:
    open_space_lon: float
    open_space_lat: float
    bonus: float = 0.20
    fade_distance_m: float = 250.0
    rounds: int = 4
    price_learning: bool = False
    learning_speed: float = 0.25
    learning_radius_m: float = 150.0
    listing_rate: float = 1.0

    def __post_init__(self):
        if not (-180 <= self.open_space_lon <= 180 and -90 <= self.open_space_lat <= 90):
            raise ValueError("open-space coordinates must be WGS84 longitude/latitude")
        if not math.isfinite(self.bonus) or self.bonus < 0:
            raise ValueError("bonus must be finite and non-negative")
        if not math.isfinite(self.fade_distance_m) or self.fade_distance_m <= 0:
            raise ValueError("fade distance must be finite and positive")
        if not isinstance(self.rounds, int) or self.rounds < 1:
            raise ValueError("rounds must be a positive integer")
        if not math.isfinite(self.learning_speed) or not 0 <= self.learning_speed <= 1:
            raise ValueError("learning speed must be between 0 and 1")
        if not math.isfinite(self.learning_radius_m) or self.learning_radius_m <= 0:
            raise ValueError("learning radius must be finite and positive")
        if not math.isfinite(self.listing_rate) or not 0 <= self.listing_rate <= 1:
            raise ValueError("listing rate must be between 0 and 1")


class Seller(mesa.Agent):
    def __init__(self, model, plot_id, area, reservation, reference, distance, centre_distance):
        super().__init__(model)
        self.plot_id = plot_id
        self.area = area
        self.reservation = reservation
        self.reference = reference
        self.distance = distance
        self.centre_distance = centre_distance
        self.sold_price = None
        self.sale_round = None


class Buyer(mesa.Agent):
    def __init__(self, model, budget, preferred_area, preference):
        super().__init__(model)
        self.budget = budget
        self.preferred_area = preferred_area
        self.preference = preference
        self.purchased = False
        self.attempted = set()


class Broker(mesa.Agent):
    def __init__(self, model, news):
        super().__init__(model)
        self.news = news

    def quote(self, seller_index, round_index):
        return self.news[round_index, seller_index]


def bargain(cap: float, reservation: float, quote: float) -> float | None:
    """Negotiate up to four offers. A sale requires both parties' limits."""
    if cap < reservation:
        return None
    offer = min(cap, quote * 0.92)
    ask = max(reservation, quote * 1.08)
    for _ in range(4):
        if offer >= ask:
            return float(np.clip((offer + ask) / 2, reservation, cap))
        offer += (cap - offer) * 0.55
        ask -= (ask - reservation) * 0.55
    if offer >= ask:
        return float(np.clip((offer + ask) / 2, reservation, cap))
    return None


class LandMarket(mesa.Model):
    """One seller per plot and one budget-constrained buyer per plot.

    Each market round visits buyers in a seeded order. A buyer ranks available
    plots using size and centre preferences and the broker's quoted price,
    then bargains on one untried plot. A successful buyer and seller exit the
    market. Random draws are made at initialization for paired scenarios.
    """

    def __init__(self, dataset: KhusibuDataset, scenario: MarketScenario, seed: int):
        super().__init__(rng=seed)
        self.market_config = scenario
        self.round_index = 0
        rng = np.random.default_rng(seed)
        plots = sorted(dataset.plots, key=lambda p: p.plot_id)
        rates = dataset.assessed_rates.set_index("plot_id")["assessed_rate_npr_per_m2"]
        transactions = dataset.transactions.groupby("plot_id")["area_m2"].median()
        if not plots or any(p.plot_id not in rates or p.plot_id not in transactions for p in plots):
            raise ValueError("the demonstration market requires an assessed rate and area for every plot")
        origin = dataset_origin(plots)
        sx, sy = lonlat_to_local(scenario.open_space_lon, scenario.open_space_lat, *origin)
        coords = [geometry_centroid_local(p.geometry, *origin) for p in plots]
        cx = float(np.mean([xy[0] for xy in coords]))
        cy = float(np.mean([xy[1] for xy in coords]))
        areas = np.array([float(transactions[p.plot_id]) for p in plots])
        assessed = np.array([float(rates[p.plot_id]) for p in plots])
        reference = assessed * areas * 1.9
        reservations = reference * rng.lognormal(math.log(0.88), 0.09, len(plots))
        n = len(plots)
        news = reference[None, :] * rng.lognormal(-0.5 * 0.10**2, 0.10, (scenario.rounds, n))
        self.broker = Broker(self, news)
        self.sellers = [
            Seller(self, p.plot_id, areas[i], reservations[i], reference[i],
                   math.hypot(coords[i][0] - sx, coords[i][1] - sy),
                   math.hypot(coords[i][0] - cx, coords[i][1] - cy))
            for i, p in enumerate(plots)
        ]
        typical = float(np.median(reference))
        budgets = typical * rng.lognormal(0.02, 0.28, n)
        sizes = float(np.median(areas)) * rng.lognormal(0, 0.18, n)
        preferences = rng.uniform(0.02, 0.12, n)
        self.buyers = [Buyer(self, budgets[i], sizes[i], preferences[i]) for i in range(n)]
        self.orders = [rng.permutation(n) for _ in range(scenario.rounds)]
        self.distances = np.array([s.distance for s in self.sellers])
        self.centre_distances = np.array([s.centre_distance for s in self.sellers])
        self.areas = areas
        self.reference = reference
        self.bonuses = scenario.bonus * np.maximum(0.0, 1.0 - self.distances / scenario.fade_distance_m)
        self.available = np.ones(n, dtype=bool)
        if scenario.listing_rate < 1:
            # Separate stream keeps all other random draws unchanged.
            listing_rng = np.random.default_rng(np.random.SeedSequence([seed, 94731]))
            count = max(1, round(n * scenario.listing_rate)) if scenario.listing_rate else 0
            self.available[:] = False
            self.available[listing_rng.permutation(n)[:count]] = True
        self.listed = self.available.copy()
        if scenario.price_learning:
            xy = np.asarray(coords)
            self.plot_distances = np.linalg.norm(xy[:, None, :] - xy[None, :, :], axis=2)
            self.base_reservations = np.array([s.reservation for s in self.sellers])
            self.base_news = news.copy()
            self.learned_log_factor = np.zeros(n)

    def step(self):
        if self.round_index >= self.market_config.rounds:
            return
        r = self.round_index
        quotes = self.broker.news[r]
        for buyer_index in self.orders[r]:
            buyer = self.buyers[int(buyer_index)]
            if buyer.purchased:
                continue
            # Budget remains fixed across scenarios. The amenity changes
            # willingness to pay, with a linear fade to zero at the radius.
            size_fit = np.abs(np.log(self.areas / buyer.preferred_area))
            valuation = self.reference * np.exp(0.08 - 0.22 * size_fit)
            valuation *= np.exp(-buyer.preference * self.centre_distances / 250)
            cap = np.minimum(buyer.budget, valuation * (1 + self.bonuses))
            eligible = self.available.copy()
            if buyer.attempted:
                eligible[list(buyer.attempted)] = False
            eligible &= cap >= quotes * 0.85
            if not eligible.any():
                continue
            score = np.where(eligible, valuation * (1 + self.bonuses) / quotes, -np.inf)
            j = int(np.argmax(score))
            buyer.attempted.add(j)
            seller = self.sellers[j]
            price = bargain(float(cap[j]), seller.reservation, self.broker.quote(j, r))
            if price is not None:
                seller.sold_price = price
                seller.sale_round = r + 1
                buyer.purchased = True
                self.available[j] = False
        self.round_index += 1
        if self.market_config.price_learning and self.round_index < self.market_config.rounds:
            self._learn_from_sales()

    def _learn_from_sales(self):
        """Update local price levels from sales in the just-completed round.

        Prices are divided by their original plot reference to account for
        differences in plot size and assessed rate. Nearby observations are
        weighted by distance. The learned level moves in log space at the
        configured speed and persists where no new sales are nearby.
        """
        config = self.market_config
        sold = [i for i, s in enumerate(self.sellers) if s.sale_round == self.round_index]
        if sold:
            distances = self.plot_distances[:, sold]
            weights = np.maximum(0.0, 1.0 - distances / config.learning_radius_m)
            totals = weights.sum(axis=1)
            signals = np.log(np.array([self.sellers[i].sold_price for i in sold]) /
                             self.reference[sold])
            observed = totals > 0
            target = (weights[observed] @ signals) / totals[observed]
            self.learned_log_factor[observed] += config.learning_speed * (
                target - self.learned_log_factor[observed])
        factors = np.exp(self.learned_log_factor)
        self.broker.news[self.round_index] = self.base_news[self.round_index] * factors
        for i in np.flatnonzero(self.available):
            self.sellers[i].reservation = float(self.base_reservations[i] * factors[i])

    def results(self) -> pd.DataFrame:
        return pd.DataFrame([
            {"plot_id": s.plot_id, "distance_m": s.distance, "area_m2": s.area,
             "sold": s.sold_price is not None, "price_npr": s.sold_price,
             "price_npr_per_m2": s.sold_price / s.area if s.sold_price is not None else None,
             "sale_round": s.sale_round}
            for s in self.sellers
        ])


def simulate(dataset: KhusibuDataset, scenario: MarketScenario, seed: int) -> pd.DataFrame:
    """Run the configured number of market rounds."""
    model = LandMarket(dataset, scenario, seed)
    for _ in range(scenario.rounds):
        model.step()
    return model.results()
