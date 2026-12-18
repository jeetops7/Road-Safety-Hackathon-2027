"""WP2 check: ETA of every unit to, and from, 5 sample chainages on each carriageway."""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import config, corridor  # noqa: E402


def main() -> None:
    c = corridor.get_corridor()
    units = json.loads((config.DATA / "units.json").read_text(encoding="utf-8"))["units"]
    hospitals = json.loads((config.DATA / "hospitals.json").read_text(encoding="utf-8"))
    print(f"corridor {c.length_km} km, source={c.source}, {len(c.interchanges)} interchanges (merged): {c.ix_km}")
    # sanity: 30 km at 80 km/h is 22.5 min
    synth = {"type": "ambulance", "chainage_km": 10.0, "carriageway": "pune_bound"}
    sanity = corridor.unit_eta_to_scene(synth, 40.0, "pune_bound")
    print(f"sanity: 30 km at 80 km/h on the same carriageway = {sanity:.1f} min (expect ~22.5)")
    assert 22.0 <= sanity <= 23.0
    # locate round trip
    lat, lon = c.latlon_at(40.0, "mumbai_bound")
    print("locate round-trip of km 40 mumbai_bound:", corridor.locate(lat, lon))
    for cw in ("pune_bound", "mumbai_bound"):
        for ch in (10.0, 30.0, 45.0, 60.0, 78.0):
            print(f"\n== scene km {ch} {cw} ==")
            print("  units:   " + "  ".join(f"{u['unit_id']}={corridor.unit_eta_to_scene(u, ch, cw):5.1f}" for u in units))
            print("  night:   " + "  ".join(f"{u['unit_id']}={corridor.unit_eta_to_scene(u, ch, cw, night=True):5.1f}" for u in units))
            row = sorted(((corridor.scene_to_hospital_eta(ch, cw, h), h) for h in hospitals), key=lambda x: x[0])
            print("  hospitals (min): " + "  ".join(f"{h['hospital_id']}={m:5.1f}" for m, h in row))


if __name__ == "__main__":
    main()
