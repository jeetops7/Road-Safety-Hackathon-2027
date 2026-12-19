"""
Build ``data/places.json``: the offline place index behind the header search and the globe's place labels.

    python -m scripts.build_places            # uses cached downloads in data/cache/ when present
    python -m scripts.build_places --refresh  # re-download Natural Earth and re-query Overpass

Sources (all real data; nothing here is simulated):
  * Natural Earth (public domain), from github.com/nvkelso/natural-earth-vector:
      - ne_110m_admin_0_countries         -> type "country" (label point, LABELRANK)
      - ne_10m_admin_1_label_points_details -> type "state"  (label point, labelrank)
      - ne_10m_populated_places_simple    -> type "city"     (scalerank, pop_max)
  * OpenStreetMap (ODbL) via Overpass: place=city/town/village nodes within 30 km of the corridor,
    and mountain passes / natural features named "... Ghat" within 8 km of it.
  * The project's own data files: toll plazas and service sites, interchanges and exits (data/corridor.json),
    hospitals (data/hospitals.json).

Raw downloads are cached in data/cache/ (Natural Earth in data/cache/naturalearth/, git-ignored because of size;
the Overpass response in data/cache/places_osm.json). Output entries: name, type, lat, lon, rank (1 = most important,
lower shows first), plus optional ctx (country/state, for the dropdown) and km (corridor chainage).
"""

from __future__ import annotations

import argparse
import json
import math
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional

from scripts.build_corridor import overpass

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
CACHE = DATA / "cache"
NE_DIR = CACHE / "naturalearth"
OUT = DATA / "places.json"

NE_BASE = "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/master/geojson/"
NE_FILES = ["ne_110m_admin_0_countries", "ne_10m_admin_1_label_points_details", "ne_10m_populated_places_simple"]
UA = {"User-Agent": "ExpresswayCrashCommand/1.0 (IITM Road Safety Hackathon proof of concept)"}
NEAR_KM = 30.0   # OSM settlements this close to the corridor are indexed
GHAT_KM = 8.0


def natural_earth(name: str, refresh: bool) -> dict:
    NE_DIR.mkdir(parents=True, exist_ok=True)
    f = NE_DIR / f"{name}.geojson"
    if refresh or not f.exists():
        req = urllib.request.Request(NE_BASE + name + ".geojson", headers=UA)
        f.write_bytes(urllib.request.urlopen(req, timeout=120).read())
        print(f"  fetched {name} ({f.stat().st_size:,} bytes)")
    return json.loads(f.read_text(encoding="utf-8"))


def hav_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 12742.0 * math.asin(math.sqrt(a))


def r4(x: float) -> float:
    return round(float(x), 4)


def entry(name: str, typ: str, lat: float, lon: float, rank: float, ctx: str = "", km: Optional[float] = None) -> dict:
    e = {"name": name.strip(), "type": typ, "lat": r4(lat), "lon": r4(lon), "rank": round(float(rank), 1)}
    if ctx:
        e["ctx"] = ctx
    if km is not None:
        e["km"] = round(float(km), 1)
    return e


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    args = ap.parse_args()

    corridor = json.loads((DATA / "corridor.json").read_text(encoding="utf-8"))
    line = corridor["carriageways"]["pune_bound"]["points"][::10]          # every ~1 km is enough for distances
    lats, lons = [p[0] for p in line], [p[1] for p in line]
    pad = NEAR_KM / 111.0 + 0.02
    bbox = (min(lats) - pad, min(lons) - pad, max(lats) + pad, max(lons) + pad)

    def dist(lat: float, lon: float) -> float:
        return min(hav_km(lat, lon, a, b) for a, b in line)

    def near(lat: float, lon: float) -> bool:
        return bbox[0] <= lat <= bbox[2] and bbox[1] <= lon <= bbox[3] and dist(lat, lon) <= NEAR_KM

    out: List[dict] = []

    # 1. Natural Earth
    countries, states, cities = (natural_earth(n, args.refresh) for n in NE_FILES)
    for f in countries["features"]:
        p = f["properties"]
        out.append(entry(p["NAME"], "country", p["LABEL_Y"], p["LABEL_X"], p["LABELRANK"]))
    for f in states["features"]:
        p = f["properties"]
        if not p.get("name"):
            continue
        rank = p.get("labelrank") or 9
        out.append(entry(p["name"], "state", p["latitude"], p["longitude"], rank, ctx=p.get("admin") or ""))
    for f in cities["features"]:
        p = f["properties"]
        if near(p["latitude"], p["longitude"]):
            continue  # the OSM pass below covers the corridor's own neighbourhood with better positions
        out.append(entry(p["name"], "city", p["latitude"], p["longitude"], p.get("scalerank", 10), ctx=p.get("adm0name") or ""))

    # 2. OpenStreetMap around the corridor
    s, w, n, e = bbox
    q = f"""[out:json][timeout:120];
(
  node["place"~"^(city|town|village)$"]({s},{w},{n},{e});
  nwr["name"~"Ghat"]["mountain_pass"]({s},{w},{n},{e});
  nwr["name"~"Ghat"]["natural"]({s},{w},{n},{e});
);
out center tags;"""
    osm = overpass("places_osm", q, args.refresh)
    if osm is None:
        raise SystemExit("Overpass failed and data/cache/places_osm.json is missing")
    seen = set()
    for el in osm.get("elements", []):
        t = el.get("tags", {})
        name = t.get("name:en") or t.get("name")
        lat = el.get("lat") or el.get("center", {}).get("lat")
        lon = el.get("lon") or el.get("center", {}).get("lon")
        if not name or lat is None:
            continue
        place = t.get("place")
        if place:
            if not near(lat, lon):
                continue
            rank = {"city": 3, "town": 5, "village": 8}[place]
            try:
                pop = int(str(t.get("population", "0")).replace(",", ""))
                rank -= min(2.5, math.log10(pop) / 3) if pop > 0 else 0   # bigger places rank first (Mumbai ~0.6)
            except ValueError:
                pass
            typ = place
        else:
            if dist(lat, lon) > GHAT_KM:
                continue
            typ, rank = "landmark", 5
        key = (name.lower(), typ)
        if key in seen:
            continue
        seen.add(key)
        out.append(entry(name, typ, lat, lon, rank, ctx="near the expressway"))

    # 3. Corridor landmarks from the project's own data
    ctx = "Mumbai–Pune Expressway"
    done = set()
    for site in corridor["sites"]:
        nm = site["name"]
        if nm == "toll/site":
            nm = "Toll plaza"
        kind = "Toll plaza" if site["kind"] == "toll" else "Service site"
        label = nm if nm.lower().startswith("toll") or "Toll" in nm else f"{nm} ({kind.lower()})"
        k = (label.lower(), round(site["chainage_km"]))
        if k in done or any(d[0] == label.lower() and abs(d[1] - site["chainage_km"]) < 1.5 for d in done):
            continue
        done.add((label.lower(), site["chainage_km"]))
        out.append(entry(label, "landmark", site["lat"], site["lon"], 6, ctx=f"{ctx} · {kind.lower()}", km=site["chainage_km"]))
    for ix in corridor["interchanges"]:
        nm = ix["name"]
        if nm == "junction":
            label = f"Junction at km {ix['chainage_km']:.1f}"
        elif nm.isdigit():
            label = f"Exit {nm}"
        else:
            label = nm[0].upper() + nm[1:]
        if label.lower() in done:
            continue
        done.add(label.lower())
        out.append(entry(label, "landmark", ix["lat"], ix["lon"], 6.5, ctx=f"{ctx} · interchange", km=ix["chainage_km"]))
    for h in json.loads((DATA / "hospitals.json").read_text(encoding="utf-8")):
        name = h["name"] if h["name"].strip().lower() != "hospital" else f"Hospital {h['hospital_id']} (unnamed in OSM)"
        out.append(entry(name, "landmark", h["lat"], h["lon"], 7, ctx=f"Hospital · {h['hospital_id']}", km=h.get("chainage_km")))

    out.sort(key=lambda x: (x["rank"], x["name"]))
    counts: Dict[str, int] = {}
    for x in out:
        counts[x["type"]] = counts.get(x["type"], 0) + 1
    doc = {
        "source": "Natural Earth (public domain); OpenStreetMap contributors (ODbL) via Overpass; project data files",
        "built_by": "python -m scripts.build_places",
        "rank": "1 = most important; labels and search results show lower ranks first",
        "counts": counts,
        "places": out,
    }
    OUT.write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {OUT.relative_to(ROOT)}: {len(out)} places {counts} ({OUT.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
