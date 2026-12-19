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

The six profiles are demographic archetypes defined by the author for the
thesis question - how different groups (men, women, children, older people,
people with disabilities, sexual minorities) route through the same streets
by day, at night, and under closures. They are model constructs with assumed
population shares, **not** measured behaviour of any real group, and the
magnitudes below are demonstration priors to be replaced by the vignette
survey (see ``notes/impl_route_choice.md`` for the heterogeneity decision).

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

from dataclasses import dataclass, replace

from kapan_abm.route_choice import RoutePreferences

PRIOR = "prior:author-defined archetypes (expert priors), replace with vignette survey estimates"


@dataclass(frozen=True)
class Profile:
    """A named behavioural profile plus the reasoning behind its numbers."""

    prefs: RoutePreferences
    rationale: str


PROFILES: dict[str, Profile] = {
    "P0_male": Profile(
        prefs=RoutePreferences(
            label="P0_male",
            w_unlit=0.20, w_crowding=0.10, w_uphill=0.4, step_penalty_m=20.0,
            source=PRIOR,
        ),
        rationale="Adult male baseline (author-defined prior): direct routes "
                  "with weak detours - lighting is a mild preference (0.20), "
                  "crowds a mild nuisance by day (0.10), stairs cheap (20 "
                  "perceived m), modest uphill sensitivity (0.4). The nearest "
                  "thing to the old geometry reference while still being a "
                  "behavioural profile; replace with survey estimates.",
    ),
    "P1_female": Profile(
        prefs=RoutePreferences(
            label="P1_female",
            w_unlit=1.10, w_crowding=-0.35, w_uphill=1.0, step_penalty_m=30.0,
            source=PRIOR,
        ),
        rationale="Female walker - the 'geography of fear' mechanism in the "
                  "proposal: will walk more than twice the distance to stay "
                  "lit (1.10) and actively seeks overlooked, busy streets "
                  "(-0.35). Steps are less of an obstacle than darkness (30). "
                  "Cui et al. (2023) find the strongest lighting effects on "
                  "perceived safety for women; Filomena & Wozniak (2025) model "
                  "night avoidance of unlit, uncrowded streets. Gradient "
                  "(prior): w_uphill=1.0 - a steep dark climb is treated as "
                  "twice its length, on top of the lighting term.",
    ),
    "P2_child": Profile(
        prefs=RoutePreferences(
            label="P2_child",
            w_unlit=0.15, w_crowding=0.30, w_uphill=0.5, step_penalty_m=25.0,
            speed_m_per_min=60.0,
            source=PRIOR,
        ),
        rationale="Child walking with an adult (accompanied trips assumed - "
                  "the model has no unaccompanied-child claim): slower pace "
                  "(60 m/min), mild crowd sensitivity (0.30), small stair "
                  "penalty (25), weak lighting preference (0.15) because "
                  "route choice is largely the accompanying adult's. "
                  "Demonstration prior only.",
    ),
    "P3_elderly": Profile(
        prefs=RoutePreferences(
            label="P3_elderly",
            w_unlit=0.25, w_crowding=0.15, w_uphill=2.5, w_downhill=0.5,
            step_penalty_m=220.0,
            speed_m_per_min=52.0,
            source=PRIOR,
        ),
        rationale="Older person: about 52 m/min, seven tenths of the design "
                  "speed. A stepped passage is effectively impassable (220 "
                  "perceived metres, about four minutes at that pace), while "
                  "lighting matters less than footing (0.25). Gradient "
                  "(prior): w_uphill=2.5 and w_downhill=0.5 - climbs are the "
                  "strongest gradient sensitivity after the PWD profile, and "
                  "descents cost something too (braking with a stick). This "
                  "profile is what makes the stepped-passage scenario a "
                  "design question rather than a routing curiosity.",
    ),
    "P4_pwd": Profile(
        prefs=RoutePreferences(
            label="P4_pwd",
            w_unlit=0.30, w_crowding=0.35, w_uphill=3.0, w_downhill=0.8,
            step_penalty_m=300.0,
            speed_m_per_min=45.0,
            source=PRIOR,
        ),
        rationale="Person with disability (wheelchair or stick user): "
                  "step-free routing is the dominant constraint (300 perceived "
                  "metres per stepped segment - effectively impassable), "
                  "needs clear width so crowding is a stronger cost (0.35), "
                  "and has the strongest gradient sensitivity of any profile "
                  "(w_uphill=3.0, w_downhill=0.8) at the slowest pace "
                  "(45 m/min). Lighting preference is moderate (0.30). "
                  "Demonstration prior only.",
    ),
    "P5_sexual_minority": Profile(
        prefs=RoutePreferences(
            label="P5_sexual_minority",
            w_unlit=0.70, w_crowding=-0.20, w_uphill=0.6, step_penalty_m=45.0,
            source=PRIOR,
        ),
        rationale="Sexual-minority walker (author-defined demonstration "
                  "prior - no published point estimate exists, so this weight "
                  "set must be replaced by survey/community evidence before "
                  "any claim is quoted): seeks lit, busy, overlooked lanes "
                  "at night (w_unlit=0.70, crowd as safety -0.20, following "
                  "the Filomena & Wozniak night mechanism), with a general-"
                  "population stair cost (45). Labelled prior:* like every "
                  "weight here; not a measured behaviour of any group.",
    ),
}


#: Extension priors (item 1-8 of the 2026-12 behaviour brief): route knowledge,
#: per-trip error, surveillance, width, visibility, fatigue, blockage response,
#: panic crowding. Every one is an author-defined prior like the weights above -
#: none is measured in Kapan - and each defaults to inert in the dataclass, so
#: a profile that does not set it keeps the published baseline.
_EXTENSION_PRIORS: dict[str, dict[str, float]] = {
    #                       surveillance width visibility fatigue knowledge sigma blockage reroute panic
    "P0_male":             {"w_surveillance": 0.30, "w_width": 0.20, "w_visibility": 0.10, "w_fatigue": 0.20,
                            "route_knowledge": 0.85, "route_error_sigma": 0.15, "blockage_tolerance": 0.30,
                            "reroute_speed": 0.90, "panic_crowd": 0.20},
    "P1_female":           {"w_surveillance": 0.80, "w_width": 0.30, "w_visibility": 0.10, "w_fatigue": 0.20,
                            "route_knowledge": 0.85, "route_error_sigma": 0.15, "blockage_tolerance": 0.30,
                            "reroute_speed": 0.85, "panic_crowd": 0.35},
    "P2_child":            {"w_surveillance": 0.50, "w_width": 0.10, "w_visibility": 0.00, "w_fatigue": 0.60,
                            "route_knowledge": 0.50, "route_error_sigma": 0.30, "blockage_tolerance": 0.10,
                            "reroute_speed": 0.60, "panic_crowd": 0.60},
    "P3_elderly":          {"w_surveillance": 0.25, "w_width": 0.50, "w_visibility": 0.05, "w_fatigue": 0.90,
                            "route_knowledge": 0.90, "route_error_sigma": 0.10, "blockage_tolerance": 0.15,
                            "reroute_speed": 0.60, "panic_crowd": 0.50},
    "P4_pwd":              {"w_surveillance": 0.30, "w_width": 1.20, "w_visibility": 0.05, "w_fatigue": 0.60,
                            "route_knowledge": 0.80, "route_error_sigma": 0.10, "blockage_tolerance": 0.05,
                            "reroute_speed": 0.55, "panic_crowd": 0.60,
                            # Usable-width floor (author decision 2026-12-19). The ADA
                            # accessible route needs 0.9 m clear (36 in, 2010 ADA
                            # Standards 403.5.1) and 1.5 m where chairs pass; on an
                            # informal Kapan lane with drains, parked bikes and walls,
                            # 3.0 m is the prior for a lane a wheelchair or stick user
                            # can actually use. A prior, not a code value.
                            # By default the floor is a 4x perceived-length penalty
                            # (1 + 3.0), not an exclusion: a 100 m narrow lane feels
                            # like 400 m, so a detour up to 4x the lane is still
                            # preferred. 4x is an author prior chosen to dominate the
                            # other terms (the largest weight elsewhere is w_unlit 1.1)
                            # without forbidding the lane; the strict case excludes it.
                            "min_lane_width_m": 3.0, "narrow_lane_penalty": 3.0},
    "P5_sexual_minority":  {"w_surveillance": 0.45, "w_width": 0.20, "w_visibility": 0.80, "w_fatigue": 0.20,
                            "route_knowledge": 0.85, "route_error_sigma": 0.20, "blockage_tolerance": 0.30,
                            "reroute_speed": 0.85, "panic_crowd": 0.35},
}
PROFILES = {
    name: Profile(prefs=replace(profile.prefs, **_EXTENSION_PRIORS[name]),
                  rationale=profile.rationale)
    for name, profile in PROFILES.items()
}

#: Share of the escort's influence when a child walks with an adult (prior).
ESCORT_BLEND = 0.6


def escorted(prefs: RoutePreferences) -> RoutePreferences:
    """Blend an accompanied walker toward the escorting adult (a prior).

    Escorted children route closer to adult norms than unescorted ones: their
    own weights count for ``1 - ESCORT_BLEND`` and the adult male baseline for
    the rest, their error is halved, and the pace is the adult's when faster.
    ``accompanied=False`` (the default) returns the same object untouched.
    """
    if not prefs.accompanied:
        return prefs
    adult = PROFILES["P0_male"].prefs
    b = ESCORT_BLEND

    def blend(key: str) -> float:
        return getattr(prefs, key) * (1 - b) + getattr(adult, key) * b

    return replace(
        prefs,
        w_unlit=blend("w_unlit"),
        w_crowding=blend("w_crowding"),
        w_surveillance=blend("w_surveillance"),
        route_error_sigma=prefs.route_error_sigma * (1 - b),
        speed_m_per_min=max(prefs.speed_m_per_min or 0.0,
                            adult.speed_m_per_min or 0.0) or None,
    )


#: Population composition per scenario. Shares must sum to 1.0 - checked in
#: :func:`validate_shares`.
#: The split follows ward-level composition where it can (roughly half the
#: population is female; older people and people with disabilities are a
#: minority) and the behaviour literature where it cannot. It is an assumption
#: and it is reported as one.
SHARES: dict[str, dict[str, float]] = {
    # Midday, mixed trip purposes.
    "day": {
        "P0_male": 0.34,
        "P1_female": 0.34,
        "P2_child": 0.14,
        "P3_elderly": 0.11,
        "P4_pwd": 0.03,
        "P5_sexual_minority": 0.04,
    },
    # After dark. The same population (child share lower at night), behaving
    # differently because the street is differently legible.
    "night": {
        "P0_male": 0.38,
        "P1_female": 0.38,
        "P2_child": 0.04,
        "P3_elderly": 0.11,
        "P4_pwd": 0.05,
        "P5_sexual_minority": 0.04,
    },
    # Reference: the male baseline profile alone (near-direct routing).
    "reference": {"P0_male": 1.0},
    # Emergency egress: the whole population under stress, each profile with
    # its own earthquake behaviour set (panic crowding, re-planning speed).
    "evacuation": {
        "P0_male": 0.34,
        "P1_female": 0.34,
        "P2_child": 0.14,
        "P3_elderly": 0.11,
        "P4_pwd": 0.03,
        "P5_sexual_minority": 0.04,
    },
    # Lighting intervention, evaluated with the night population.
    "night_after_lighting": {
        "P0_male": 0.38,
        "P1_female": 0.38,
        "P2_child": 0.04,
        "P3_elderly": 0.11,
        "P4_pwd": 0.05,
        "P5_sexual_minority": 0.04,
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
    return [(escorted(PROFILES[name].prefs), weight) for name, weight in shares.items()]


validate_shares()
