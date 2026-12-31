"""Land-market experiment using Mesa agents.

All monetary values are NPR. Behavioural parameters live in
``config/khusibu_market.yaml`` with a source each. The default
``synthetic_demo`` preset is a labelled demonstration only; the
``evidence`` preset takes reference prices from the hedonic regression
and never uses an assessed-rate multiplier.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import math

import mesa
import numpy as np
import pandas as pd

from .loader import KhusibuDataset
from .market_config import MarketParams, load_market_config
from .spatial import (
    dataset_origin,
    geometry_area_m2,
    geometry_centroid_local,
    lonlat_to_local,
)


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
    def __init__(self, model, budget, preferred_area, preference,
                 size_weight=0.22, space_weight=1.0):
        super().__init__(model)
        self.budget = budget
        self.preferred_area = preferred_area
        self.preference = preference
        self.purchased = False
        self.attempted = set()
        self.size_weight = size_weight
        self.space_weight = space_weight
        self.urgency = 0.0


class Broker(mesa.Agent):
    def __init__(self, model, news):
        super().__init__(model)
        self.news = news

    def quote(self, seller_index, round_index):
        return self.news[round_index, seller_index]


def bargain(cap: float, reservation: float, quote: float,
            buyer_urgency: float = 0.0, seller_urgency: float = 0.0,
            *, first_offer_fraction: float = 0.92, first_ask_fraction: float = 1.08,
            concession: float = 0.55, urgency_bonus: float = 0.20,
            rounds: int = 4) -> float | None:
    """Negotiate up to ``rounds`` offers. A sale requires both limits.

    Keyword defaults are the synthetic_demo values in
    ``config/khusibu_market.yaml``; LandMarket always passes its loaded
    preset values explicitly.
    """
    if cap < reservation:
        return None
    offer = min(cap, quote * first_offer_fraction)
    ask = max(reservation, quote * first_ask_fraction)
    for _ in range(rounds):
        if offer >= ask:
            return float(np.clip((offer + ask) / 2, reservation, cap))
        offer += (cap - offer) * (concession + urgency_bonus * buyer_urgency)
        ask -= (ask - reservation) * (concession + urgency_bonus * seller_urgency)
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

    def __init__(self, dataset: KhusibuDataset, scenario: MarketScenario, seed: int,
                 *, preset: str = "synthetic_demo", reference_prices=None,
                 market_config: MarketParams | None = None):
        super().__init__(rng=seed)
        self.market_config = scenario
        params = market_config if market_config is not None else load_market_config(preset=preset)
        self.market_params = params
        self.preset = params.preset
        self.round_index = 0
        rng = np.random.default_rng(seed)
        plots = sorted(dataset.plots, key=lambda p: p.plot_id)
        if not plots:
            raise ValueError("the market requires at least one plot")
        origin = dataset_origin(plots)
        sx, sy = lonlat_to_local(scenario.open_space_lon, scenario.open_space_lat, *origin)
        coords = [geometry_centroid_local(p.geometry, *origin) for p in plots]
        cx = float(np.mean([xy[0] for xy in coords]))
        cy = float(np.mean([xy[1] for xy in coords]))

        # Areas: transaction median where present, else polygon area.
        txn_areas: dict[str, float] = {}
        if dataset.transactions is not None and len(dataset.transactions):
            txn_areas = {
                str(k): float(v)
                for k, v in dataset.transactions.groupby("plot_id")["area_m2"].median().items()
            }
        areas_list: list[float] = []
        self.area_sources: dict[str, str] = {}
        for p in plots:
            if p.plot_id in txn_areas:
                areas_list.append(txn_areas[p.plot_id])
                self.area_sources[p.plot_id] = "transaction median area"
            else:
                areas_list.append(float(geometry_area_m2(p.geometry, *origin)))
                self.area_sources[p.plot_id] = "polygon area"
        areas = np.array(areas_list, dtype=float)

        # Latest assessed rate per plot; block-median rate zone fallback.
        latest_rate: dict[str, float] = {}
        latest_year: dict[str, int] = {}
        rates_frame = dataset.assessed_rates
        if rates_frame is not None and len(rates_frame):
            ordered = rates_frame.sort_values("rate_year") if "rate_year" in rates_frame else rates_frame
            for row in ordered.itertuples():
                latest_rate[str(row.plot_id)] = float(row.assessed_rate_npr_per_m2)
                if "rate_year" in rates_frame:
                    latest_year[str(row.plot_id)] = int(row.rate_year)
        block_of = {p.plot_id: str(p.properties.get("block_id", "")) for p in plots}
        block_rates: dict[str, list[float]] = {}
        for pid, value in latest_rate.items():
            if pid in block_of:
                block_rates.setdefault(block_of[pid], []).append(value)
        block_median = {
            block: float(np.median(vals)) for block, vals in block_rates.items() if vals
        }
        overall_median = (
            float(np.median(list(latest_rate.values()))) if latest_rate else math.nan
        )
        assessed_list: list[float] = []
        self.rate_sources: dict[str, str] = {}
        for p in plots:
            if p.plot_id in latest_rate:
                assessed_list.append(latest_rate[p.plot_id])
                year = latest_year.get(p.plot_id)
                self.rate_sources[p.plot_id] = (
                    f"assessed {year}" if year is not None else "assessed rate"
                )
            elif block_of[p.plot_id] in block_median:
                assessed_list.append(block_median[block_of[p.plot_id]])
                self.rate_sources[p.plot_id] = "block median (rate zone)"
            elif math.isfinite(overall_median):
                assessed_list.append(overall_median)
                self.rate_sources[p.plot_id] = "overall median (rate zone)"
            else:
                assessed_list.append(math.nan)
                self.rate_sources[p.plot_id] = "missing"
        assessed = np.array(assessed_list, dtype=float)

        if params.preset == "evidence":
            if reference_prices is None:
                raise ValueError(
                    "evidence preset requires reference_prices (NPR/m2 per plot) "
                    "from the hedonic regression; an assessed-rate multiplier "
                    "is never used here"
                )
            refs = (
                dict(reference_prices.items())
                if hasattr(reference_prices, "items")
                else dict(reference_prices)
            )
            missing_refs = [
                p.plot_id for p in plots
                if p.plot_id not in refs
                or not math.isfinite(float(refs.get(p.plot_id, math.nan)))
                or float(refs.get(p.plot_id, 0)) <= 0
            ]
            if missing_refs:
                raise ValueError(
                    "evidence preset requires a positive reference price per m2 "
                    f"for every plot; missing or invalid: {missing_refs[:5]}"
                    + (f" (+{len(missing_refs) - 5} more)" if len(missing_refs) > 5 else "")
                )
            reference = np.array([float(refs[p.plot_id]) for p in plots]) * areas
        else:
            if params.assessed_multiplier is None or not np.isfinite(assessed).all():
                missing_rates = [
                    p.plot_id for i, p in enumerate(plots) if not math.isfinite(assessed[i])
                ]
                raise ValueError(
                    "synthetic_demo preset requires an assessed rate (or rate-zone "
                    f"fallback) for every plot; missing: {missing_rates[:5]}"
                )
            reference = assessed * areas * params.assessed_multiplier
        reservations = reference * rng.lognormal(
            math.log(params.reservation_median), params.reservation_log_sd, len(plots))
        n = len(plots)
        sd = params.broker_noise_log_sd
        news = reference[None, :] * rng.lognormal(-0.5 * sd**2, sd, (scenario.rounds, n))
        self.broker = Broker(self, news)
        self.sellers = [
            Seller(self, p.plot_id, areas[i], reservations[i], reference[i],
                   math.hypot(coords[i][0] - sx, coords[i][1] - sy),
                   math.hypot(coords[i][0] - cx, coords[i][1] - cy))
            for i, p in enumerate(plots)
        ]
        typical = float(np.median(reference))
        budgets = typical * rng.lognormal(params.budget_log_mean, params.budget_log_sd, n)
        sizes = float(np.median(areas)) * rng.lognormal(0, params.preferred_size_log_sd, n)
        preferences = rng.uniform(
            params.centre_preference_low, params.centre_preference_high, n)
        self.buyers = [
            Buyer(self, budgets[i], sizes[i], preferences[i],
                  size_weight=params.buyer_size_weight_default,
                  space_weight=params.buyer_space_weight_default)
            for i in range(n)
        ]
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
        params = self.market_params
        size_fit = np.abs(np.log(self.areas / buyer.preferred_area))
        valuation = self.reference * np.exp(
            params.valuation_intercept_log - buyer.size_weight * size_fit)
        valuation *= np.exp(
            -buyer.preference * self.centre_distances / params.centre_distance_scale_m)
        amenity_factor = 1 + self.bonuses * buyer.space_weight
        cap = np.minimum(buyer.budget, valuation * amenity_factor)
        eligible = self.available.copy()
        if buyer.attempted:
            eligible[list(buyer.attempted)] = False
        eligible &= cap >= quotes * params.eligibility_quote_fraction
        if not eligible.any():
            return None
        score = np.where(eligible, valuation * amenity_factor / quotes, -np.inf)
        j = int(np.argmax(score))
        return j, float(cap[j])

    def _complete_sale(self, buyer, j, cap, r, runner_up=None):
        seller = self.sellers[j]
        params = self.market_params
        price = bargain(
            cap, seller.reservation, self.broker.quote(j, r),
            buyer.urgency, seller.urgency,
            first_offer_fraction=params.bargain_first_offer_fraction,
            first_ask_fraction=params.bargain_first_ask_fraction,
            concession=params.bargain_concession,
            urgency_bonus=params.bargain_urgency_bonus,
            rounds=params.bargain_rounds,
        )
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


def simulate(dataset: KhusibuDataset, scenario: MarketScenario, seed: int,
             *, preset: str = "synthetic_demo", reference_prices=None,
             market_config: MarketParams | None = None) -> pd.DataFrame:
    """Run the configured number of market rounds."""
    model = LandMarket(dataset, scenario, seed, preset=preset,
                       reference_prices=reference_prices, market_config=market_config)
    for _ in range(scenario.rounds):
        model.step()
    return model.results()
