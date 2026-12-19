"""Failure cases, reported honestly: night, no mobile data, wrong carriageway, two crashes at once.  `python -m scripts.stress`

Writes results/stress.md. Every input is SIMULATED; every number depends on ASSUMED speeds and unit sites.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import config, corridor  # noqa: E402
from src.simulator import CrashSimulator  # noqa: E402

CALL = {"crash_type": "head_on", "vehicles": ["car", "truck"], "casualties_reported": 2, "trapped": "yes", "fire": "no", "unresponsive": "yes"}


def play(start_min, calls, minutes=150, accuracy=50, method="android_els"):
    sim = CrashSimulator(start_min=start_min)
    for ch, cw in calls:
        sim.post_event(sim.make_event("call_ticket", {"chainage_km": ch, "carriageway": cw}, method, accuracy, dict(CALL)))
    for _ in range(minutes):
        sim.tick()
    return sim


def row(sim, c):
    g = c.golden_hour
    return (f"{c.case_id} km {c.chainage_km:.1f} {c.carriageway}: first unit on scene +{g.crash_to_scene if g.crash_to_scene is not None else 'n/a'} min, "
            f"first hospital +{g.crash_to_first_hospital} min, definitive care {('+%s min' % g.crash_to_care) if g.crash_to_care is not None else 'not reached within the run'}, rules {','.join(c.rules_fired)}")


def main() -> None:
    out = ["# Failure cases (SIMULATED, assumed speeds and unit sites)", ""]
    # 1 night vs day
    out.append("## 1. Night versus day (same crash, km 52 Pune-bound)")
    for label, start in (("night 19:30", 19 * 60 + 30), ("day 12:00", 12 * 60)):
        s = play(start, [(52.0, "pune_bound")])
        out.append(f"- {label}: {row(s, s.cases[0])}")
    out.append("Night is slower because every speed is lowered (assumed 80 to 70 km/h for ambulances). It is slower, not broken.")
    out.append("")
    # 2 no mobile data
    out.append("## 2. No mobile data: location only from the operator's chainage (+/-500 m)")
    exact = play(config.SIM_START_MIN, [(52.0, "pune_bound")])
    coarse = play(config.SIM_START_MIN, [(52.0, "pune_bound")], accuracy=500, method="operator_chainage")
    out.append(f"- phone GNSS (+/-50 m): {row(exact, exact.cases[0])}")
    out.append(f"- operator chainage (+/-500 m): {row(coarse, coarse.cases[0])}")
    out.append("The case is flagged 'operator chainage +/-500 m' in the UI. The engine still dispatches; a +/-0.5 km error is under one minute of driving at 80 km/h, but a wrong carriageway is a much bigger error (see 3).")
    out.append("")
    # 3 wrong carriageway
    out.append("## 3. Wrong carriageway: the same km 30 crash entered on each carriageway")
    sim = CrashSimulator()
    for u in [u for u in sim.units if u.type == "ambulance" and not u.backup_108]:  # 108 back-up is T3 only
        p, m = (corridor.unit_eta_to_scene(u, 30.0, cw, True) for cw in ("pune_bound", "mumbai_bound"))
        out.append(f"- {u.unit_id} (on {u.carriageway}, km {u.chainage_km}): ETA to km 30 if the crash is Pune-bound {p:.1f} min, if Mumbai-bound {m:.1f} min")
    sim = CrashSimulator()
    sim.post_event(sim.make_event("call_ticket", {"chainage_km": 30.0}, "operator_chainage", 500, dict(CALL)))
    c = sim.cases[0]
    step = next(s_ for s_ in sim.investigations[-1]["steps"] if s_["tool"] == "flag_carriageway")
    out.append(f"- Carriageway NOT stated (call ticket with chainage only): the engine computed both sides {step['observation']['eta_min_by_carriageway']}, "
               f"planned on the worse one ({c.carriageway}), dispatched {[u for u in c.assigned_units if u.startswith('AMB')]} and flagged carriageway_unconfirmed={c.carriageway_unconfirmed} until a crew update or GNSS fix. "
               "The cost of planning on the worse side: if the crash is really on the better side, the plan (ETAs, E2 volunteers, hospital timing) is pessimistic until confirmed. The operator should get the carriageway on the call.")
    out.append("A unit can only change carriageway at an interchange (assumed 2 min turn), so the carriageway matters a lot: the same km can be 3 min or 43 min away. "
               "A carriageway that is NOT stated is now handled (planned on the worse side, flagged). A carriageway that is stated but WRONG is still not detected: the engine dispatches on the wrong ETAs until a crew update or a better location fix corrects it.")
    out.append("")
    # 4 two crashes at once, E2 reserve rule off (before) and on (after)
    out.append("## 4. Two crashes at once (km 30 Pune-bound and km 31 Mumbai-bound, same minute, both trapped/unresponsive)")
    for label, reserve in (("BEFORE: E2 reserve 0 (old behaviour)", 0), ("AFTER: E2 reserve 1", 1)):
        config.E2_AMBULANCE_RESERVE = reserve
        s_ = play(config.SIM_START_MIN, [(30.0, "pune_bound"), (31.0, "mumbai_bound")])
        out.append(f"- {label}")
        for c in s_.cases:
            amb = [t.minute - c.first_alarm_min for t in c.timeline if t.kind == "arrival" and t.text.startswith("Ambulance")]
            out.append(f"  - {c.case_id} ({c.carriageway}): first ambulance on scene {'+%.0f min' % min(amb) if amb else 'never within 150 min'}; "
                       f"first hospital +{c.golden_hour.crash_to_first_hospital}; definitive care {('+%s min' % c.golden_hour.crash_to_care) if c.golden_hour.crash_to_care is not None else 'not reached within 150 min'}; E2 held: {c.e2_held}; ambulances {[u for u in c.assigned_units if u.startswith('AMB')]}")
    config.E2_AMBULANCE_RESERVE = 1
    out.append("With a reserve of 1 the second ambulance stays free, so the second crash gets its own ambulance instead of waiting for the first crash's ambulance to return. "
               "The cost: the first crash no longer gets a speculative second ambulance at once (E2 held); its second patient is picked up when an ambulance frees up (the 'patients still on scene' dispatch). A T3 mass casualty is exempt from the reserve.")
    out.append("- Crash-to-care is DEFINITIVE care: arrival at a hospital that meets the need, including the 40 min handling delay and the second leg when we stabilise first (E3). The transfer leg is projected, not animated.")
    (config.RESULTS / "stress.md").write_text("\n".join(out) + "\n", encoding="utf-8")
    print("\n".join(out))


if __name__ == "__main__":
    main()
