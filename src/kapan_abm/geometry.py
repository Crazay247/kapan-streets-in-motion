"""Geometry helpers for continuous movement - arclength along a polyline."""

from __future__ import annotations

from bisect import bisect_right
from typing import Iterable, Sequence

Point = tuple[float, float]


class Polyline:
    """An arclength-parameterised polyline.

    Points are metric ``(x, y)`` pairs. Consecutive duplicates are dropped so
    every leg has a positive length (a zero-length leg would make a heading
    undefined). A single-point polyline is legal and has length 0 - it is a
    junction standing still.
    """

    __slots__ = ("points", "_cum", "length")

    def __init__(self, points: Iterable[Sequence[float]]) -> None:
        pts: list[Point] = []
        for p in points:
            x, y = float(p[0]), float(p[1])
            if pts and pts[-1] == (x, y):
                continue
            pts.append((x, y))
        if not pts:
            raise ValueError("A polyline needs at least one point.")
        self.points: tuple[Point, ...] = tuple(pts)
        cum = [0.0]
        for (x0, y0), (x1, y1) in zip(self.points, self.points[1:]):
            cum.append(cum[-1] + ((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5)
        self._cum: tuple[float, ...] = tuple(cum)
        self.length: float = cum[-1]

    # -- construction ---------------------------------------------------
    @classmethod
    def through(cls, positions, u: str, v: str, data: dict) -> "Polyline":
        """The segment ``u -> v`` as drawn, anchored at both junctions.

        Stored edge geometry is not reliable about its own span: it may be
        stored in either direction and may overshoot or stop short of the
        junctions (OSM ways are split after import). So both junctions are
        projected onto the drawn line, the line is oriented ``u -> v``, the
        window between the two projections is kept, and the exact junction
        points are prepended and appended. Falls back to the straight
        junction-to-junction line when the edge carries no usable geometry.
        """
        straight = cls([positions[u], positions[v]])
        stored = data.get("geometry")
        if not stored or len(stored) < 2:
            return straight
        line = cls(stored)
        su = line.project(*positions[u])
        sv = line.project(*positions[v])
        if sv < su:
            line = line.reversed()
            su, sv = line.length - su, line.length - sv
        if sv - su < 1.0:
            return straight
        clipped = line.sub(su, sv)
        return cls([positions[u], *clipped.points, positions[v]])

    def reversed(self) -> "Polyline":
        return Polyline(reversed(self.points))

    # -- queries --------------------------------------------------------
    def _locate(self, s: float) -> tuple[Point, Point]:
        if self.length <= 0.0:
            return self.points[0], (1.0, 0.0)
        s = min(max(float(s), 0.0), self.length)
        i = min(max(bisect_right(self._cum, s) - 1, 0), len(self.points) - 2)
        a, b = self.points[i], self.points[i + 1]
        leg = self._cum[i + 1] - self._cum[i]
        t = min(max((s - self._cum[i]) / leg, 0.0), 1.0)
        point = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
        heading = ((b[0] - a[0]) / leg, (b[1] - a[1]) / leg)
        return point, heading

    def at(self, s: float) -> Point:
        """Point ``s`` metres along the line (clamped to the ends)."""
        return self._locate(s)[0]

    def heading(self, s: float) -> Point:
        """Unit travel direction ``s`` metres along the line."""
        return self._locate(s)[1]

    def at_fraction(self, f: float) -> tuple[Point, Point]:
        """``(point, heading)`` at share ``f`` of the total arclength."""
        f = min(max(float(f), 0.0), 1.0)
        return self._locate(f * self.length)

    def project(self, x: float, y: float) -> float:
        """Arclength of the point on the line nearest to ``(x, y)``.

        Ties keep the first (lower-s) candidate, so the result is stable.
        """
        best_s, best_d = 0.0, float("inf")
        for i, (a, b) in enumerate(zip(self.points, self.points[1:])):
            dx, dy = b[0] - a[0], b[1] - a[1]
            len2 = dx * dx + dy * dy
            t = 0.0 if len2 <= 0 else min(max(((x - a[0]) * dx + (y - a[1]) * dy) / len2, 0.0), 1.0)
            px, py = a[0] + t * dx, a[1] + t * dy
            d = ((x - px) ** 2 + (y - py) ** 2) ** 0.5
            if d < best_d:
                best_d, best_s = d, self._cum[i] + t * (len2 ** 0.5)
        return best_s

    def sub(self, s0: float, s1: float) -> "Polyline":
        """The piece of the line between arclengths ``s0`` and ``s1``."""
        s0, s1 = sorted((min(max(float(s0), 0.0), self.length),
                         min(max(float(s1), 0.0), self.length)))
        start, _ = self._locate(s0)
        end, _ = self._locate(s1)
        inner = [p for p, c in zip(self.points, self._cum) if s0 < c < s1]
        return Polyline([start, *inner, end])
