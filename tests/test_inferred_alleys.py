"""Unit tests for the pure helpers in scripts/build_inferred_alleys.py."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("build_inferred_alleys", REPO / "scripts" / "build_inferred_alleys.py")
bia = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bia)


def test_thin_reduces_a_square_to_a_thin_skeleton():
    mask = np.zeros((41, 41), dtype=bool)
    mask[5:36, 5:36] = True
    sk = bia.thin(mask)
    assert sk.sum() < mask.sum() / 5
    assert not sk[~mask].any()  # never leaves the original mask
    on = sk.astype(int)
    blocks = on[:-1, :-1] + on[1:, :-1] + on[:-1, 1:] + on[1:, 1:]
    assert blocks.max() <= 3  # no fully-on 2x2 block => one-pixel wide


def test_thin_preserves_a_one_pixel_line():
    mask = np.zeros((20, 20), dtype=bool)
    mask[10, 2:18] = True
    assert np.array_equal(bia.thin(mask), mask)


def test_chains_split_at_junctions():
    pixels = {(10, c) for c in range(5, 16)} | {(r, 10) for r in range(5, 16)}
    chains = bia.skeleton_chains(pixels)
    assert len(chains) == 4
    assert all(len(c) == 6 for c in chains)  # tip -> centre, centre included


def test_chains_handle_a_closed_loop():
    pixels = ({(0, c) for c in range(4)} | {(3, c) for c in range(4)}
              | {(r, 0) for r in range(4)} | {(r, 3) for r in range(4)})
    chains = bia.skeleton_chains(pixels)
    assert len(chains) == 1
    assert chains[0][0] == chains[0][-1]


def test_simplify_keeps_endpoints_and_drops_collinear_points():
    pts = [(0, 0), (1, 0.2), (2, -0.1), (3, 0), (4, 0)]
    out = bia.simplify(pts, tol=1.0)
    assert out[0] == (0, 0) and out[-1] == (4, 0)
    assert len(out) == 2


def test_simplify_keeps_a_real_corner():
    pts = [(0, 0), (1, 0), (2, 0), (2, 1), (2, 2)]
    out = bia.simplify(pts, tol=0.5)
    assert (2, 0) in out


def test_prune_spurs_removes_short_dead_ends():
    # a 15 px trunk with a 4 px spur
    trunk = {(10, c) for c in range(0, 16)}
    spur = {(r, 8) for r in range(6, 10)}
    pruned = bia.prune_spurs(trunk | spur, max_len=6)
    assert not (set(pruned) & spur)
    assert trunk <= pruned


def test_polyline_length():
    assert bia.polyline_length([(0, 0), (3, 4)]) == 5
