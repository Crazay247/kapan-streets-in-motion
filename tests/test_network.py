"""Network construction and validation tests.

Expected values are counted by hand from the toy layout: a 3x3 grid at
100 m spacing (12 street segments of 100 m = 1200 m) plus one 45 m mid-block
passage = 1245 m total.
"""

from __future__ import annotations

import networkx as nx
import pytest

from kapan_abm.network import StreetNetwork, build_toy_network, load_from_csv, validate_network


def test_toy_network_shape():
    net = build_toy_network()
    assert net.graph.number_of_nodes() == 9
    assert net.graph.number_of_edges() == 13
    assert nx.is_connected(net.graph)
    # 12 street segments of 100 m = 1200 m, plus the diagonal footpath 141.42 m.
    assert net.total_length_m() == pytest.approx(1200.0 + 100.0 * 2 ** 0.5)


def test_toy_network_has_exactly_one_trade_off_segment():
    """The toy block exists to exercise route choice: exactly one unlit,
    stepped diagonal footpath, 141.42 m, between n01 and n10."""
    net = build_toy_network()
    passages = [
        (u, v, d) for u, v, d in net.graph.edges(data=True) if d.get("kind") == "passage"
    ]
    assert len(passages) == 1
    u, v, data = passages[0]
    assert {u, v} == {"n01", "n10"}
    assert data["length_m"] == pytest.approx(100.0 * 2 ** 0.5)
    assert data["lit"] is False
    assert data["steps"] is True


def test_validate_rejects_disconnected_network():
    g = nx.Graph()
    g.add_edge("A", "B", length_m=10.0)
    g.add_edge("C", "D", length_m=10.0)
    with pytest.raises(ValueError, match="disconnected"):
        validate_network(g)


def test_validate_rejects_zero_length_segment():
    g = nx.Graph()
    g.add_edge("A", "B", length_m=0.0)
    with pytest.raises(ValueError, match="positive plan length"):
        validate_network(g)


def test_passable_graph_excludes_closed_segments():
    """Scenarios read passable_graph; the audit copy of the geometry stays intact."""
    net = build_toy_network()
    baseline = net.passable_graph.number_of_edges()
    net.graph["n01"]["n10"]["passable"] = False
    assert net.passable_graph.number_of_edges() == baseline - 1
    assert net.graph.number_of_edges() == baseline


def test_load_from_csv_round_trip(tmp_path):
    csv = tmp_path / "block.csv"
    csv.write_text(
        "u,v,length_m,u_x,u_y,v_x,v_y,lit,steps,crowding,width_m\n"
        "J1,J2,0,0,0,50,0,yes,no,0.25,4.0\n"      # length derived from coords -> 50
        "J2,J3,60,50,0,50,60,no,true,0,3.0\n",
        encoding="utf-8",
    )
    net = load_from_csv(csv)
    assert net.name == "block"
    assert net.graph["J1"]["J2"]["length_m"] == pytest.approx(50.0)
    assert net.graph["J1"]["J2"]["lit"] is True          # "yes"
    assert net.graph["J1"]["J2"]["steps"] is False       # "no"
    assert net.graph["J2"]["J3"]["lit"] is False
    assert net.graph["J2"]["J3"]["steps"] is True
    assert net.graph["J1"]["J2"]["crowding"] == pytest.approx(0.25)
    assert net.total_length_m() == pytest.approx(110.0)


def test_load_from_csv_reports_missing_columns(tmp_path):
    csv = tmp_path / "bad.csv"
    csv.write_text("u,v,length_m\nA,B,10\n", encoding="utf-8")
    with pytest.raises(ValueError, match="missing required columns"):
        load_from_csv(csv)


def test_street_network_validates_on_construction():
    g = nx.Graph()
    g.add_edge("A", "B", length_m=10.0)
    g.add_edge("C", "D", length_m=10.0)
    with pytest.raises(ValueError):
        StreetNetwork(graph=g, positions={}, name="broken")
