"""Synthetic land-market experiment using Mesa agents.

All monetary values are NPR. Behavioural parameters are assumptions for a
demonstration and have not been calibrated to Khusibu observations.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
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
    personas: bool = False
    buyers_compete: bool = False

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
        self.urgency = 0.0


class Buyer(mesa.Agent):
    def __init__(self, model, budget, preferred_area, preference):
        super().__init__(model)
        self.budget = budget
        self.preferred_area = preferred_area
        self.preference = preference
        self.purchased = False
        self.attempted = set()
        self.size_weight = 0.22
        self.space_weight = 1.0
        self.urgency = 0.0


class Broker(mesa.Agent):
    def __init__(self, model, news):
        super().__init__(model)
        self.news = news

    def quote(self, seller_index, round_index):
        return self.news[round_index, seller_index]


def bargain(cap: float, reservation: float, quote: float,
            buyer_urgency: float = 0.0, seller_urgency: float = 0.0) -> float | None:
    """Negotiate up to four offers. A sale requires both parties' limits."""
    if cap < reservation:
        return None
    offer = min(cap, quote * 0.92)
    ask = max(reservation, quote * 1.08)
    for _ in range(4):
        if offer >= ask:
            return float(np.clip((offer + ask) / 2, reservation, cap))
        offer += (cap - offer) * (0.55 + 0.2 * buyer_urgency)
        ask -= (ask - reservation) * (0.55 + 0.2 * seller_urgency)
    if offer >= ask:
        return float(np.clip((offer + ask) / 2, reservation, cap))
    return None


def competitive_price(negotiated: float | None, winning_limit: float,
                      runner_up_limit: float | None) -> float | None:
    """Raise a negotiated price to the second buyer's limit when applicable."""
    if negotiated is None:
        return None
    floor = negotiated if runner_up_limit is None else max(negotiated, runner_up_limit)
    return min(winning_limit, floor)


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
        if scenario.personas:
            self._assign_personas(dataset, seed)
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

    def _assign_personas(self, dataset, seed):
        """Assign numeric synthetic profiles with a separate seeded stream."""
        profiles = json.loads((dataset.source_dir / "personas.json").read_text(encoding="utf-8"))
        if profiles.get("label") != "SYNTHETIC":
            raise ValueError("personas must be labelled SYNTHETIC")
        fields = {
            "buyers": {"budget_npr", "size_weight", "centre_weight", "space_weight", "urgency"},
            "sellers": {"minimum_npr_per_m2", "urgency"},
        }
        for role, keys in fields.items():
            entries = profiles.get(role, {})
            if len(entries) != 6:
                raise ValueError("six profiles per role are required")
            for values in entries.values():
                if set(values) != keys or any(
                    isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v)
                    for v in values.values()
                ):
                    raise ValueError("persona settings must be finite numbers with the required fields")
                if any(v < 0 for v in values.values()) or not 0 <= values["urgency"] <= 1:
                    raise ValueError("persona settings must be non-negative and urgency at most 1")
                if role == "buyers" and (values["budget_npr"] <= 0 or values["space_weight"] > 1):
                    raise ValueError("buyer budget must be positive and space weight at most 1")
                if role == "sellers" and values["minimum_npr_per_m2"] <= 0:
                    raise ValueError("seller minimum must be positive")
        rng = np.random.default_rng(np.random.SeedSequence([seed, 31871]))
        def assign(entries, count):
            values = list(entries.values())
            order = rng.permutation(count)
            return [values[int(i) % len(values)] for i in order]
        for buyer, profile in zip(self.buyers, assign(profiles["buyers"], len(self.buyers))):
            buyer.budget = profile["budget_npr"]
            buyer.size_weight = profile["size_weight"]
            buyer.preference = profile["centre_weight"]
            buyer.space_weight = profile["space_weight"]
            buyer.urgency = profile["urgency"]
        for seller, profile in zip(self.sellers, assign(profiles["sellers"], len(self.sellers))):
            seller.reservation = profile["minimum_npr_per_m2"] * seller.area
            seller.urgency = profile["urgency"]

    def _choose_plot(self, buyer, quotes):
        # The buyer's budget stays fixed. Open space changes willingness to pay.
        size_fit = np.abs(np.log(self.areas / buyer.preferred_area))
        valuation = self.reference * np.exp(0.08 - buyer.size_weight * size_fit)
        valuation *= np.exp(-buyer.preference * self.centre_distances / 250)
        amenity_factor = 1 + self.bonuses * buyer.space_weight
        cap = np.minimum(buyer.budget, valuation * amenity_factor)
        eligible = self.available.copy()
        if buyer.attempted:
            eligible[list(buyer.attempted)] = False
        eligible &= cap >= quotes * 0.85
        if not eligible.any():
            return None
        score = np.where(eligible, valuation * amenity_factor / quotes, -np.inf)
        j = int(np.argmax(score))
        return j, float(cap[j])

    def _complete_sale(self, buyer, j, cap, r, runner_up=None):
        seller = self.sellers[j]
        price = bargain(cap, seller.reservation, self.broker.quote(j, r),
                        buyer.urgency, seller.urgency)
        if runner_up is not None:
            price = competitive_price(price, cap, runner_up)
        if price is not None:
            seller.sold_price = price
            seller.sale_round = r + 1
            buyer.purchased = True
            self.available[j] = False

    def step(self):
        if self.round_index >= self.market_config.rounds:
            return
        r = self.round_index
        quotes = self.broker.news[r]
        if self.market_config.buyers_compete:
            # All choices use the same availability snapshot. Each buyer can
            # choose one plot per round. Seeded visit order breaks equal caps.
            groups = {}
            for buyer_index in self.orders[r]:
                buyer = self.buyers[int(buyer_index)]
                if buyer.purchased:
                    continue
                choice = self._choose_plot(buyer, quotes)
                if choice is not None:
                    j, cap = choice
                    buyer.attempted.add(j)
                    groups.setdefault(j, []).append((buyer, cap))
            for j, candidates in groups.items():
                ranked = sorted(candidates, key=lambda item: item[1], reverse=True)
                winner, cap = ranked[0]
                runner_up = ranked[1][1] if len(ranked) > 1 else None
                self._complete_sale(winner, j, cap, r, runner_up)
        else:
            for buyer_index in self.orders[r]:
                buyer = self.buyers[int(buyer_index)]
                if buyer.purchased:
                    continue
                choice = self._choose_plot(buyer, quotes)
                if choice is not None:
                    j, cap = choice
                    buyer.attempted.add(j)
                    self._complete_sale(buyer, j, cap, r)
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
