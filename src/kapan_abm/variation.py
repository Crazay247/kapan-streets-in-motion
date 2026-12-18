"""Per-walker behavioural variation: a labelled prior, not a measured one.

Heterogeneity is applied in two layers:

- **Routing-level variants.** Each profile gets three preference sets -
  cautious / typical / bold - spaced symmetrically around its prior. Routing
  trees are cached per preference set, so the cache grows to at most
  ``3 x profiles`` instead of one entry per walker.
- **Micro-variation.** Every walker also samples a leader-following gap, a
  lane-offset factor and an accompanied flag. These cost no routing work.

Every spread below is an author-defined assumption, exactly like the profile
weights (see ``notes/impl_heterogeneity.md``). There are no field pedestrian
counts to estimate them from, so they must stay labelled ``prior`` until
observed data exists. At ``heterogeneity == 0`` nothing is drawn and no
factor changes, so the published baseline stays exactly reproducible.
"""

from __future__ import annotations

from dataclasses import dataclass, replace

from .route_choice import RoutePreferences

#: Variant order and population weights. Symmetric weights with symmetric
#: factors keep the weighted mean exactly at the profile prior.
VARIANT_NAMES: tuple[str, ...] = ("cautious", "typical", "bold")
VARIANT_WEIGHTS: tuple[float, ...] = (0.25, 0.5, 0.25)

#: Relative deviation of each routed field at ``heterogeneity == 1``. The
#: deployed view uses 0.25: lighting +/-25%, crowding +/-10%, stairs and
#: gradients +/-20%, pace +/-10%.
DEVIATIONS: dict[str, float] = {
    "w_unlit": 1.0,
    "w_crowding": 0.4,
    "w_uphill": 0.8,
    "w_downhill": 0.8,
    "step_penalty_m": 0.8,
    "speed_m_per_min": 0.4,
}

#: Micro-variation ranges (metres / factors), enabled when spread > 0.
LEADER_GAP_M: tuple[float, float] = (2.2, 3.3)
LANE_FACTOR: tuple[float, float] = (0.85, 1.15)

#: Share of walkers recorded as accompanied, by profile. The child is always
#: with an adult; the rest are assumptions (real pairing lands with the
#: interaction layer - this flag only shifts pace and spacing).
ACCOMPANIED_SHARE: dict[str, float] = {
    "P0_male": 0.10,
    "P1_female": 0.20,
    "P2_child": 1.00,
    "P3_elderly": 0.25,
    "P4_pwd": 0.10,
    "P5_sexual_minority": 0.15,
}
ACCOMPANIED_SPEED_FACTOR = 0.95
ACCOMPANIED_GAP_M = 0.5


@dataclass(frozen=True)
class WalkerVariation:
    """One walker's sampled behaviour: a variant plus micro-parameters."""

    prefs: RoutePreferences
    variant: str
    leader_gap_m: float
    lane_factor: float
    accompanied: bool


def spread_for(prefs: RoutePreferences, heterogeneity: float) -> float:
    """Total routing spread: the lab's heterogeneity plus per-trip noise.

    Route error is allowed to grow as route knowledge falls (a visitor errs
    more than a resident), but the prior does not force it: at
    ``route_error_sigma == 0`` this is exactly ``heterogeneity``.
    """
    return max(0.0, heterogeneity + prefs.route_error_sigma * (1.5 - prefs.route_knowledge))


def build_variants(
    prefs: RoutePreferences, heterogeneity: float
) -> tuple[RoutePreferences, ...]:
    """Three preference sets bracketing ``prefs``; ``(prefs,)`` when off.

    Fields at zero (or missing, like a profile speed of ``None``) are not
    varied: there is no meaningful +/- of "does not matter".
    """
    if heterogeneity <= 0:
        return (prefs,)
    out: list[RoutePreferences] = []
    for sign in (1, 0, -1):
        changes: dict[str, float] = {}
        for field_name, deviation in DEVIATIONS.items():
            value = getattr(prefs, field_name)
            if value is None or value == 0:
                continue
            changes[field_name] = value * (1.0 + sign * heterogeneity * deviation)
        # The profile label is identity (exports, legend, stats): the variant
        # name travels on the walker record, never in the label.
        out.append(replace(prefs, **changes))
    return tuple(out)


def sample_variation(
    profile_label: str,
    variants: tuple[RoutePreferences, ...],
    rng,
) -> WalkerVariation:
    """Draw one walker's variant and micro-parameters from the model RNG.

    Draw order is part of the reproducibility contract: variant, leader gap,
    lane factor, accompanied. Callers only call this when spread > 0.
    """
    weights = [VARIANT_WEIGHTS[i] for i in range(len(variants))]
    total = sum(weights)
    idx = int(rng.choice(len(variants), p=[w / total for w in weights]))
    leader_gap = float(rng.uniform(*LEADER_GAP_M))
    lane_factor = float(rng.uniform(*LANE_FACTOR))
    accompanied = bool(rng.random() < ACCOMPANIED_SHARE.get(profile_label, 0.10))
    if accompanied:
        leader_gap += ACCOMPANIED_GAP_M
    name = VARIANT_NAMES[idx] if len(variants) == len(VARIANT_NAMES) else "typical"
    return WalkerVariation(
        prefs=variants[idx],
        variant=name,
        leader_gap_m=leader_gap,
        lane_factor=lane_factor,
        accompanied=accompanied,
    )
