"""Download and cache the OSM street network for the Kapan study block.

Why the OSM API and not Overpass
--------------------------------
Every public Overpass mirror failed from this machine on 2026-12-08 (502 /
expired TLS certificate / DNS failure), and `overpass.osm.ch` turned out to be
a Switzerland-only extract that happily returned zero elements for Kathmandu.
The official OSM API (`/api/0.6/map`) answered immediately, and for a block of
this size it is the correct tool: it returns the complete area, not a filtered
subset.

The response is cached as XML so that every figure in the report can be
regenerated offline and against the same snapshot of the map. OSM changes; a
thesis figure must not.

Study area (proposal §8): approximately 27.734 N, 85.357 E — confirmed by
Nominatim as "Kapan, Budhanilkantha-10". The box below is the 10-hectare block
named in the proposal: roughly 350 m east–west by 330 m north–south.

Usage::

    uv run python scripts/fetch_osm.py                # use cache if present
    uv run python scripts/fetch_osm.py --refresh      # force a new download
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
OSM_DIR = REPO / "data" / "raw" / "osm"
CACHE = OSM_DIR / "kapan_block.osm"
META = OSM_DIR / "kapan_block.meta.json"

# west, south, east, north - the order the OSM API expects.
BBOX = (85.3553, 27.7325, 85.3591, 27.7359)

API = "https://api.openstreetmap.org/api/0.6/map"
USER_AGENT = "kapan-abm-thesis/0.1 (MSUrP research; one-off block extract)"


def fetch(bbox: tuple[float, float, float, float]) -> bytes:
    query = urllib.parse.urlencode({"bbox": ",".join(f"{v:.7f}" for v in bbox)})
    url = f"{API}?{query}"
    print(f"  GET {url}")
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=180) as response:
        payload = response.read()
    if not payload.lstrip().startswith(b"<?xml"):
        raise SystemExit(f"Unexpected response (not XML): {payload[:200]!r}")
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh", action="store_true", help="ignore the cache and re-download")
    args = parser.parse_args(argv)

    OSM_DIR.mkdir(parents=True, exist_ok=True)

    if CACHE.exists() and not args.refresh:
        print(f"using cache {CACHE.relative_to(REPO)} ({CACHE.stat().st_size / 1024:.0f} KB)")
    else:
        print(f"downloading Kapan block bbox {BBOX}")
        payload = fetch(BBOX)
        CACHE.write_bytes(payload)
        META.write_text(
            json.dumps(
                {
                    "bbox_osm_api": {
                        "west": BBOX[0], "south": BBOX[1], "east": BBOX[2], "north": BBOX[3]
                    },
                    "centre_wgs84": {
                        "lat": round((BBOX[1] + BBOX[3]) / 2, 6),
                        "lon": round((BBOX[0] + BBOX[2]) / 2, 6),
                    },
                    "source": API,
                    "downloaded_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                    "bytes": len(payload),
                    "attribution": "© OpenStreetMap contributors, ODbL 1.0",
                    "note": "Kapan, Budhanilkantha-10, Kathmandu. Confirmed by Nominatim.",
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"cached {CACHE.relative_to(REPO)} ({len(payload) / 1024:.0f} KB)")

    # Quick inventory so the next step can be sanity-checked before it runs.
    import xml.etree.ElementTree as ET
    from collections import Counter

    root = ET.parse(CACHE).getroot()
    nodes = root.findall("node")
    ways = root.findall("way")
    highways = []
    for way in ways:
        tags = {tag.get("k"): tag.get("v") for tag in way.findall("tag")}
        if "highway" in tags:
            highways.append(tags)

    classes = Counter(tags["highway"] for tags in highways)
    print(f"\n{len(nodes)} nodes, {len(ways)} ways, {len(highways)} highway ways")
    for cls, count in classes.most_common():
        print(f"  {cls:20} {count}")

    tagged_lit = [t for t in highways if "lit" in t]
    tagged_width = [t for t in highways if "width" in t]
    named = [t for t in highways if "name" in t]
    print(
        f"\nattribute coverage: lit {len(tagged_lit)}/{len(highways)}, "
        f"width {len(tagged_width)}/{len(highways)}, name {len(named)}/{len(highways)}"
    )
    if len(tagged_lit) == 0:
        print(
            "  NOTE: no way in this block carries a lit tag. Lighting must therefore be\n"
            "  assumed by road class (documented in notes/impl_network.md) until the field\n"
            "  survey records it lane by lane.",
            file=sys.stderr,
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
