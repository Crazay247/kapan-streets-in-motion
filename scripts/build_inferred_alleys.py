"""Build a candidate alley layer inferred from the gaps between buildings.

Why this exists
---------------
The simulation network is everything OSM maps inside the study box, and OSM
maps no more: the alleys that Kathmandu residents actually walk through are
largely unmapped.  This script does NOT silently invent them into the model
network.  It proposes them as a **separate, clearly-labelled candidate layer**
so a human can review each one in QGIS (or the 3D viewer) before any of them
can influence a result.

Method
------
In a dense settlement alleys are the corridors left between buildings, so the
medial axis of the free space between footprints approximates them:

1. Rasterise every building footprint at 1 m (EPSG:32645).
2. Euclidean distance to the nearest building = local corridor clearance.
3. Keep only the free pixels whose clearance is inside a narrow band
   (1.0-4.5 m): the middle of a 2-9 m gap is an alley; the middle of a field
   or an open ground is not.
4. Mask out a 3 m buffer around the already-mapped network: this layer must
   add paths, not duplicate the ones we have.
5. Thin the remaining band to a one-pixel skeleton (Zhang-Suen), vectorise it
   into chains, simplify with Douglas-Peucker, and keep chains that are at
   least 10 m long and end near an existing junction.

Every output feature carries ``inferred: true``, the estimated corridor width
(2 x median clearance), and ``osm_nearest_share``: the fraction of the chain
whose nearest building is a real OSM footprint (rather than an ML-inferred
one).  A low share means the corridor may be an artefact of ML footprints and
should be checked against imagery first.

Usage::

    uv run python scripts/build_inferred_alleys.py
    uv run python scripts/build_inferred_alleys.py --show   # also draws the map
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from pyproj import Transformer
from scipy import ndimage

REPO = Path(__file__).resolve().parents[1]
BLOCK_CSV = REPO / "data" / "processed" / "kapan_block.csv"
BLOCK_ATTRS = REPO / "data" / "processed" / "kapan_block.attributes.json"
BUILDINGS = REPO / "website" / "static" / "data" / "buildings.geojson"
OUT_GEOJSON = REPO / "data" / "processed" / "kapan_alleys_inferred.geojson"
OUT_ATTRS = REPO / "data" / "processed" / "kapan_alleys_inferred.attributes.json"
OUT_CSV = REPO / "data" / "processed" / "kapan_alleys_inferred.csv"

UTM = "EPSG:32645"
RES_M = 1.0
MIN_CLEAR_M = 1.0
MAX_CLEAR_M = 4.5
NETWORK_BUFFER_M = 3.0
MIN_CHAIN_M = 10.0
SNAP_M = 8.0
SIMPLIFY_M = 1.0
BOX_MARGIN_M = 5.0


# --------------------------------------------------------------------------
# pure helpers (unit-tested)
# --------------------------------------------------------------------------
def thin(mask: np.ndarray) -> np.ndarray:
    """Zhang-Suen thinning: shrink a binary mask to a one-pixel skeleton."""
    img = np.asarray(mask, dtype=bool).copy()
    while True:
        changed = False
        for step in (0, 1):
            p = np.pad(img, 1)
            p2 = p[:-2, 1:-1]
            p3 = p[:-2, 2:]
            p4 = p[1:-1, 2:]
            p5 = p[2:, 2:]
            p6 = p[2:, 1:-1]
            p7 = p[2:, :-2]
            p8 = p[1:-1, :-2]
            p9 = p[:-2, :-2]
            b = (p2.astype(np.uint8) + p3 + p4 + p5 + p6 + p7 + p8 + p9)
            a = (
                (~p2 & (p3 | p4)).astype(np.uint8)
                + (~p4 & (p5 | p6))
                + (~p6 & (p7 | p8))
                + (~p8 & (p9 | p2))
            )
            if step == 0:
                cond = img & (b >= 2) & (b <= 6) & (a == 1) & ~(p2 & p4 & p6) & ~(p4 & p6 & p8)
            else:
                cond = img & (b >= 2) & (b <= 6) & (a == 1) & ~(p2 & p4 & p8) & ~(p2 & p6 & p8)
            if cond.any():
                img[cond] = False
                changed = True
        if not changed:
            return img


def _neighbours8(r: int, c: int):
    for dr in (-1, 0, 1):
        for dc in (-1, 0, 1):
            if dr or dc:
                yield r + dr, c + dc


def _neighbours4(r: int, c: int):
    yield r - 1, c
    yield r + 1, c
    yield r, c - 1
    yield r, c + 1


def _bridge_diagonals(pixels: set[tuple[int, int]]) -> set[tuple[int, int]]:
    """Make an 8-connected skeleton 4-connected by filling diagonal steps.

    Zhang-Suen output may join two pixels only diagonally.  Walking such a
    skeleton with 4-connectivity would split it into fragments, so insert one
    of the two orthogonal bridge pixels wherever a diagonal has neither.
    """
    pix = set(pixels)

    def degree(p):
        return sum(q in pix for q in _neighbours8(*p))

    changed = True
    while changed:
        changed = False
        for (r, c) in sorted(pix):
            for dr, dc in ((-1, -1), (-1, 1), (1, -1), (1, 1)):
                if (r + dr, c + dc) not in pix:
                    continue
                a, b = (r + dr, c), (r, c + dc)
                if a in pix or b in pix:
                    continue
                pix.add(a if degree(a) >= degree(b) else b)
                changed = True
    return pix


def prune_spurs(pixels: set[tuple[int, int]], max_len: float = 6.0) -> set[tuple[int, int]]:
    """Iteratively remove short dead-end branches from a pixel skeleton.

    The medial axis of building gaps sprouts a short spur at every building
    corner; left in, they cut real corridors into fragments too short to keep.
    ``max_len`` is in pixels (the grid is 1 m).
    """
    pix = _bridge_diagonals(pixels)

    def degree(p):
        return sum(q in pix for q in _neighbours4(*p))

    while True:
        removed = False
        for start in [p for p in sorted(pix) if degree(p) == 1]:
            if start not in pix:
                continue
            path = [start]
            prev, cur = None, start
            while True:
                nxt = [q for q in _neighbours4(*cur) if q in pix and q != prev]
                if len(nxt) != 1:
                    break  # junction (or isolated end)
                nxt = nxt[0]
                if degree(nxt) >= 3:
                    break
                path.append(nxt)
                prev, cur = cur, nxt
                if len(path) > max_len:
                    break
            if len(path) <= max_len:
                for p in path:
                    pix.discard(p)
                removed = True
        if not removed:
            return pix


def skeleton_chains(pixels: set[tuple[int, int]]) -> list[list[tuple[int, int]]]:
    """Split a one-pixel skeleton into chains between nodes (degree != 2).

    Works on 4-connectivity after bridging diagonal steps.  Closed loops (all
    degree 2) become one chain each, ending where it began.
    """
    pixels = _bridge_diagonals(pixels)

    def degree(p):
        return sum((q in pixels) for q in _neighbours4(*p))

    nodes = {p for p in pixels if degree(p) != 2}
    used: set[frozenset] = set()
    chains: list[list[tuple[int, int]]] = []

    def walk(start, first):
        chain = [start, first]
        used.add(frozenset((start, first)))
        prev, cur = start, first
        while cur not in nodes:
            nxt = [q for q in _neighbours4(*cur) if q in pixels and q != prev
                   and frozenset((cur, q)) not in used]
            if not nxt:
                break
            step = nxt[0]
            used.add(frozenset((cur, step)))
            chain.append(step)
            prev, cur = cur, step
        return chain

    for n in sorted(nodes):
        for q in sorted(_neighbours4(*n)):
            if q in pixels and frozenset((n, q)) not in used:
                chains.append(walk(n, q))
    # remaining closed loops
    for p in sorted(pixels):
        for q in sorted(_neighbours4(*p)):
            if q in pixels and frozenset((p, q)) not in used:
                chains.append(walk(p, q))
    return chains


def simplify(points: list[tuple[float, float]], tol: float = SIMPLIFY_M):
    """Douglas-Peucker; keeps both endpoints."""
    if len(points) <= 2:
        return list(points)

    def rdp(pts):
        (x0, y0), (x1, y1) = pts[0], pts[-1]
        dx, dy = x1 - x0, y1 - y0
        norm = math.hypot(dx, dy)
        worst, idx = -1.0, 0
        for i in range(1, len(pts) - 1):
            px, py = pts[i]
            if norm == 0:
                d = math.hypot(px - x0, py - y0)
            else:
                d = abs(dy * px - dx * py + x1 * y0 - y1 * x0) / norm
            if d > worst:
                worst, idx = d, i
        if worst > tol:
            left = rdp(pts[: idx + 1])
            right = rdp(pts[idx:])
            return left[:-1] + right
        return [pts[0], pts[-1]]

    return rdp(list(points))


def polyline_length(points: list[tuple[float, float]]) -> float:
    return sum(math.hypot(x1 - x0, y1 - y0) for (x0, y0), (x1, y1) in zip(points, points[1:]))


# --------------------------------------------------------------------------
# rasterising + vectorising the real data
# --------------------------------------------------------------------------
def rings_of(geojson: dict):
    for feat in geojson["features"]:
        geom = feat["geometry"]
        polys = geom["coordinates"] if geom["type"] == "MultiPolygon" else [geom["coordinates"]]
        for poly in polys:
            yield feat["properties"], poly[0]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--show", action="store_true", help="also render a review PNG")
    args = parser.parse_args(argv)

    import csv

    rows = list(csv.DictReader(BLOCK_CSV.open(encoding="utf-8")))
    attrs = json.loads(BLOCK_ATTRS.read_text(encoding="utf-8"))
    box = attrs["network_box_wgs84"]

    to_utm = Transformer.from_crs("EPSG:4326", UTM, always_xy=True)
    to_wgs = Transformer.from_crs(UTM, "EPSG:4326", always_xy=True)
    xs, ys = zip(*[to_utm.transform(box["west"], box["south"]),
                   to_utm.transform(box["east"], box["south"]),
                   to_utm.transform(box["east"], box["north"]),
                   to_utm.transform(box["west"], box["north"])])
    x0, x1 = min(xs) - BOX_MARGIN_M, max(xs) + BOX_MARGIN_M
    y0, y1 = min(ys) - BOX_MARGIN_M, max(ys) + BOX_MARGIN_M
    w = int(math.ceil((x1 - x0) / RES_M))
    h = int(math.ceil((y1 - y0) / RES_M))
    print(f"grid {w} x {h} at {RES_M} m over {x1 - x0:.0f} x {y1 - y0:.0f} m")

    def to_px(x, y):
        return (x - x0) / RES_M, (y1 - y) / RES_M

    # buildings (UTM metre coordinates in this file)
    buildings = json.loads(BUILDINGS.read_text(encoding="utf-8"))
    bmask_img = Image.new("L", (w, h), 0)
    bd = ImageDraw.Draw(bmask_img)
    id_img = Image.new("I", (w, h), 0)
    id_draw = ImageDraw.Draw(id_img)
    sources = []
    for i, (props, ring) in enumerate(rings_of(buildings)):
        pts = [to_px(x, y) for x, y in ring]
        bd.polygon(pts, fill=1)
        id_draw.polygon(pts, fill=i + 1)
        sources.append(props.get("src", "?"))
    bmask = np.array(bmask_img, dtype=bool)
    ids = np.array(id_img)
    osm_share_total = sum(s in ("d", "l", "a") for s in sources) / max(1, len(sources))
    print(f"buildings: {len(sources)} ({osm_share_total:.0%} real OSM, rest ML-inferred)")

    # clearance to nearest building
    dist, nearest = ndimage.distance_transform_edt(~bmask, sampling=RES_M, return_indices=True)

    # mapped network buffer
    net_img = Image.new("L", (w, h), 0)
    nd = ImageDraw.Draw(net_img)
    for r in rows:
        pts = [(float(r["u_x"]), float(r["u_y"])), (float(r["v_x"]), float(r["v_y"]))]
        if r["geometry"]:
            pts = [tuple(map(float, p.split())) for p in r["geometry"].split(";")]
        nd.line([to_px(x, y) for x, y in pts], fill=1,
                width=max(1, int(round(2 * NETWORK_BUFFER_M / RES_M))))
    netmask = np.array(net_img, dtype=bool)

    band = (dist >= MIN_CLEAR_M) & (dist <= MAX_CLEAR_M) & ~netmask
    print(f"corridor band: {band.sum()} px = {band.sum() * RES_M * RES_M / 1000:.1f} k m2")
    skel = thin(band)
    print(f"skeleton: {int(skel.sum())} px ({skel.sum() * RES_M / 1000:.1f} km)")

    pixels = prune_spurs({(int(r), int(c)) for r, c in zip(*np.nonzero(skel))})
    print(f"after spur pruning: {len(pixels)} px ({len(pixels) * RES_M / 1000:.1f} km)")
    chains = skeleton_chains(pixels)
    print(f"chains before filtering: {len(chains)}")

    # every straight piece of every mapped edge, for projecting an alley end
    net_segments = []
    for r in rows:
        pts = [(float(r["u_x"]), float(r["u_y"])), (float(r["v_x"]), float(r["v_y"]))]
        if r["geometry"]:
            pts = [tuple(map(float, p.split())) for p in r["geometry"].split(";")]
        for a, b in zip(pts, pts[1:]):
            net_segments.append((a[0], a[1], b[0], b[1], r["u"], r["v"]))
    seg_arr = np.array([s[:4] for s in net_segments])

    def project_to_network(p):
        ax, ay, bx, by = seg_arr[:, 0], seg_arr[:, 1], seg_arr[:, 2], seg_arr[:, 3]
        dx, dy = bx - ax, by - ay
        L2 = np.maximum(dx * dx + dy * dy, 1e-9)
        t = np.clip(((p[0] - ax) * dx + (p[1] - ay) * dy) / L2, 0.0, 1.0)
        qx, qy = ax + t * dx, ay + t * dy
        d = np.hypot(qx - p[0], qy - p[1])
        k = int(d.argmin())
        return float(d[k]), (float(qx[k]), float(qy[k])), (net_segments[k][4], net_segments[k][5])

    feats = []
    seen_spans = set()
    for chain in chains:
        pts = [(x0 + (c + 0.5) * RES_M, y1 - (r + 0.5) * RES_M) for r, c in chain]
        simple = simplify(pts)
        length = polyline_length(simple)
        if length < MIN_CHAIN_M:
            continue
        clear = np.array([dist[r, c] for r, c in chain])
        rr = [r for r, _ in chain]
        cc = [c for _, c in chain]
        near_ids = ids[nearest[0][rr, cc], nearest[1][rr, cc]]
        near_src = [sources[int(i) - 1] for i in np.asarray(near_ids).ravel() if int(i) > 0]
        osm_share = (sum(s in ("d", "l", "a") for s in near_src) / len(near_src)) if near_src else 0.0

        connections = []
        for end in (simple[0], simple[-1]):
            d, q, edge = project_to_network(end)
            connections.append((edge, q, d))
        if min(c[2] for c in connections) > SNAP_M:
            continue

        # duplicate span guard: drop a chain covered by an already-kept one
        a, b = simple[0], simple[-1]
        span = tuple(sorted([(round(a[0]), round(a[1])), (round(b[0]), round(b[1]))]))
        if span in seen_spans:
            continue
        seen_spans.add(span)

        # stitch the geometry to the mapped edge it claims to connect to
        geom = list(simple)
        for (edge, q, d), end in zip(connections, (simple[0], simple[-1])):
            if d <= SNAP_M:
                if end == simple[0]:
                    geom.insert(0, q)
                else:
                    geom.append(q)

        coords = [list(to_wgs.transform(x, y)) for x, y in geom]
        feats.append({
            "type": "Feature",
            "geometry": {"type": "LineString", "coordinates": [[round(c[0], 7), round(c[1], 7)] for c in coords]},
            "properties": {
                "inferred": True,
                "method": "medial axis of building gaps",
                "length_m": round(length, 1),
                "width_m": round(2 * float(np.median(clear)), 1),
                "clearance_med_m": round(float(np.median(clear)), 2),
                "osm_nearest_share": round(osm_share, 2),
                "connects": [f"{c[0][0]}-{c[0][1]}" for c in connections if c[2] <= SNAP_M],
                "connect_dist_m": [round(c[2], 1) for c in connections if c[2] <= SNAP_M],
            },
        })

    total = sum(f["properties"]["length_m"] for f in feats)
    widths = sorted(f["properties"]["width_m"] for f in feats)
    shares = sorted(f["properties"]["osm_nearest_share"] for f in feats)
    both = sum(1 for f in feats if len(f["properties"]["connects"]) == 2)
    print(f"kept {len(feats)} chains, {total:.0f} m, "
          f"width median {np.median(widths) if widths else 0:.1f} m, "
          f"{both} connect the network at both ends")

    OUT_GEOJSON.parent.mkdir(parents=True, exist_ok=True)
    doc = {
        "type": "FeatureCollection",
        "attribution": "(c) OpenStreetMap contributors, ODbL 1.0; ML footprints (c) Microsoft, CDLA Permissive 2.0",
        "crs": "EPSG:4326",
        "features": feats,
    }
    OUT_GEOJSON.write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding="utf-8")

    with OUT_CSV.open("w", newline="", encoding="utf-8") as fh:
        field = ["id", "length_m", "width_m", "clearance_med_m", "osm_nearest_share", "connects"]
        wr = csv.DictWriter(fh, fieldnames=field)
        wr.writeheader()
        for i, f in enumerate(feats):
            p = f["properties"]
            wr.writerow({"id": f"I{i + 1:03d}", "length_m": p["length_m"], "width_m": p["width_m"],
                         "clearance_med_m": p["clearance_med_m"], "osm_nearest_share": p["osm_nearest_share"],
                         "connects": ";".join(p["connects"])})

    OUT_ATTRS.write_text(json.dumps({
        "source": "website/static/data/buildings.geojson (OSM + ML footprints) and data/processed/kapan_block.csv",
        "method": (
            "Zhang-Suen skeleton of the free corridor between building footprints; "
            f"clearance band {MIN_CLEAR_M}-{MAX_CLEAR_M} m; {NETWORK_BUFFER_M} m mask around the mapped "
            f"network; chains >= {MIN_CHAIN_M} m; snapped to junctions within {SNAP_M} m; "
            f"{SIMPLIFY_M} m Douglas-Peucker"
        ),
        "crs_compute": UTM,
        "crs_output": "EPSG:4326",
        "count": len(feats),
        "total_length_m": round(total, 1),
        "width_m": {
            "median": round(float(np.median(widths)), 1) if widths else None,
            "p10": round(float(np.percentile(widths, 10)), 1) if widths else None,
            "p90": round(float(np.percentile(widths, 90)), 1) if widths else None,
        },
        "osm_nearest_share_median": round(float(np.median(shares)), 2) if shares else None,
        "connected_both_ends": both,
        "caveats": [
            "Inferred geometry, not surveyed: every feature is a candidate for review, not an observation.",
            "Corridors between ML-inferred footprints may be artefacts; check osm_nearest_share and imagery.",
            "Not loaded by the simulation or the viewer; the model network is unchanged.",
        ],
    }, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {OUT_GEOJSON.relative_to(REPO)}")
    print(f"wrote {OUT_CSV.relative_to(REPO)}")
    print(f"wrote {OUT_ATTRS.relative_to(REPO)}")

    if args.show:
        _render(x0, y0, x1, y1, rows, feats)
    return 0


def _render(x0, y0, x1, y1, rows, feats) -> None:
    """Draw the review map: satellite tiles + mapped network + inferred chains."""
    import urllib.request

    from pyproj import Transformer

    from pyproj import Transformer as T2
    inv = T2.from_crs(UTM, "EPSG:4326", always_xy=True)
    fwd = T2.from_crs("EPSG:4326", UTM, always_xy=True)
    lon0, lat0 = inv.transform(x0, y0)
    lon1, lat1 = inv.transform(x1, y1)

    def world_px(lon, lat, z):
        scale = 256 * (2 ** z)
        s = math.sin(math.radians(lat))
        return ((lon + 180) / 360 * scale,
                (0.5 - math.log((1 + s) / (1 - s)) / (4 * math.pi)) * scale)

    z = 17
    px0, py1 = world_px(lon0, lat0, z)
    px1, py0 = world_px(lon1, lat1, z)
    tx0, tx1 = int(px0 // 256), int(px1 // 256)
    ty0, ty1 = int(py0 // 256), int(py1 // 256)
    img = Image.new("RGB", ((tx1 - tx0 + 1) * 256, (ty1 - ty0 + 1) * 256), (30, 30, 30))
    for tx in range(tx0, tx1 + 1):
        for ty in range(ty0, ty1 + 1):
            url = f"https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{ty}/{tx}"
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            tile = Image.open(urllib.request.urlopen(req, timeout=30)).convert("RGB")
            img.paste(tile, ((tx - tx0) * 256, (ty - ty0) * 256))
    scale = 2
    img = img.resize((img.width * scale, img.height * scale), Image.LANCZOS)
    ox, oy = tx0 * 256, ty0 * 256
    draw = ImageDraw.Draw(img, "RGBA")

    from pyproj import Transformer as T2
    inv = T2.from_crs(UTM, "EPSG:4326", always_xy=True)

    def px(x, y):
        lon, lat = inv.transform(x, y)
        wx, wy = world_px(lon, lat, z)
        return ((wx - ox) * scale, (wy - oy) * scale)

    for r in rows:
        pts = [(float(r["u_x"]), float(r["u_y"])), (float(r["v_x"]), float(r["v_y"]))]
        if r["geometry"]:
            pts = [tuple(map(float, p.split())) for p in r["geometry"].split(";")]
        draw.line([px(x, y) for x, y in pts], fill=(255, 255, 255, 235), width=2)

    for f in feats:
        pts = [px(*fwd.transform(lon, lat)) for lon, lat in f["geometry"]["coordinates"]]
        draw.line(pts, fill=(255, 0, 200, 255), width=3)
        for p in (pts[0], pts[-1]):
            draw.ellipse([p[0] - 4, p[1] - 4, p[0] + 4, p[1] + 4], outline=(255, 255, 255, 255), width=2)

    out = Path(__file__).resolve().parents[1] / "outputs" / "review_alleys_inferred.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    img.save(out)
    print(f"wrote {out.relative_to(REPO)} (white = mapped network, magenta = inferred)")



if __name__ == "__main__":
    raise SystemExit(main())
