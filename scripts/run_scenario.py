"""Play a scenario headlessly and print the case, timeline and trace. `python -m scripts.run_scenario S1 [minutes]`"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.simulator import CrashSimulator  # noqa: E402


def run(sid: str, minutes: int = 90, quiet: bool = False) -> CrashSimulator:
    sim = CrashSimulator()
    sim.inject(sid)
    for _ in range(minutes):
        sim.tick()
    if quiet:
        return sim
    for c in sim.cases:
        print(f"\n=== {c.case_id} status={c.status} severity={c.severity} km {c.chainage_km} {c.carriageway} method={c.location_method} sources={c.sources} dup={c.possible_duplicate}")
        print(f"    rules: {c.rules_fired}  needs: {c.needs}  units: {c.assigned_units}  target: {c.target_hospital}  golden: {c.golden_hour}")
        for t in c.timeline:
            print(f"    {t.t[11:16]} [{t.kind}] {t.text}")
    print("\n--- trace (oldest first) ---")
    for inv in reversed(sim.investigations):
        print(f"[{inv['clock']}] {inv['event']['type']}")
        for s in inv["steps"]:
            print(f"    - {s['thought']}")
    print("\nKPIs:", sim.kpis())
    return sim


if __name__ == "__main__":
    run(sys.argv[1] if len(sys.argv) > 1 else "S1", int(sys.argv[2]) if len(sys.argv) > 2 else 90)
