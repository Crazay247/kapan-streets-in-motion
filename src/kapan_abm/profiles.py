"""Behavioural profiles for the demonstration runs.

Read this before quoting any number produced by these profiles
---------------------------------------------------------------
**These are expert-elicited priors, not estimates.** They exist so that the
demonstration can show the *mechanism* - how lighting, crowding and steps move
pedestrians through Kapan - while the survey that will replace them is still
being designed. Every run that uses them is labelled ``prior:*`` in its output
so it can never be confused with an estimated model.

That is not a disclaimer bolted on afterwards; it is the reason the numbers
below are written as ranges in the method chapter and swept in experiment 02.
A prior with a stated range is honest. A prior dressed up as an estimate is
not.

Where the numbers come from
---------------------------
Each profile carries a ``rationale`` field naming the mechanism and the
literature it follows:

* Filomena & Wozniak (2025) - night-time route choice: agents avoid unlit,
  unfamiliar and uncrowded streets after dark, and prefer busy places because
  the presence of others deters crime. Their model implements this as route
  avoidance rather than as a calibrated coefficient, which is why no published
  point estimate for ``w_unlit`` exists to borrow.
* Cui et al. (2023) - perceived safety is predicted by visible lighting,
  enclosure and activity, with the strongest effects on women.
* Helbing (1995) - speed falls with density; crowding is a cost, not a
  neutral background.

The *magnitudes* below are a reading of those mechanisms, calibrated only so
that the trade-offs they describe are actually visible in a 400 m block. They
are not transferable.

Why a negative crowding weight is not a typo
--------------------------------------------
During the day crowding is a nuisance, so ``w_crowding`` is positive: people
route around a jammed lane. After dark the same crowd is company, so the sign
flips. That is the single most interesting thing this demonstration can show,
and it comes straight from the night-walking literature rather than from
tuning.
"""

from __future__ import annotations

from dataclasses import dataclass

from kapan_abm.route_choice import RoutePreferences

PRIOR = "prior:expert-elicited, replace with vignette survey estimates"


@dataclass(frozen=True)
class Profile:
    """A named behavioural profile plus the reasoning behind its numbers."""

    prefs: RoutePreferences
    rationale: str


PROFILES: dict[str, Profile] = {
    "P0_shortest_path": Profile(
        prefs=RoutePreferences(
            label="P0_shortest_path",
            w_unlit=0.0, w_crowding=0.0, step_penalty_m=0.0,
            source="geometry reference; no behaviour",
        ),
        rationale="Pure distance. The control case: anything that differs from "
                  "this is caused by a behavioural term, not by the network.",
    ),
    "P1_day_ambient": Profile(
        prefs=RoutePreferences(
            label="P1_day_ambient",
            w_unlit=0.15, w_crowding=0.35, w_uphill=0.5, step_penalty_m=45.0,
            source=PRIOR,
        ),
        rationale="Daytime walking. Lighting barely matters in daylight "
                  "(0.15). Crowding is a mild nuisance (0.35) - people step "
                  "around a blocked lane but do not detour a block for it. A "
                  "flight of stairs costs about 45 perceived metres, roughly "
                  "40 seconds of walking. Gradient (prior): w_uphill=0.5, so a "
                  "full 10% climb costs half as far again; descents are free.",
    ),
    "P2_evening_cautious": Profile(
        prefs=RoutePreferences(
            label="P2_evening_cautious",
            w_unlit=0.55, w_crowding=-0.15, w_uphill=0.8, step_penalty_m=45.0,
            source=PRIOR,
        ),
        rationale="After dark, general population. Would walk about half as "
                  "far again to stay on a lit street (0.55), and mildly prefers "
                  "the busy spine over an empty lane (-0.15) - 'eyes on the "
                  "street'. Follows Filomena & Wozniak (2025), conditions 1-2. "
                  "Gradient (prior): w_uphill=0.8 - a loaded evening climb is "
                  "worth detouring around when a flatter lit lane exists.",
    ),
    "P3_evening_avoidant": Profile(
        prefs=RoutePreferences(
            label="P3_evening_avoidant",
            w_unlit=1.10, w_crowding=-0.35, w_uphill=1.0, step_penalty_m=30.0,
            source=PRIOR,
        ),
        rationale="After dark, the 'geography of fear' profile described in "
                  "the proposal: a woman walking alone. Will walk more than "
                  "twice the distance to stay lit (1.10) and actively seeks "
                  "overlooked, busy streets (-0.35). Steps are less of an "
                  "obstacle than darkness (30). Cui et al. (2023) find the "
                  "strongest lighting effects on perceived safety for women. "
                  "Gradient (prior): w_uphill=1.0 - a steep dark climb is "
                  "treated as twice its length, on top of the lighting term.",
    ),
    "P4_mobility_limited": Profile(
        prefs=RoutePreferences(
            label="P4_mobility_limited",
            w_unlit=0.25, w_crowding=0.15, w_uphill=2.5, w_downhill=0.5,
            step_penalty_m=220.0,
            speed_m_per_min=52.0,
            source=PRIOR,
        ),
        rationale="Older person, or anyone walking with a stick or a child: "
                  "about 52 m/min, seven tenths of the design speed. A stepped "
                  "passage is effectively impassable (220 perceived metres, "
                  "about four minutes at that pace), while lighting matters less "
                  "than footing (0.25). Gradient (prior): w_uphill=2.5 and "
                  "w_downhill=0.5 — climbs are by far the strongest gradient "
                  "sensitivity of any profile, and descents cost something too "
                  "(braking with a stick or a child), unlike the P1 prior. This "
                  "profile is what makes the "
                  "stepped-passage scenario a design question rather than a "
                  "routing curiosity.",
    ),
    "P5_evacuation": Profile(
        prefs=RoutePreferences(
            label="P5_evacuation",
            w_unlit=0.0, w_crowding=0.0, step_penalty_m=10.0,
            source=PRIOR,
        ),
        rationale="Emergency egress. Under stress people take the shortest "
                  "route they know; lighting and comfort stop mattering and "
                  "distance dominates. Steps are still a real cost (10), but "
                  "not a deterrent. Gradient (prior): w_uphill=0 - gradient is "
                  "deliberately ignored here, which is exactly the assumption "
                  "a supervisor should question for hillside egress.",
    ),
}


#: Population composition per scenario. Shares must sum to 1.0 - checked in
#: :func:`validate_shares`.
#:
#: The split follows ward-level composition where it can (roughly half the
#: population is female; older people and people with disabilities are a
#: minority) and the behaviour literature where it cannot. It is an assumption
#: and it is reported as one.
SHARES: dict[str, dict[str, float]] = {
    # Midday, mixed trip purposes.
    "day": {
        "P1_day_ambient": 0.62,
        "P2_evening_cautious": 0.18,
        "P3_evening_avoidant": 0.12,
        "P4_mobility_limited": 0.08,
    },
    # After dark. The same population, behaving differently because the street
    # is differently legible - not a different population.
    "night": {
        "P1_day_ambient": 0.12,
        "P2_evening_cautious": 0.45,
        "P3_evening_avoidant": 0.35,
        "P4_mobility_limited": 0.08,
    },
    # Geometry reference: one profile, zero weights.
    "reference": {"P0_shortest_path": 1.0},
    # Emergency egress.
    "evacuation": {"P5_evacuation": 1.0},
    # Lighting intervention, evaluated with the night population.
    "night_after_lighting": {
        "P1_day_ambient": 0.12,
        "P2_evening_cautious": 0.45,
        "P3_evening_avoidant": 0.35,
        "P4_mobility_limited": 0.08,
    },
}


def validate_shares() -> None:
    """Fail loudly if a share set does not sum to one or names a missing profile."""
    for scenario, shares in SHARES.items():
        unknown = set(shares) - set(PROFILES)
        if unknown:
            raise ValueError(f"{scenario}: unknown profiles {sorted(unknown)}")
        total = sum(shares.values())
        if abs(total - 1.0) > 1e-6:
            raise ValueError(f"{scenario}: profile shares sum to {total}, not 1.0")


def resolve(shares: dict[str, float]) -> list[tuple[RoutePreferences, float]]:
    """Turn a share dict into ``(prefs, weight)`` pairs for the model."""
    return [(PROFILES[name].prefs, weight) for name, weight in shares.items()]


validate_shares()
