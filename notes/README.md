# Notes index

Short, decision-oriented notes. Each file answers "why is the code like this?"
so that six months from now — or a reviewer — the answer is not buried in a
commit message.

| File | Answers |
|---|---|
| `mechanism_verification_2026-12-19.md` | Which mechanisms actually do something (terrain, blockage, lighting, width) and the numbers that prove it. |
| `impl_route_choice.md` | What the behavioural weights are, where their values come from, and what is still a placeholder. **Read this before touching `route_choice.py`.** |
| `impl_network.md` | How the study block becomes a graph: QGIS digitising, the edge-CSV contract, and the mistakes that silently produce nonsense routes. |

## Convention

- One note per component. Name it `impl_<component>.md`.
- Record the *source* of every number (survey table, paper, assumption) and the
  date. An unsourced number is an assumption and must be labelled as one.
- When a decision is reversed, do not delete the old text — add a dated line
  saying what changed and why. The thesis method chapter can cite these
  decisions directly.
