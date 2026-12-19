"""Audit data/corridor.json interchanges against the OSM highway=motorway_junction nodes (cached Overpass response).
`python -m scripts.audit_interchanges` writes results/interchange_audit.md."""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from shapely.geometry import LineString, Point  # noqa: E402

from src import config  # noqa: E402


def main() -> None:
    corr = json.loads((config.DATA / "corridor.json").read_text(encoding="utf-8"))
    raw = json.loads((config.DATA / "cache" / "junctions.json").read_text(encoding="utf-8"))
    lat0 = 18.8
    kx, ky = 111320 * math.cos(math.radians(lat0)), 110570
    xy = lambda la, lo: (lo * kx, la * ky)  # noqa: E731
    line = LineString([xy(*p) for p in corr["carriageways"]["pune_bound"]["points"]])
    used = {round(j["chainage_km"], 2): j for j in corr["interchanges"]}
    rows = []
    for el in raw["elements"]:
        if "lat" not in el:
            continue
        p = Point(*xy(el["lat"], el["lon"]))
        t = el.get("tags", {})
        rows.append((line.project(p) / 1000, line.distance(p), el["id"], t.get("name") or "", t.get("ref") or ""))
    rows.sort()
    md = ["# Interchange audit", "", f"Source: OSM `highway=motorway_junction` nodes in the corridor bounding box (cached Overpass response, {len(rows)} nodes). "
          "A node counts as an interchange of the expressway if it is within 1.5 km of the Pune-bound line; nodes further away belong to other roads "
          "(Navi Mumbai, the old NH 48, Pune city) or to the old Khandala/Lonavla alignment, which is 1.9 to 2.9 km off our line.", "",
          "## Every OSM junction node within 5 km of the line", "", "| chainage km | distance to line m | OSM node | name | ref | used in corridor.json |", "|---|---|---|---|---|---|"]
    for ch, d, nid, name, ref in rows:
        if d <= 5000:
            md.append(f"| {ch:.1f} | {d:.0f} | node/{nid} | {name} | {ref} | {'yes' if d <= 1500 else 'no (more than 1.5 km off the line)'} |")
    inter = sorted(corr["interchanges"], key=lambda j: j["chainage_km"])
    md += ["", f"## Interchanges in `data/corridor.json` after merging nodes within 0.5 km ({len(inter)})", "", "| chainage km | name | source | gap to previous km |", "|---|---|---|---|"]
    prev, gaps = None, []
    for j in inter:
        gap = None if prev is None else j["chainage_km"] - prev
        if gap is not None:
            gaps.append((gap, prev, j["chainage_km"]))
        md.append(f"| {j['chainage_km']} | {j['name']} | {j['source']}{' (ASSUMED stand-in)' if j.get('assumed') else ''} | {'' if gap is None else f'{gap:.1f}'} |")
        prev = j["chainage_km"]
    g = max(gaps)
    md += ["", f"**Largest gap between turning points: {g[0]:.1f} km (km {g[1]:.1f} to {g[2]:.1f}).** Next: " + ", ".join(f"{a:.1f} km (km {b:.1f}-{c:.1f})" for a, b, c in sorted(gaps, reverse=True)[1:3]) + ".",
           "", "## Is that realistic?", "",
           "- The expressway is access-controlled with few exits, and OSM tags the path from about km 36 to 50 on our axis as \"Mumbai - Pune Expressway Missing Link\" ways (a newer alignment with no junction nodes), so long gaps are plausible. "
           "The two largest gaps match stretches where OSM has no junction node near the line.",
           "- We could NOT confirm the list against an NHAI interchange list, so it is not corrected. If real exits are missing from OSM, wrong-carriageway ETAs are OVERestimated.",
           "- Emergency median openings, which expressways may have for response vehicles, are not in OSM and are not modelled. If they exist, a unit could cross sooner than our model allows.",
           "- Two nodes (km 7.63 and 7.64) and a few others are the same junction split over several OSM nodes; they are merged within 0.5 km.",
           "- Replace with: the NHAI interchange and median-opening list with chainage."]
    (config.RESULTS / "interchange_audit.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print("\n".join(md[-14:]))


if __name__ == "__main__":
    main()
