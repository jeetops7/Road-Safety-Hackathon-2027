"""
Build ``data/hospitals.json`` and ``data/units.json``.

    python -m scripts.build_hospitals [--refresh]

Hospital NAMES and COORDINATES are real (OpenStreetMap, amenity=hospital, within ~15 km of the
corridor). Every CAPABILITY value is ASSUMED: it is generated from a deterministic seed with
larger towns getting higher capability. Vinayak replaces these with verified tags.

Units follow NHAI's norm of about one ambulance per 50 km (PIB: "generally deployed at an
interval of 50-60 km"): 2 ambulances, 2 patrol cars and 1 crane at toll sites. All ASSUMED.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
from pathlib import Path

from shapely.geometry import LineString, Point

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from scripts.build_corridor import overpass, to_xy  # noqa: E402

DATA = ROOT / "data"
ACCESS_DETOUR = 1.4  # ASSUMED, same as src.config.ACCESS_DETOUR_FACTOR


def km(a, b) -> float:
    return math.dist(to_xy(*a), to_xy(*b)) / 1000


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--refresh", action="store_true")
    args = ap.parse_args()
    corr = json.loads((DATA / "corridor.json").read_text(encoding="utf-8"))
    pts = corr["carriageways"]["pune_bound"]["points"]
    line = LineString([to_xy(*p) for p in pts])
    sample = pts[:: max(1, len(pts) // 12)] + [pts[-1]]
    around = ",".join(f"{lat:.5f},{lon:.5f}" for lat, lon in sample)
    q = f'[out:json][timeout:120];nwr["amenity"="hospital"](around:15000,{around});out center tags;'
    data = overpass("hospitals", q, args.refresh)
    if not data:
        raise SystemExit("Overpass unavailable and no cached hospitals.json in data/cache/")

    cands = []
    for el in data["elements"]:
        t = el.get("tags", {})
        name = t.get("name:en") or t.get("name")
        lat = el.get("lat") or el.get("center", {}).get("lat")
        lon = el.get("lon") or el.get("center", {}).get("lon")
        if not name or lat is None:
            continue
        try:
            name.encode("ascii")
        except UnicodeEncodeError:
            if not t.get("name:en"):
                continue  # keep the demo readable: skip non-Latin-only names
        p = Point(*to_xy(lat, lon))
        d_km = line.distance(p) / 1000
        if d_km > 15:
            continue
        score = 0
        low = name.lower()
        score += 3 if "hospital" in low else 0
        score += 2 if any(k in low for k in ("medical", "trauma", "multispeciality", "multi speciality", "super")) else 0
        score += 1 if t.get("beds") else 0
        score += 1 if t.get("emergency") == "yes" else 0
        score -= 2 if any(k in low for k in ("clinic", "dental", "eye", "maternity", "ayurved", "homeo", "veterinary")) else 0
        cands.append({"name": name, "lat": lat, "lon": lon, "osm_id": f"{el['type']}/{el['id']}", "chainage_km": line.project(p) / 1000,
                      "corridor_km": d_km, "score": score, "beds": t.get("beds")})

    # best-scoring candidate per 7 km chainage bin; closeness to the corridor breaks ties
    bins = {}
    for c in sorted(cands, key=lambda c: (-c["score"], c["corridor_km"], c["name"])):
        b = int((c["chainage_km"] + 10) // 7)
        if b not in bins:
            bins[b] = c
    chosen = sorted(bins.values(), key=lambda c: c["chainage_km"])
    if len(chosen) > 15:
        chosen = sorted(sorted(chosen, key=lambda c: -c["score"])[:15], key=lambda c: c["chainage_km"])
    print(f"{len(cands)} named candidates -> {len(chosen)} hospitals")

    inter = [j for j in corr["interchanges"]]
    hospitals = []
    last_stale = 0
    for i, c in enumerate(chosen, 1):
        rng = random.Random(c["osm_id"])
        ch = c["chainage_km"]
        # tier by town size (ASSUMED): big hubs at both ends, mid-size at Khopoli/Lonavala/Talegaon, small elsewhere
        big_zone = ch < 14 or ch > 76
        roll = rng.random()
        if big_zone:
            tier = "A" if roll < 0.55 else "B" if roll < 0.85 else "C"
        else:
            tier = "B" if roll < 0.45 else "C"
        if c["score"] >= 5 and big_zone:
            tier = "A"
        cap = {
            "A": dict(trauma_bay=True, ct_24x7=True, neurosurgery_on_call=rng.random() < 0.8, orthopaedics=True, burns_unit=rng.random() < 0.4,
                      blood_bank=True, general_surgery=True, icu_beds_free=rng.randint(2, 9), pm_rahat_designated=rng.random() < 0.7),
            "B": dict(trauma_bay=rng.random() < 0.7, ct_24x7=rng.random() < 0.55, neurosurgery_on_call=False, orthopaedics=rng.random() < 0.8,
                      burns_unit=False, blood_bank=rng.random() < 0.7, general_surgery=rng.random() < 0.8, icu_beds_free=rng.randint(0, 4),
                      pm_rahat_designated=rng.random() < 0.5),
            "C": dict(trauma_bay=False, ct_24x7=False, neurosurgery_on_call=False, orthopaedics=rng.random() < 0.4, burns_unit=False,
                      blood_bank=rng.random() < 0.2, general_surgery=rng.random() < 0.3, icu_beds_free=rng.randint(0, 1),
                      pm_rahat_designated=rng.random() < 0.2),
        }[tier]
        # exit = interchange minimising the straight-line distance to the hospital
        ex = min(inter, key=lambda j: km((j["lat"], j["lon"]), (c["lat"], c["lon"])))
        access = round(km((ex["lat"], ex["lon"]), (c["lat"], c["lon"])) * ACCESS_DETOUR, 2)
        stale = (i % 7 == 0) and last_stale < 2  # ASSUMED: two hospitals have not updated for >12 h
        if stale:
            last_stale += 1
        hospitals.append({
            "hospital_id": f"H{i:02d}", "name": c["name"], "lat": round(c["lat"], 6), "lon": round(c["lon"], 6), "osm_id": c["osm_id"],
            "town": "", "chainage_km": round(ch, 2), "corridor_km": round(c["corridor_km"], 2),
            "exit_chainage_km": ex["chainage_km"], "exit_name": ex["name"], "access_km": access,
            **cap, "casualty": True,
            "last_updated": "2026-12-18T04:00:00+05:30" if stale else "2026-12-19T18:00:00+05:30",
            "capability_updated_min": (4 * 60 - 24 * 60) if stale else 18 * 60,  # minutes since 2026-12-19 00:00 IST
            "assumed": True, "assumed_note": f"capability tier {tier} is an ASSUMPTION (seeded from OSM id); name and location are real OSM data",
            "tier_assumed": tier, "online": True,
        })
    (DATA / "hospitals.json").write_text(json.dumps(hospitals, indent=1, ensure_ascii=False), encoding="utf-8")
    for h in hospitals:
        print(f"{h['hospital_id']} km{h['chainage_km']:>6} +{h['corridor_km']:>4}km off  tier {h['tier_assumed']}  exit@{h['exit_chainage_km']:>5} access {h['access_km']:>5} km  {ascii(h['name'])}")

    # ---- units -------------------------------------------------------------
    sites = {s["name"]: s for s in corr["sites"]}
    kh = next((s for s in corr["sites"] if "Khalapur" in s["name"]), None)
    ta = next((s for s in corr["sites"] if "Talegaon" in s["name"]), None)
    kh_km = kh["chainage_km"] if kh else round(0.36 * corr["length_km"], 2)
    ta_km = ta["chainage_km"] if ta else round(0.85 * corr["length_km"], 2)
    L = corr["length_km"]

    def u(uid, typ, name, site, ch, cw, note=""):
        return {"unit_id": uid, "type": typ, "name": name, "base_site": site, "base_chainage_km": ch, "base_carriageway": cw,
                "chainage_km": ch, "carriageway": cw, "status": "available", "assumed": True,
                "note": note or "ASSUMED position: NHAI norm is ~1 ambulance per 50 km; exact sites to be replaced with real IMS bases"}

    units = [
        u("AMB-1", "ambulance", "Ambulance 1 (Khalapur toll)", "Khalapur toll plaza", kh_km, "pune_bound"),
        u("AMB-2", "ambulance", "Ambulance 2 (Talegaon toll)", "Talegaon toll plaza", ta_km, "mumbai_bound"),
        u("PAT-1", "patrol", "Patrol 1 (Khalapur toll)", "Khalapur toll plaza", kh_km, "mumbai_bound"),
        u("PAT-2", "patrol", "Patrol 2 (Urse)", "Urse toll area", min(L, round(ta_km + 1.5, 2)), "pune_bound"),
        u("CRN-1", "crane", "Crane 1 (Khalapur toll)", "Khalapur toll plaza", kh_km, "pune_bound"),
        u("FIR-1", "fire_service", "Fire tender 1 (Khopoli)", "Khopoli fire station (assumed)", round(min(L, kh_km + 7.0), 2), "pune_bound",
          "ASSUMED: fire service is not part of the NHAI fleet; stand-in so T1 has something to dispatch"),
    ]
    (DATA / "units.json").write_text(json.dumps({"ambulances_per_50km_norm": True, "units": units,
                                                  "extra_108_ambulance_template": u("AMB-108", "ambulance", "State 108 ambulance (optional)", "Lonavala (assumed)", round(0.62 * L, 2), "pune_bound",
                                                                                    "ASSUMED: optional extra unit the simulation can switch on")},
                                                 indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"units.json: {len(units)} units (Khalapur toll at km {kh_km}, Talegaon toll at km {ta_km})")


if __name__ == "__main__":
    main()
