"""Scenario definitions for the Kapan demonstration.

A scenario is a small, explicit bundle: a population mix, a crowding field, a
lighting prior, and (optionally) closed segments. Nothing here draws a figure
or writes a file - that is the job of ``scripts/run_demo.py`` - so a scenario
can be inspected and argued with.

The seven scenarios answer five questions
-----------------------------------------
``reference``          What does the network look like with no behaviour at
                       all? The control: any difference later is caused by a
                       behavioural term, not by the geometry.
``day``                Midday. Who uses which lane when nothing is scarce?
``night``              After dark, same population, same trips, optimistic
                       lighting prior (residential lanes lit).
``night_lighted``      Same night, every passage lit. Intervention under the
                       optimistic prior.
``night_spine``        Same night, pessimistic prior: only the bazaar spine is
                       lit. This is the prior a Kapan resident would
                       recognise, and the one the proposal's argument rests on.
``night_spine_lighted``Same night and prior, every segment lit. The
                       intervention test, and the only difference from
                       ``night_spine``.
``closure``            Midday with the single access lane of the block's three
                       most populated dead ends blocked. A walkability
                       question, not a disaster one: how much of the block
                       depends on one segment?

Why lighting is a *prior* and not a parameter
---------------------------------------------
OSM has no ``lit`` tags in Kapan, so "is this lane lit?" is not in the data.
Rather than pick one answer and hide it, the geometry carries two priors and
the night scenario is run under both. The intervention is then evaluated
against each. A result that holds under both priors is a result; one that only
holds under the optimistic prior is a statement about the prior. Making that
distinction is cheaper than defending a guess.

Crowding is a scenario input
----------------------------
Crowding is the share of a lane's comfortable width that is occupied. It is
set by road class here, not measured, and not produced by the agents
themselves - endogenous congestion would need a feedback loop and a
simultaneous-update decision that this stage does not make. The values are
labelled as assumptions in the report.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Sequence

from kapan_abm.profiles import SHARES, resolve

#: Crowding by road class for a normal weekday. The spine is the bazaar; the
#: passages are the quiet shortcuts. 0.55 means just over half the comfortable
#: width is occupied - busy but passable.
CROWDING_DAY = {
    "spine": 0.55,
    "lane": 0.25,
    "passage": 0.10,
    "steps": 0.10,
    "open_space": 0.30,
}

#: After dark the same lanes carry fewer people. Reducing crowding at night
#: matters for the result: an empty lane is exactly what the safety-seeking
#: profiles are trying to avoid, so the night scenario must not keep daytime
#: crowding or it would double-count the effect.
CROWDING_NIGHT = {
    "spine": 0.30,
    "lane": 0.10,
    "passage": 0.03,
    "steps": 0.03,
    "open_space": 0.15,
}


@dataclass(frozen=True)
class Scenario:
    name: str
    question: str
    shares_key: str
    crowding: dict[str, float] = field(default_factory=dict)
    lighting: str = "class"  # "class" | "spine" | "all"

    def mix(self):
        return resolve(SHARES[self.shares_key])


SCENARIOS: dict[str, Scenario] = {
    "reference": Scenario(
        name="reference",
        question="With no behaviour, which lanes does pure distance use?",
        shares_key="reference",
        crowding={},  # zero everywhere: geometry only
        lighting="class",
    ),
    "day": Scenario(
        name="day",
        question="At midday, how is walking distributed across the block?",
        shares_key="day",
        crowding=CROWDING_DAY,
        lighting="class",
    ),
    "night": Scenario(
        name="night",
        question="After dark, who leaves the unlit lanes, and where do they go? "
                 "(optimistic lighting prior)",
        shares_key="night",
        crowding=CROWDING_NIGHT,
        lighting="class",
    ),
    "night_lighted": Scenario(
        name="night_lighted",
        question="Under the optimistic prior, how much does lighting the "
                 "remaining passages change?",
        shares_key="night_after_lighting",
        crowding=CROWDING_NIGHT,
        lighting="all",
    ),
    "night_spine": Scenario(
        name="night_spine",
        question="After dark with only the bazaar spine lit, what does the "
                 "block look like?",
        shares_key="night",
        crowding=CROWDING_NIGHT,
        lighting="spine",
    ),
    "night_spine_lighted": Scenario(
        name="night_spine_lighted",
        question="If every lane were lit, how much of the night detour "
                 "would disappear?",
        shares_key="night_after_lighting",
        crowding=CROWDING_NIGHT,
        lighting="all",
    ),
    "closure": Scenario(
        name="closure",
        question="If the single way into the block's three most populated "
                 "dead-end lanes is blocked, who can no longer make their trip?",
        shares_key="day",
        crowding=CROWDING_DAY,
        lighting="class",
    ),
}


def apply_scenario(
    network,
    scenario: Scenario,
    *,
    close_edges: Sequence[tuple[str, str]] = (),
) -> dict[str, int]:
    """Write a scenario's street conditions onto a network, in place.

    Called **before** the model is constructed, because a pedestrian plans its
    route at departure. Setting crowding afterwards would leave every plan
    based on the previous scenario's street - a bug that produces plausible
    numbers and a wrong result.

    ``lit`` is always recomputed from a stored prior (``lit_class`` or
    ``lit_spine``), never from the current value, so applying scenarios in a
    different order cannot change the result. Returns a small record of what
    changed, for the run metadata.
    """
    if scenario.lighting not in {"class", "spine", "all"}:
        raise ValueError(f"{scenario.name}: unknown lighting prior {scenario.lighting!r}")

    added_lit = 0
    dark = 0
    for _u, _v, data in network.graph.edges(data=True):
        data["crowding"] = float(scenario.crowding.get(data.get("kind", "lane"), 0.0))

        if scenario.lighting == "all":
            new_lit = True
        elif scenario.lighting == "spine":
            new_lit = bool(data.get("lit_spine", data.get("lit", True)))
        else:
            new_lit = bool(data.get("lit_class", data.get("lit", True)))

        if new_lit and not data.get("lit", True):
            added_lit += 1
        if not new_lit:
            dark += 1
        data["lit"] = new_lit

    closed = 0
    for u, v in close_edges:
        if not network.graph.has_edge(u, v):
            raise SystemExit(f"Scenario {scenario.name}: cannot close {u}-{v}, not a segment.")
        network.graph[u][v]["passable"] = False
        closed += 1

    return {"segments_newly_lit": added_lit, "segments_dark": dark, "segments_closed": closed}
