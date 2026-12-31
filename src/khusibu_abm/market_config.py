"""A5: market behaviour parameters from ``config/khusibu_market.yaml``.

Every parameter carries a recorded source. The ``synthetic_demo``
preset keeps the pre-A5 demonstration behaviour (including the
assessed-rate multiplier, labelled SYNTHETIC demo only). The
``evidence`` preset has no multiplier: reference prices must be
supplied from the hedonic regression (A4).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

PARAMETERS: tuple[str, ...] = (
    "reservation_median",
    "reservation_log_sd",
    "broker_noise_log_sd",
    "budget_log_mean",
    "budget_log_sd",
    "preferred_size_log_sd",
    "centre_preference_low",
    "centre_preference_high",
    "bargain_first_offer_fraction",
    "bargain_first_ask_fraction",
    "bargain_concession",
    "bargain_urgency_bonus",
    "bargain_rounds",
    "valuation_intercept_log",
    "centre_distance_scale_m",
    "eligibility_quote_fraction",
    "buyer_size_weight_default",
    "buyer_space_weight_default",
)


@dataclass(frozen=True)
class MarketParams:
    preset: str
    assessed_multiplier: float | None
    reservation_median: float
    reservation_log_sd: float
    broker_noise_log_sd: float
    budget_log_mean: float
    budget_log_sd: float
    preferred_size_log_sd: float
    centre_preference_low: float
    centre_preference_high: float
    bargain_first_offer_fraction: float
    bargain_first_ask_fraction: float
    bargain_concession: float
    bargain_urgency_bonus: float
    bargain_rounds: int
    valuation_intercept_log: float
    centre_distance_scale_m: float
    eligibility_quote_fraction: float
    buyer_size_weight_default: float
    buyer_space_weight_default: float
    sources: dict[str, str] = field(default_factory=dict)


def default_market_config_path() -> Path:
    """Default market config: ``<repo>/config/khusibu_market.yaml``."""
    return Path(__file__).resolve().parents[2] / "config" / "khusibu_market.yaml"


def _spec(section: dict[str, Any], preset: str, name: str) -> tuple[float, str]:
    spec = section.get(name)
    if not isinstance(spec, dict) or "value" not in spec:
        raise ValueError(f"market config preset {preset!r} is missing parameter {name!r}")
    source = str(spec.get("source", "")).strip()
    if not source:
        raise ValueError(
            f"market config preset {preset!r} parameter {name!r} has no recorded source"
        )
    try:
        return float(spec["value"]), source
    except (TypeError, ValueError) as exc:
        raise ValueError(
            f"market config preset {preset!r} parameter {name!r} has a non-numeric value"
        ) from exc


def load_market_config(
    path: str | Path | None = None, *, preset: str = "synthetic_demo"
) -> MarketParams:
    """Load one preset from the market config YAML, sources included."""
    target = Path(path) if path is not None else default_market_config_path()
    raw = yaml.safe_load(target.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"market config {target} must be a YAML mapping")
    section = raw.get(preset)
    if not isinstance(section, dict):
        available = ", ".join(sorted(str(k) for k in raw))
        raise ValueError(f"unknown market preset {preset!r}; available: {available}")

    values: dict[str, float] = {}
    sources: dict[str, str] = {}
    for name in PARAMETERS:
        values[name], sources[name] = _spec(section, preset, name)

    multiplier: float | None = None
    if preset == "synthetic_demo":
        multiplier, sources["assessed_multiplier"] = _spec(
            section, preset, "assessed_multiplier")

    return MarketParams(
        preset=preset,
        assessed_multiplier=multiplier,
        bargain_rounds=int(values.pop("bargain_rounds")),
        sources=sources,
        **values,
    )
