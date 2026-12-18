# Bounded-rational route choice

Status: implemented as an opt-in model parameter (`choice_noise_m`, default
0 = off). A labelled prior, from a published modelling mechanism, not
calibrated against Kapan data.

## Why

Routing here is perfect-knowledge least-cost (Dijkstra over perceived cost).
Real pedestrians make local decisions with limited foresight:
Wozniak & Dziecielski (2023, Journal of Simulation 17(4), doi:10.1080/17477778.2022.2029594)
model walkers that scan only patches ahead and collect the highest local
value - and their empirical-literature summary notes most people do not
take the shortest route, though they stay close to it.

## Mechanism

At each junction the walker forms the set of passable outgoing lanes with a
finite remaining perceived distance, scores each as

    total = perceived_cost_m(lane) + distance_to_destination(next junction)

and picks one by a softmax `P ∝ exp(-(total - best) / choice_noise_m)`.
The draw uses the model's seeded RNG, so a run is reproducible; at
`choice_noise_m = 0` no random number is drawn and routes equal the
least-cost tree exactly (asserted by tests).

## Parameter register

| Parameter | Value | Source | Status |
|---|---|---|---|
| choice_noise_m | 0.0 default; 10-20 m reasonable for experiments | author (from the logit literature) | prior |
| choice set | outgoing lanes with finite remaining distance | author | rule |
| tie handling | softmax over costs, no hand tie-break | author | rule |

## What it does NOT model

- Learning or memory: the walker does not remember a bad choice next trip.
- Perception of other walkers beyond the cost term already in the model.
- The paper's patch-collection utility (this is a graph, so "patches" are
  lanes and the value is the perceived cost-to-go).

## The turn-back rule (not ported - deliberately)

The paper's agents that stay stuck for 3 ticks turn 180 degrees. In this
model a walker only strands when **no route to the destination exists at
all**: it already finishes its current segment and replans from the far
junction when a lane closes. There is therefore no local dead end to turn
back from - if Dijkstra finds no route, every direction is blocked, so a
180-degree turn would only walk away from the destination. Objects (the
paper's grid barriers) have no analogue either: buildings are absent from
the street graph. If a future version adds partial knowledge (a walker that
believes a closed lane is open), a turn-back rule would become meaningful;
today it would be ritual, so it is documented rather than implemented.

## Verification

`tests/test_bounded_choice.py`: zero noise reproduces the least-cost routes
exactly; with noise, sampled routes still start at the origin and end at the
destination, follow real passable edges, and explore more than one path; the
same seed reproduces the same choices.
