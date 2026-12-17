"""Plain 2D Mesa dashboard for the Kapan model.

A local research view of the *same* model the website runs: same network, same
demand, same scenario definitions, same movement mechanisms - drawn flat with
matplotlib instead of three.js.  It never touches the deployed site and is not
part of the Vercel build (the extra lives only in pyproject.toml).

Run it from the repository root (``website`` is a namespace package, so the
import of ``website.server`` needs the root on ``sys.path``)::

    uv sync --extra research
    uv run --extra research solara run app_2d.py

The scenario list is exactly ``kapan_abm.scenarios.SCENARIOS`` (the seven
demonstration scenarios).  The website-only ``all_profiles`` showcase and the
``dusk`` case are not offered here: dusk needs the server's start-minute and
lighting kwargs, and faking them would misrepresent the case.
"""

import solara
from matplotlib.collections import LineCollection
from matplotlib.figure import Figure
from mesa.visualization import SolaraViz, make_plot_component
from mesa.visualization.utils import update_counter

from website import server as web  # reuse the website's network and demand
from kapan_abm.model import KapanModel
from kapan_abm.scenarios import SCENARIOS, apply_scenario

#: Continuous-movement mechanisms, mirrored from ``_reset_model`` in
#: ``website/server.py`` so this research view behaves like the deployed demo.
#: All are labelled priors (see notes/impl_movement.md); the published
#: baseline runs with them off.
MOVEMENT_FLAGS = dict(
    lane_offset=True,
    speed_jitter=0.15,
    pedestrian_interaction=True,
    substeps=4,
    step_speed_factor=0.6,
)


class Kapan2D(KapanModel):
    def __init__(self, scenario="day", trips=1200, seed=0):
        network = web._fresh_network()
        spec = SCENARIOS[scenario]
        closed = [tuple(p) for p in web.CLOSURE_SEGMENTS] if scenario == "closure" else []
        apply_scenario(network, spec, close_edges=closed)
        super().__init__(
            network=network, trips=web.STATE.trips(int(trips)),
            profile_mix=spec.mix(), rng=int(seed),
            **MOVEMENT_FLAGS,
        )


@solara.component
def StreetMap(model):
    update_counter.get()  # redraw after every step
    fig = Figure(figsize=(8, 8))
    ax = fig.subplots()
    lines = [model.segment_polyline(u, v).points for u, v in model.graph.edges()]
    ax.add_collection(LineCollection(lines, colors="0.75", linewidths=0.8))
    walkers = [a for a in model.agents if not a.arrived and not a.stranded]
    for label in sorted({a.prefs.label for a in walkers}):
        xy = [a.pos_xy for a in walkers if a.prefs.label == label]
        ax.scatter(*zip(*xy), s=8, label=label)
    if walkers:
        ax.legend(loc="upper right", fontsize=8)
    ax.autoscale()
    ax.set_aspect("equal")
    ax.set_axis_off()
    ax.set_title(f"t = {model.clock_min:.0f} min")
    solara.FigureMatplotlib(fig)


params = {
    "scenario": {"type": "Select", "label": "Scenario", "value": "day",
                 "values": list(SCENARIOS)},
    "trips": {"type": "SliderInt", "label": "Trips", "value": 1200,
              "min": 100, "max": 2000, "step": 100},
    # Origin-destination pairs are fixed by the shared OD seed; this seed only
    # changes the seeded route-choice randomness and speed jitter.
    "seed": {"type": "InputText", "label": "Route seed", "value": 0},
}

page = SolaraViz(
    Kapan2D(),
    components=[StreetMap, make_plot_component(["active", "arrived"])],
    model_params=params,
    name="Kapan pedestrian model",
)
page
