"""Per-walker behavioural variation.

Every spread here is a labelled expert prior (author-defined), never a
measured distribution - there are no field pedestrian counts. The tests pin
the three promises that make it safe to use next to the published baseline:

1. at ``heterogeneity=0`` nothing is drawn and the baseline stays identical;
2. each profile's variants bracket its prior with the weighted mean preserved;
3. the routing cache stays bounded (a handful of preference sets, not one
   per walker).
"""

import numpy as np
import pytest

from kapan_abm.agents import Pedestrian
from kapan_abm.model import KapanModel
from kapan_abm.profiles import PROFILES, SHARES, resolve
from kapan_abm.variation import (
    ACCOMPANIED_GAP_M,
    ACCOMPANIED_SHARE,
    ACCOMPANIED_SPEED_FACTOR,
    DEVIATIONS,
    LANE_FACTOR,
    LEADER_GAP_M,
    VARIANT_NAMES,
    VARIANT_WEIGHTS,
    build_variants,
    sample_variation,
)

# Captured from the code before heterogeneity existed: with the spread at 0
# the published baseline must not move by a millimetre or an RNG draw.
GOLDEN_SUMMARY = {"arrived": 30, "stranded": 0, "mean_travel_min": 3.151,
                  "p90_travel_min": 5.541, "share_unlit": 0.0728,
                  "segment_entries": 57, "reroutes": 0}
GOLDEN_ROUTES = ["n01>n11", "n12>n02>n01>n00"]
GOLDEN_TRAVEL = [1.349068, 6.723395, 5.512369, 1.623693, 1.300295]


def _golden_model(**kwargs):
    # The golden numbers were captured before the 2026-12 behaviour extension:
    # run them with every extension prior at its inert default so the test
    # still guards bit-identity. A run with the extension priors is a
    # documented, author-approved departure (see the test below).
    from dataclasses import replace
    inert = dict(w_surveillance=0.0, w_width=0.0, w_visibility=0.0, w_fatigue=0.0,
                 route_knowledge=1.0, route_error_sigma=0.0, blockage_tolerance=0.0,
                 reroute_speed=1.0, panic_crowd=0.0, accompanied=False)
    mix = [(replace(p, **inert), w) for p, w in resolve(SHARES["day"])]
    return KapanModel(n_pedestrians=30, profile_mix=mix, rng=11,
                      speed_jitter=0.15, lane_offset=True, substeps=4,
                      pedestrian_interaction=True, step_speed_factor=0.6, **kwargs)


def test_extension_priors_run_and_are_labelled():
    # With the extension priors the run still completes (knowledge restriction
    # never strands, tolerance never breaks closure), and every profile stays
    # labelled as a prior.
    mix = resolve(SHARES["day"])
    for prefs, _w in mix:
        assert prefs.source.startswith("prior:")
    m = KapanModel(n_pedestrians=30, profile_mix=mix, rng=11,
                   speed_jitter=0.15, lane_offset=True, substeps=4,
                   pedestrian_interaction=True, step_speed_factor=0.6)
    m.run_until_clear()
    assert m.summary()["arrived"] == 30


# -- 1. off is the published baseline ---------------------------------------

def test_off_is_the_published_baseline():
    m = _golden_model(heterogeneity=0.0)
    m.run_until_clear()
    s = m.summary()
    assert {k: s[k] for k in GOLDEN_SUMMARY} == GOLDEN_SUMMARY
    assert [a.record()["route"] for a in m._all_pedestrians][:2] == GOLDEN_ROUTES
    assert [round(a.travel_min(), 6) for a in m._all_pedestrians[:5]] == GOLDEN_TRAVEL


def test_default_is_off():
    assert KapanModel(n_pedestrians=3, rng=0).heterogeneity == 0.0


def test_spread_is_validated():
    with pytest.raises(ValueError):
        KapanModel(n_pedestrians=3, heterogeneity=-0.1)
    with pytest.raises(ValueError):
        KapanModel(n_pedestrians=3, heterogeneity=1.5)


# -- 2. variants bracket the prior, mean preserved --------------------------

@pytest.mark.parametrize("name", sorted(PROFILES))
def test_variants_bracket_the_prior_with_mean_preserved(name):
    prior = PROFILES[name].prefs
    variants = build_variants(prior, 0.25)
    assert len(variants) == len(VARIANT_NAMES) == 3
    assert variants[1] == prior  # typical is the prior exactly
    for field, dev in DEVIATIONS.items():
        pv = getattr(prior, field)
        if pv is None or pv == 0:
            continue
        values = [getattr(v, field) for v in variants]
        assert values[0] == pytest.approx(pv * (1 + 0.25 * dev))
        assert values[2] == pytest.approx(pv * (1 - 0.25 * dev))
        mean = sum(w * x for w, x in zip(VARIANT_WEIGHTS, values))
        assert mean == pytest.approx(pv, rel=1e-12)
    # Identity stays the profile label; the variants differ only in weights.
    assert len({v.label for v in variants}) == 1
    assert len({(v.w_unlit, v.w_crowding, v.w_uphill, v.w_downhill,
                 v.step_penalty_m, v.speed_m_per_min) for v in variants}) == 3


def test_zero_spread_builds_no_variants():
    prior = PROFILES["P1_female"].prefs
    assert build_variants(prior, 0.0) == (prior,)


# -- 3. micro-variation: seeded, bounded, group flag ------------------------

def test_sampling_is_seeded_and_micro_ranges_hold():
    prior = PROFILES["P1_female"].prefs
    variants = build_variants(prior, 0.25)
    runs = []
    for seed in (5, 5):
        rng = np.random.default_rng(seed)
        runs.append([sample_variation("P1_female", variants, rng) for _ in range(60)])
    key = lambda vs: [(v.prefs, v.variant, round(v.leader_gap_m, 9),
                       round(v.lane_factor, 9), v.accompanied) for v in vs]
    assert key(runs[0]) == key(runs[1])
    assert len({v.variant for v in runs[0]}) == 3
    for v in runs[0]:
        base_gap = v.leader_gap_m - (ACCOMPANIED_GAP_M if v.accompanied else 0.0)
        assert LEADER_GAP_M[0] <= base_gap <= LEADER_GAP_M[1]
        assert LANE_FACTOR[0] <= v.lane_factor <= LANE_FACTOR[1]


def test_child_is_always_accompanied():
    assert ACCOMPANIED_SHARE["P2_child"] == 1.0
    rng = np.random.default_rng(1)
    variants = build_variants(PROFILES["P2_child"].prefs, 0.25)
    assert all(sample_variation("P2_child", variants, rng).accompanied
               for _ in range(50))


def test_accompanied_walkers_walk_slower():
    m = KapanModel(n_pedestrians=1, rng=0)
    alone = Pedestrian(m, origin="n01", destination="n11", accompanied=False)
    together = Pedestrian(m, origin="n01", destination="n11", accompanied=True)
    assert together._effective_speed_m_per_min() == pytest.approx(
        alone._effective_speed_m_per_min() * ACCOMPANIED_SPEED_FACTOR)


# -- 4. integration: distinct variants, bounded cache, exports --------------

def test_walkers_get_distinct_variants_and_the_cache_stays_bounded():
    m = _golden_model(heterogeneity=0.25)
    allowed = {p for variants in m._variant_cache.values() for p in variants}
    prefs = {a.prefs for a in m._all_pedestrians}
    assert len(prefs) > 1
    assert prefs <= allowed
    assert len(allowed) <= 3 * len(m._profile_choices)
    assert len({a.variant for a in m._all_pedestrians}) > 1


def test_trip_record_exports_the_sampled_parameters():
    m = _golden_model(heterogeneity=0.25)
    row = m._all_pedestrians[0].record()
    for key in ("variant", "leader_gap_m", "lane_factor", "accompanied"):
        assert key in row
    assert row["variant"] in VARIANT_NAMES


def test_variation_is_deterministic_with_every_mechanism_on():
    runs = []
    for _ in range(2):
        m = _golden_model(heterogeneity=0.25)
        m.run_until_clear()
        runs.append((m.summary(), [a.record() for a in m._all_pedestrians]))
    assert runs[0] == runs[1]
