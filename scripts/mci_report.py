"""Mass casualty (S2 bus rollover, 20 casualties of whom 8 walking wounded): patients still on scene at 60/90/150 min
with and without the ASSUMED state 108 back-up, and with and without walking wounded sharing a transport.
`python -m scripts.mci_report` writes results/mci.md. SIMULATED input; every unit, delay and capacity is ASSUMED."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import config  # noqa: E402
from src.simulator import CrashSimulator  # noqa: E402

MARKS = (60, 90, 150)


def run(backup: bool, share: bool):
    old = (config.STATE_108_BACKUP, config.SHARE_WALKING_TRANSPORT)
    config.STATE_108_BACKUP, config.SHARE_WALKING_TRANSPORT = backup, share
    try:
        sim = CrashSimulator()
        sim.inject("S2")
        left, amb, cleared = {}, set(), None
        for _ in range(720):
            sim.tick()
            c = sim.cases[0] if sim.cases else None
            if c is None:
                continue
            el = round(sim.now - c.first_alarm_min)
            if el in MARKS:
                left[el] = max(1, c.casualties_reported) - c.patients_transported
            if cleared is None and c.scene_arrival_min is not None and c.patients_transported >= max(1, c.casualties_reported):
                cleared = el
        c = sim.cases[0]
        amb = sorted({u for u in c.assigned_units if u.startswith(("AMB", "108"))})
        return left, c, amb, cleared
    finally:
        config.STATE_108_BACKUP, config.SHARE_WALKING_TRANSPORT = old


def main() -> None:
    rows = []
    for backup in (False, True):
        for share in (False, True):
            left, c, amb, cleared = run(backup, share)
            rows.append((backup, share, left, c, amb, cleared))
    c0 = rows[0][3]
    md = ["# Mass casualty: S2 bus rollover (SIMULATED)", "",
          f"{c0.casualties_reported} casualties reported by the crew, {c0.walking_wounded} of them walking wounded (T6-minor). Severity {c0.severity} (T3).",
          f"NHAI fleet: 2 ambulances. State 108 back-up (ASSUMED): 4 ambulances at Panvel, Khopoli, Lonavala and Talegaon, modelled at the expressway exits, "
          f"callable only by T3, with an ASSUMED extra activation delay of 10 min. Stretcher patients ride one per trip; walking wounded share a trip "
          f"(ASSUMED up to {config.WALKING_WOUNDED_PER_TRIP}) to the nearest casualty department.", "",
          "| state 108 back-up | walking wounded share a transport | on scene at 60 min | at 90 min | at 150 min | last patient leaves the scene | ambulances used |", "|---|---|---|---|---|---|---|"]
    for backup, share, left, c, amb, cleared in rows:
        md.append(f"| {'yes' if backup else 'no'} | {'yes' if share else 'no'} | {left.get(60, 'n/a')} | {left.get(90, 'n/a')} | {left.get(150, 'n/a')} | {'+%d min' % cleared if cleared else 'not within 12 h'} | {len(amb)} ({', '.join(amb)}) |")
    md += ["", "'On scene' = reported casualties not yet driven away. Ambulance trips to the hospital are long here (the T3 target hospital is about 26 min away, then about 38 min back), "
           "so each ambulance clears about one stretcher patient an hour.",
           "Walking wounded go after all stretcher patients, so sharing a transport changes nothing in the first 150 min; it only shortens the tail (last column).",
           "Limits: no bus or other mass transport for walking wounded; no triage tags beyond walking / not walking; 108 availability on the night is assumed, not known."]
    (config.RESULTS / "mci.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    import csv
    with open(config.RESULTS / "mci.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["state_108_backup", "walking_share_transport", "on_scene_60", "on_scene_90", "on_scene_150", "last_patient_leaves_min", "ambulances_used",
                    "casualties", "walking_wounded", "activation_delay_min", "walking_per_trip"])
        for backup, share, left, c, amb, cleared in rows:
            w.writerow([backup, share, left.get(60), left.get(90), left.get(150), cleared, len(amb), c.casualties_reported, c.walking_wounded,
                        10.0, config.WALKING_WOUNDED_PER_TRIP])
    print("\n".join(md))


if __name__ == "__main__":
    main()
