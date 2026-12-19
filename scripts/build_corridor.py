"""
Build ``data/corridor.json``: the Mumbai-Pune Expressway as two directed carriageways.

    python -m scripts.build_corridor            # uses cached responses in data/cache/ when present
    python -m scripts.build_corridor --refresh  # re-fetch from Overpass

Order of preference:
  1. OpenStreetMap via the Overpass API (the same service OSMnx queries), highway=motorway
     ways in a bounding box, built into a directed graph; shortest directed path
     Kalamboli -> Kiwale is the Pune-bound carriageway, Kiwale -> Kalamboli the Mumbai-bound one.
  2. OSRM public server, full geometry, A->B and B->A. (Fallback; see STATUS.md if used.)

Each carriageway is resampled every 100 m with chainage in km. Chainage is measured along
the Pune-bound line from Kalamboli (km 0); the Mumbai-bound carriageway uses the same
chainage axis (each 100 m station is projected onto the Mumbai-bound line) and is travelled
in decreasing chainage. Responses are cached under data/cache/ so the demo runs offline.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import networkx as nx
from shapely.geometry import LineString, Point

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CACHE = DATA / "cache"
OUT = DATA / "corridor.json"

MIRRORS = ["https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter",
           "https://overpass.kumi.systems/api/interpreter"]
UA = {"User-Agent": "road-safety-hackathon-poc/0.1 (educational)", "Accept": "application/json"}
BBOX = (18.55, 72.95, 19.12, 73.95)  # south, west, north, east
KALAMBOLI = (19.0157, 73.1059)  # Mumbai end (Panvel side)
KIWALE = (18.6583, 73.7389)  # Pune end (Kiwale / Dehu Road)
LAT0, LON0 = 18.8, 73.4
KX, KY = 111_320 * math.cos(math.radians(LAT0)), 110_574


def to_xy(lat: float, lon: float) -> Tuple[float, float]:
    return (lon - LON0) * KX, (lat - LAT0) * KY


def to_ll(x: float, y: float) -> Tuple[float, float]:
    return y / KY + LAT0, x / KX + LON0


def overpass(name: str, query: str, refresh: bool) -> Optional[dict]:
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / f"{name}.json"
    if f.exists() and not refresh:
        return json.loads(f.read_text(encoding="utf-8"))
    for attempt in range(3):
        for url in MIRRORS:
            try:
                req = urllib.request.Request(url, data=urllib.parse.urlencode({"data": query}).encode(), headers=UA)
                data = json.load(urllib.request.urlopen(req, timeout=120))
                f.write_text(json.dumps(data), encoding="utf-8")
                print(f"  fetched {name} from {url} ({len(data.get('elements', []))} elements)")
                return data
            except Exception as exc:  # noqa: BLE001
                print(f"  {name}: {url} failed ({type(exc).__name__}: {exc})")
        time.sleep(4 * (attempt + 1))
    return None


def osm_carriageways(refresh: bool):
    s, w, n, e = BBOX
    q = f'[out:json][timeout:120];way["highway"="motorway"]({s},{w},{n},{e});out geom tags;'
    data = overpass("motorways", q, refresh)
    if not data or not data.get("elements"):
        return None
    ways = [el for el in data["elements"] if el.get("geometry")]

    def is_exp(t: dict) -> bool:
        txt = " ".join(str(t.get(k, "")) for k in ("name", "ref", "official_name", "name:en")).lower()
        return any(k in txt for k in ("mumbai", "pune", "yashwantrao", "ne 4", "ne4", "ne-4", "expressway"))

    for label, subset in (("expressway-tagged ways", [x for x in ways if is_exp(x.get("tags", {}))]), ("all motorway ways", ways)):
        if not subset:
            continue
        g = nx.DiGraph()
        for el in subset:
            geom, tags = el["geometry"], el.get("tags", {})
            ow = tags.get("oneway", "yes")
            pts = [(p["lat"], p["lon"]) for p in geom]
            fwd = ow != "-1"
            back = ow in ("no", "-1")
            for a, b in zip(pts, pts[1:]):
                xa, xb = to_xy(*a), to_xy(*b)
                d = math.dist(xa, xb)
                if fwd:
                    g.add_edge(a, b, w=d)
                if back:
                    g.add_edge(b, a, w=d)
        near = lambda p, r: [n_ for n_ in g.nodes if math.dist(to_xy(*n_), to_xy(*p)) < r]  # noqa: E731
        for radius in (1500, 3000, 6000):
            starts, ends = near(KALAMBOLI, radius), near(KIWALE, radius)
            if not starts or not ends:
                continue
            for a, b, tag in ((starts, ends, "pune_bound"), (ends, starts, "mumbai_bound")):
                g.add_node("SRC"); g.add_node("SNK")
                for x in a:
                    g.add_edge("SRC", x, w=0)
                for x in b:
                    g.add_edge(x, "SNK", w=0)
                try:
                    path = nx.shortest_path(g, "SRC", "SNK", weight="w")[1:-1]
                except nx.NetworkXNoPath:
                    path = None
                g.remove_node("SRC"); g.remove_node("SNK")
                if tag == "pune_bound":
                    pune = path
                else:
                    mumbai = path
            if pune and mumbai:
                lp, lm = path_len(pune), path_len(mumbai)
                shared = len(set(pune) & set(mumbai))
                print(f"  OSM ({label}, radius {radius} m): pune_bound {lp/1000:.1f} km, mumbai_bound {lm/1000:.1f} km, shared nodes {shared}")
                if 80_000 < lp < 110_000 and 80_000 < lm < 110_000 and shared < 20:
                    return pune, mumbai
    return None


def path_len(path) -> float:
    return sum(math.dist(to_xy(*a), to_xy(*b)) for a, b in zip(path, path[1:]))


def osrm_full(a, b) -> Optional[List[Tuple[float, float]]]:
    url = (f"https://router.project-osrm.org/route/v1/driving/{a[1]:.5f},{a[0]:.5f};{b[1]:.5f},{b[0]:.5f}"
           "?overview=full&geometries=geojson")
    try:
        d = json.load(urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=40))
        return [(c[1], c[0]) for c in d["routes"][0]["geometry"]["coordinates"]]
    except Exception as exc:  # noqa: BLE001
        print(f"  OSRM failed ({type(exc).__name__}: {exc})")
        return None


def fallback_carriageways():
    print("  falling back to OSRM")
    p, m = osrm_full(KALAMBOLI, KIWALE), osrm_full(KIWALE, KALAMBOLI)
    if p and m:
        return p, m, "osrm_full"
    raise SystemExit("No network: OSM and OSRM both failed. Run once with a connection (see STATUS.md).")


def resample(line_xy: LineString, step: float) -> List[Tuple[float, float]]:
    n = int(line_xy.length // step)
    return [line_xy.interpolate(i * step).coords[0] for i in range(n + 1)] + [line_xy.coords[-1]]


def junctions(refresh: bool, ref_line: LineString) -> Tuple[List[dict], str]:
    s, w, n, e = BBOX
    q = f'[out:json][timeout:90];node["highway"="motorway_junction"]({s},{w},{n},{e});out;'
    data = overpass("junctions", q, refresh)
    out = []
    if data:
        for el in data.get("elements", []):
            if "lat" not in el:
                continue
            p = Point(*to_xy(el["lat"], el["lon"]))
            d = ref_line.distance(p)
            if d < 1500:  # within 1.5 km of the expressway
                out.append({"name": el.get("tags", {}).get("name") or el.get("tags", {}).get("ref") or "junction",
                            "ref": el.get("tags", {}).get("ref", ""),
                            "chainage_km": round(ref_line.project(p) / 1000, 2), "lat": el["lat"], "lon": el["lon"],
                            "source": "osm_motorway_junction", "assumed": False})
    return out, "osm_motorway_junction"


def toll_sites(refresh: bool, ref_line: LineString) -> List[dict]:
    s, w, n, e = BBOX
    q = (f'[out:json][timeout:90];(node["barrier"="toll_booth"]({s},{w},{n},{e});'
         f'nwr["name"~"Khalapur|Urse|Talegaon|Kusgaon|Food Mall|Fuel|Petrol",i]["highway"!~"."]({s},{w},{n},{e}););out center tags;')
    data = overpass("sites", q, refresh)
    out = []
    if data:
        for el in data.get("elements", []):
            lat = el.get("lat") or el.get("center", {}).get("lat")
            lon = el.get("lon") or el.get("center", {}).get("lon")
            if lat is None:
                continue
            p = Point(*to_xy(lat, lon))
            if ref_line.distance(p) < 800:
                t = el.get("tags", {})
                out.append({"name": t.get("name") or "toll/site", "kind": "toll" if t.get("barrier") == "toll_booth" else "site",
                            "chainage_km": round(ref_line.project(p) / 1000, 2), "lat": lat, "lon": lon, "osm_id": f"{el['type']}/{el['id']}"})
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    args = ap.parse_args()
    print("Building corridor ...")
    source = "osm_overpass"
    res = osm_carriageways(args.refresh)
    if res:
        pune_ll, mumbai_ll = res
    else:
        pune_ll, mumbai_ll, source = fallback_carriageways()

    pune = LineString([to_xy(*p) for p in pune_ll])
    mumbai = LineString([to_xy(*p) for p in mumbai_ll])
    step = 100.0
    stations = resample(pune, step)
    # chainage axis = Pune-bound line. Mumbai-bound points = projection of each station onto the Mumbai-bound line.
    pb = [to_ll(*xy) for xy in stations]
    mb = [to_ll(*mumbai.interpolate(mumbai.project(Point(*xy))).coords[0]) for xy in stations]
    # offset between carriageways (m) for information
    gap = [math.dist(a, b) for a, b in zip(stations, [to_xy(*p) for p in mb])]
    length_km = round(pune.length / 1000, 3)

    inter, _ = junctions(args.refresh, pune)
    inter_source = "osm_motorway_junction"
    if len(inter) < 3:
        # ASSUMED: evenly spaced interchange stand-ins when OSM has too few junction nodes
        inter_source = "assumed"
        inter = []
        for k, frac in enumerate((0.0, 0.08, 0.30, 0.42, 0.58, 0.72, 0.86, 1.0)):
            p = Point(*pune.interpolate(frac * pune.length).coords[0])
            lat, lon = to_ll(p.x, p.y)
            inter.append({"name": f"assumed interchange {k + 1}", "ref": "", "chainage_km": round(frac * length_km, 2),
                          "lat": lat, "lon": lon, "source": "assumed", "assumed": True})
    inter.sort(key=lambda j: j["chainage_km"])
    # always allow turning at both ends of the corridor
    for km, nm in ((0.0, "corridor start (Kalamboli)"), (length_km, "corridor end (Kiwale)")):
        if not any(abs(j["chainage_km"] - km) < 0.5 for j in inter):
            p = Point(*pune.interpolate(km * 1000).coords[0])
            lat, lon = to_ll(p.x, p.y)
            inter.append({"name": nm, "ref": "", "chainage_km": km, "lat": lat, "lon": lon, "source": "assumed", "assumed": True})
    inter.sort(key=lambda j: j["chainage_km"])

    sites = toll_sites(args.refresh, pune)

    out = {
        "name": "Mumbai-Pune Expressway (NE 4)",
        "source": source,
        "interchange_source": inter_source,
        "length_km": length_km,
        "step_m": int(step),
        "carriageway_gap_m": {"min": round(min(gap)), "median": round(sorted(gap)[len(gap) // 2]), "max": round(max(gap))},
        "origin": {"name": "Kalamboli", "lat": KALAMBOLI[0], "lon": KALAMBOLI[1]},
        "destination": {"name": "Kiwale", "lat": KIWALE[0], "lon": KIWALE[1]},
        "carriageways": {
            "pune_bound": {"direction": "increasing chainage", "points": [[round(a, 6), round(b, 6)] for a, b in pb]},
            "mumbai_bound": {"direction": "decreasing chainage", "points": [[round(a, 6), round(b, 6)] for a, b in mb]},
        },
        "interchanges": inter,
        "sites": sites,
        "note": "Chainage 0 = Kalamboli end of the Pune-bound line; real km-marker posts may differ. Points every 100 m.",
    }
    OUT.write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
    print(f"Wrote {OUT}: {length_km} km, {len(pb)} stations, {len(inter)} interchanges ({inter_source}), {len(sites)} sites, source={source}")
    print(f"  carriageway gap m: {out['carriageway_gap_m']}")


if __name__ == "__main__":
    main()
