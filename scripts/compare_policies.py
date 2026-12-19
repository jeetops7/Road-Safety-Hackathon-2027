"""
Baseline vs ours, N simulated crashes on the corridor (seeded), SimPy for busy ambulances.

    python -m scripts.compare_policies [--n 500] [--days 60] [--seed 20261219]

Imports the engine's ETA functions (src.corridor) and hospital ranking (src.engine.hospital); it never reimplements them.
  Baseline: ambulance takes the patient to the NEAREST hospital; if that cannot meet the need, a transfer follows
            (road time between hospitals + a handling delay D).
  Ours:     the nearest CAPABLE hospital per the ranking (tau band, RAHAT, ICU); E3 (projected > 60 min) = stabilise at the
            nearest hospital and transfer, exactly as the engine does.
Everything assumed is listed in the output markdown. The 0.677 line is a reference point, NOT a calibrated target.
"""

from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np
import simpy

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import config, corridor  # noqa: E402
from src.engine.hospital import rank_hospitals, transfer_eta  # noqa: E402
from src.models import Hospital, Unit  # noqa: E402

REF_SHARE = 0.677  # JEHP 2021, Puducherry tertiary centre referrals: a reference point, not a target
DELAYS = [20, 40, 60]
SHARES = [0.3, 0.5, 0.7]
# ASSUMED collision mix (rear-end largest, per the brief; exact MoRTH 2025 shares to be filled in)
MIX = {"rear_end": 0.38, "side": 0.16, "head_on": 0.14, "run_off": 0.12, "rollover": 0.08, "pedestrian": 0.12}
NEED_SETS = {"head": ["ct_24x7", "neurosurgery_on_call"], "trauma": ["trauma_bay", "blood_bank", "general_surgery"],
             "ortho": ["orthopaedics"], "burns": ["burns_unit"], "minor": ["casualty"]}
NEED_W = {"head": 0.30, "trauma": 0.35, "ortho": 0.15, "burns": 0.05, "minor": 0.15}  # ASSUMED
HOUR_W = [0.6] * 6 + [1.0] * 9 + [2.0] * 3 + [3.5] * 3 + [1.0] * 3  # ASSUMED: evening peak 18:00-21:00
RESULTS = config.RESULTS
E3_MODES = list(config.E3_MODES)
# ASSUMED, pending clinician review: probability that a patient with this need is unresponsive AND (major bleeding OR trapped),
# i.e. "unstable" for E3 mode unstable_only. Only used by the comparison; the live engine reads the case facts.
UNSTABLE_P = {"head": 0.45, "trauma": 0.40, "ortho": 0.05, "burns": 0.25, "minor": 0.0}


@dataclass
class Crash:
    t: float  # absolute minutes
    chainage: float
    cw: str
    ctype: str
    u: float  # uniform draw: does the nearest hospital lack the need?
    u2: float  # uniform draw for choosing the need set
    idx: int = 0
    u3: float = 1.0  # uniform draw: is the patient unstable (E3 unstable_only)?


def load():
    hosp = [Hospital(**h) for h in json.loads((config.DATA / "hospitals.json").read_text(encoding="utf-8"))]
    units = [Unit(**u) for u in json.loads((config.DATA / "units.json").read_text(encoding="utf-8"))["units"] if u["type"] == "ambulance"]
    return hosp, units


def crash_zones():
    f = config.DATA / "crash_zones.json"
    if not f.exists():
        return None
    return json.loads(f.read_text(encoding="utf-8"))  # [{"from_km","to_km","weight","carriageway"?}]


def gen_crashes(n: int, days: int, seed: int, length: float) -> List[Crash]:
    rng = np.random.default_rng(seed)
    zones = crash_zones()
    if zones:
        w = np.array([(z["to_km"] - z["from_km"]) * z["weight"] for z in zones], dtype=float)
        w /= w.sum()
    hw = np.array(HOUR_W) / sum(HOUR_W)
    out = []
    for _ in range(n):
        day = int(rng.integers(0, days))
        hour = int(rng.choice(24, p=hw))
        t = day * 1440 + hour * 60 + float(rng.uniform(0, 60))
        if zones:
            z = zones[int(rng.choice(len(zones), p=w))]
            ch = float(rng.uniform(z["from_km"], z["to_km"]))
            cw = z.get("carriageway") or ("pune_bound" if rng.random() < 0.5 else "mumbai_bound")
        else:
            ch, cw = float(rng.uniform(0, length)), ("pune_bound" if rng.random() < 0.5 else "mumbai_bound")
        ctype = str(rng.choice(list(MIX), p=list(MIX.values())))
        out.append(Crash(t, round(ch, 2), cw, ctype, float(rng.random()), float(rng.random())))
    out = sorted(out, key=lambda c: c.t)
    rng3 = np.random.default_rng(seed + 1)  # separate stream so the crashes themselves are unchanged
    for i, c in enumerate(out):
        c.idx = i
        c.u3 = float(rng3.random())
    return out


def pick_need(c: Crash, nearest: Hospital, lacks_share: float) -> List[str]:
    return NEED_SETS[pick_need_key(c, nearest, lacks_share)]


def pick_need_key(c: Crash, nearest: Hospital, lacks_share: float) -> str:
    """Sample the need so that the nearest hospital lacks it with probability lacks_share (realised share is reported)."""
    lacks = [k for k, f in NEED_SETS.items() if not all(getattr(nearest, x, False) for x in f)]
    meets = [k for k in NEED_SETS if k not in lacks]
    want_lack = c.u < lacks_share and bool(lacks)
    pool = lacks if want_lack else (meets or ["minor"])
    w = np.array([NEED_W[k] for k in pool]); w = w / w.sum()
    idx = int(np.searchsorted(np.cumsum(w), c.u2, side="right")); idx = min(idx, len(pool) - 1)
    return pool[idx]


def transfer_time(a: Hospital, needs, hospitals, night) -> Optional[float]:
    """Road time hospital a -> nearest capable hospital (shared with the simulator), excluding the handling delay."""
    return transfer_eta(a, needs, hospitals, night)[0]


def run_policy(policy: str, crashes: List[Crash], hospitals, ambulances, share: float, delay: float, e3_mode: str = "drafted"):
    env = simpy.Environment()
    ust = [{"u": u, "busy": False, "evt": env.event()} for u in ambulances]
    rows: List[dict] = []

    def proc(c: Crash):
        yield env.timeout(max(0.0, c.t - env.now))
        t0 = c.t
        while all(s["busy"] for s in ust):
            yield env.any_of([s["evt"] for s in ust])
        night = config.is_night((t0 % 1440))
        free = [s for s in ust if not s["busy"]]
        s = min(free, key=lambda s: (corridor.unit_eta_to_scene(s["u"], c.chainage, c.cw, night), s["u"].unit_id))
        s["busy"], s["evt"] = True, env.event()
        eta_scene = corridor.unit_eta_to_scene(s["u"], c.chainage, c.cw, night)
        yield env.timeout(config.UNIT_ACCEPT_DELAY_MIN + (env.now - t0) * 0 + eta_scene)
        t_scene = env.now
        yield env.timeout(config.LOAD_MIN)
        online = [h for h in hospitals if h.online]
        nearest = min(online, key=lambda h: (corridor.scene_to_hospital_eta(c.chainage, c.cw, h, night), h.hospital_id))
        need_key = pick_need_key(c, nearest, share)
        needs = NEED_SETS[need_key]
        unstable = c.u3 < UNSTABLE_P[need_key]
        base_min = env.now - t0
        r = rank_hospitals(c.chainage, c.cw, needs, hospitals, 19 * 60, night, config.TAU_MIN, base_min=base_min)
        n_eta = corridor.scene_to_hospital_eta(c.chainage, c.cw, nearest, night)
        nearest_meets = all(getattr(nearest, x, False) for x in needs)
        second = False
        no_capable = r.chosen is None
        cause = ""
        direct_def = None if r.chosen_eta is None else base_min + r.chosen_eta  # counterfactual: go straight to the capable hospital
        if policy == "baseline":
            first_h, first_eta = nearest, n_eta
        else:
            over60 = (not no_capable) and (base_min + r.chosen_eta > config.E3_HOSPITAL_ETA_MIN)
            stabilise_by_e3 = over60 and {"drafted": True, "unstable_only": unstable, "off": False}[e3_mode]
            if no_capable or stabilise_by_e3:
                first_h, first_eta = nearest, n_eta  # E3: stabilise at the nearest hospital, plan a transfer
                if not no_capable:
                    cause = "E3: capable hospital known but crash-to-arrival would exceed 60 min" + (" (patient unstable)" if e3_mode == "unstable_only" else "")
                elif any(h.hospital_id in r.stale for h in hospitals if all(getattr(h, x, False) for x in needs)):
                    cause = "stale capability data (a hospital that may meet the need is older than 12 h)"
                else:
                    cause = "no hospital in the data meets the need"
            else:
                first_h, first_eta = r.chosen, r.chosen_eta
        yield env.timeout(first_eta)
        t_first = env.now
        if all(getattr(first_h, x, False) for x in needs) and first_h.hospital_id in {c_.hospital.hospital_id for c_ in r.capable} | ({nearest.hospital_id} if nearest_meets else set()):
            t_def = t_first
            cause = ""
        else:
            second = True
            tt = transfer_time(first_h, needs, hospitals, night)
            t_def = None if (tt is None) else t_first + delay + tt
            if not cause:
                cause = "other: first hospital did not meet the need"
        rows.append({"t": t0, "idx": c.idx, "to_scene": t_scene - t0, "def": None if t_def is None else t_def - t0, "second": second, "no_capable": t_def is None,
                     "nearest_lacks": not nearest_meets, "waited": (t_scene - t0 - config.UNIT_ACCEPT_DELAY_MIN - eta_scene) > 0.5,
                     "cause": cause if second else "", "direct_def": direct_def, "first_h": first_h.hospital_id, "unstable": unstable})
        yield env.timeout(config.HANDOVER_MIN)
        hx = first_h.exit_chainage_km
        back = corridor.route_legs((hx, c.cw), (s["u"].base_chainage_km, s["u"].base_carriageway), corridor.speed_kmh("ambulance", "expressway", night))
        yield env.timeout(first_h.access_km / corridor.speed_kmh("ambulance", "access", night) * 60 + corridor.legs_minutes(back))
        s["busy"] = False
        s["evt"].succeed()

    for c in crashes:
        env.process(proc(c))
    env.run()
    return rows


def pct(xs, q):
    return float(np.percentile(xs, q)) if xs else float("nan")


def decompose(rb, ro):
    """Split the crashes by whether the nearest hospital already meets the need, and explain our remaining second transfers."""
    from collections import Counter
    b_by, o_by = {r["idx"]: r for r in rb}, {r["idx"]: r for r in ro}
    ids = sorted(b_by)
    A = [i for i in ids if not b_by[i]["nearest_lacks"]]
    B = [i for i in ids if b_by[i]["nearest_lacks"]]
    same_A = sum(1 for i in A if b_by[i]["def"] is not None and o_by[i]["def"] is not None and abs(b_by[i]["def"] - o_by[i]["def"]) <= 0.5) / max(1, len(A))
    pairs = [(b_by[i]["def"], o_by[i]["def"]) for i in B if b_by[i]["def"] is not None and o_by[i]["def"] is not None]
    sav = [b - o for b, o in pairs]
    causes = Counter(o_by[i]["cause"] for i in ids if o_by[i]["second"])
    e3 = [(o_by[i]["def"], o_by[i]["direct_def"]) for i in ids if o_by[i]["cause"].startswith("E3") and o_by[i]["def"] is not None and o_by[i]["direct_def"] is not None]
    diffA = [i for i in A if not (b_by[i]["def"] is not None and o_by[i]["def"] is not None and abs(b_by[i]["def"] - o_by[i]["def"]) <= 0.5)]
    diffA_hosp = sum(1 for i in diffA if b_by[i]["first_h"] != o_by[i]["first_h"])
    # counterfactual: ours, but E3 crashes go straight to the capable hospital (same ambulance timing; not what the engine does)
    sav_direct = [b_by[i]["def"] - (o_by[i]["direct_def"] if o_by[i]["cause"].startswith("E3") else o_by[i]["def"]) for i in B
                  if b_by[i]["def"] is not None and o_by[i]["def"] is not None and (o_by[i]["direct_def"] is not None or not o_by[i]["cause"].startswith("E3"))]
    e3_in_B = sum(1 for i in B if o_by[i]["cause"].startswith("E3")) / max(1, len(B))
    return {"diffA_n": len(diffA), "diffA_hosp": diffA_hosp, "sav_direct_med": statistics.median(sav_direct) if sav_direct else float("nan"),
            "sav_direct_p90": pct(sav_direct, 90), "e3_in_B": e3_in_B, "n_A": len(A),
            "n": len(ids), "share_A": len(A) / len(ids), "share_B": len(B) / len(ids), "same_A": same_A, "n_pairs": len(pairs),
            "base_med_B": statistics.median([b for b, _ in pairs]) if pairs else float("nan"), "ours_med_B": statistics.median([o for _, o in pairs]) if pairs else float("nan"),
            "sav_med": statistics.median(sav) if sav else float("nan"), "sav_p90": pct(sav, 90), "sav_p10": pct(sav, 10),
            "faster": sum(1 for x in sav if x > 0.5) / max(1, len(sav)), "slower": sum(1 for x in sav if x < -0.5) / max(1, len(sav)),
            "causes": dict(causes), "second_all": sum(1 for r in ro if r["second"]) / len(ids),
            "e3_n": len(e3), "e3_direct_faster": sum(1 for d, dd in e3 if dd < d - 0.5) / max(1, len(e3)),
            "e3_median_cost": statistics.median([d - dd for d, dd in e3]) if e3 else float("nan"),
            "base_med_all": statistics.median([r["def"] for r in rb if r["def"] is not None]), "ours_med_all": statistics.median([r["def"] for r in ro if r["def"] is not None])}


def summarise(rows):
    d = [r["def"] for r in rows if r["def"] is not None]
    return {"n": len(rows), "median_def": statistics.median(d) if d else float("nan"), "p90_def": pct(d, 90),
            "second_transfer": sum(r["second"] for r in rows) / len(rows), "within_60": sum(1 for r in rows if r["def"] is not None and r["def"] <= 60) / len(rows),
            "no_capable_in_system": sum(r["no_capable"] for r in rows) / len(rows), "median_to_scene": statistics.median(r["to_scene"] for r in rows),
            "waited_for_ambulance": sum(r["waited"] for r in rows) / len(rows), "realised_nearest_lacks": sum(r["nearest_lacks"] for r in rows) / len(rows)}


def paired(rb, ro, group: str = "all"):
    """Per-crash differences, baseline minus ours (positive = ours reaches definitive care sooner). group: all | lacks | meets."""
    b_by, o_by = {r["idx"]: r for r in rb}, {r["idx"]: r for r in ro}
    ids = [i for i in sorted(b_by) if group == "all" or (b_by[i]["nearest_lacks"] == (group == "lacks"))]
    d = [b_by[i]["def"] - o_by[i]["def"] for i in ids if b_by[i]["def"] is not None and o_by[i]["def"] is not None]
    bm = [b_by[i]["def"] for i in ids if b_by[i]["def"] is not None]
    om = [o_by[i]["def"] for i in ids if o_by[i]["def"] is not None]
    return {"n": len(ids), "n_pairs": len(d), "med": statistics.median(d) if d else float("nan"), "p90": pct(d, 90), "p10": pct(d, 10),
            "faster": sum(1 for x in d if x > 0.5) / max(1, len(d)), "equal": sum(1 for x in d if abs(x) <= 0.5) / max(1, len(d)),
            "slower": sum(1 for x in d if x < -0.5) / max(1, len(d)),
            "diff_of_medians": (statistics.median(bm) - statistics.median(om)) if bm and om else float("nan"),
            "second": sum(1 for i in ids if o_by[i]["second"]) / max(1, len(ids)),
            "within60": sum(1 for i in ids if o_by[i]["def"] is not None and o_by[i]["def"] <= 60) / max(1, len(ids)),
            "base_within60": sum(1 for i in ids if b_by[i]["def"] is not None and b_by[i]["def"] <= 60) / max(1, len(ids))}


def fmt_p(p):
    return (f"{p['med']:+.0f} | {p['p90']:+.0f} | {p['p10']:+.0f} | {p['faster']:.0%} / {p['equal']:.0%} / {p['slower']:.0%}")


PAIR_HEAD = "median diff | p90 diff | p10 diff | faster / equal / slower"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=500)
    ap.add_argument("--days", type=int, default=60)
    ap.add_argument("--seed", type=int, default=20261219)
    a = ap.parse_args()
    t_start = time.time()
    hosp, ambs = load()
    L = corridor.get_corridor().length_km
    crashes = gen_crashes(a.n, a.days, a.seed, L)
    zones = crash_zones()
    runs: Dict = {}  # (mode, share, delay) -> (rb, ro)
    out_rows = []
    for share in SHARES + [REF_SHARE]:
        for delay in DELAYS if share != REF_SHARE else [40]:
            rb = run_policy("baseline", crashes, hosp, ambs, share, delay)
            for mode in E3_MODES:
                ro = run_policy("ours", crashes, hosp, ambs, share, delay, mode)
                runs[(mode, share, delay)] = (rb, ro)
                sb, so = summarise(rb), summarise(ro)
                for grp in ("all", "lacks", "meets"):
                    p = paired(rb, ro, grp)
                    out_rows.append({"e3_mode": mode, "nearest_lacks_target": share, "handling_delay_min": delay, "group": grp, "n": p["n"],
                                     "paired_median_diff": round(p["med"], 2), "paired_p90_diff": round(p["p90"], 2), "paired_p10_diff": round(p["p10"], 2),
                                     "share_faster": round(p["faster"], 3), "share_equal": round(p["equal"], 3), "share_slower": round(p["slower"], 3),
                                     "diff_of_medians_secondary": round(p["diff_of_medians"], 2), "ours_second_transfer": round(p["second"], 3),
                                     "within60_baseline": round(p["base_within60"], 3), "within60_ours": round(p["within60"], 3),
                                     "baseline_median_all": round(sb["median_def"], 2), "ours_median_all": round(so["median_def"], 2),
                                     "waited_baseline": round(sb["waited_for_ambulance"], 3), "waited_ours": round(so["waited_for_ambulance"], 3),
                                     "reference_cell": share == REF_SHARE})
    RESULTS.mkdir(exist_ok=True)
    with open(RESULTS / "compare_policies.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(out_rows[0])); w.writeheader(); w.writerows(out_rows)

    P = lambda m, s, d, g="lacks": paired(*runs[(m, s, d)], g)  # noqa: E731
    md = ["# Policy comparison: nearest hospital (baseline) vs nearest capable hospital (ours)\n",
          f"N = {a.n} simulated crashes over {a.days} days, seed {a.seed}, {len(ambs)} ambulances (busy while serving: scene + transport + handover + return). "
          f"Placement: {'weighted by data/crash_zones.json' if zones else 'UNIFORM along the corridor (data/crash_zones.json not present yet)'}.\n",
          "Times are minutes from the crash (first alarm) to arrival at a hospital that can treat the injury (**definitive care**, including the handling delay and second leg "
          "of any transfer). Both policies see the same crashes, the same ambulance fleet and use the engine's own ETA, ranking and transfer code.\n",
          "**Main metric: paired per-crash difference, baseline minus ours** (positive = ours reaches definitive care sooner for that crash). For each comparison: "
          "median and 90th percentile of the per-crash differences (p10 shown for the downside), and the share of crashes where ours is faster / equal (within 0.5 min) / slower. "
          "The difference of the two medians is kept only as a secondary line, because it can move when no single crash changes much.\n",
          "**E3 modes** (what happens when crash-to-arrival at a capable hospital would exceed 60 min and there is no air ambulance):",
          "- `drafted`: the current table, always stabilise at the nearest hospital, then transfer.",
          "- `unstable_only` (ASSUMED rule, pending clinician review): stabilise first only if unresponsive = yes AND (major bleeding OR trapped); otherwise go direct. "
          f"In this comparison the patient's state is sampled per need with ASSUMED probabilities {UNSTABLE_P}.",
          "- `off`: always go direct to the nearest capable hospital; E3 only flags an air ambulance when one is available (none here).",
          "When no hospital in the data can meet the need, every mode goes to the nearest hospital.\n"]
    md += ["## Headline: crashes whose nearest hospital cannot treat the injury (target 0.5, handling delay 40 min)\n",
           "This is the only group where the policies can differ by design.\n",
           f"| E3 mode | crashes in group | {PAIR_HEAD} | ours needs a 2nd transfer | within 60 min, baseline / ours |", "|---|---|---|---|---|---|---|---|"]
    for m in E3_MODES:
        p = P(m, 0.5, 40)
        md.append(f"| {m} | {p['n']} | {fmt_p(p)} | {p['second']:.0%} | {p['base_within60']:.0%} / {p['within60']:.0%} |")
    md.append("\nSecondary (difference of medians, NOT a per-crash saving): " + "; ".join(f"{m} {P(m, 0.5, 40)['diff_of_medians']:+.0f} min" for m in E3_MODES) + ".\n")
    md += ["## All crashes (target 0.5, handling delay 40 min)\n", f"| E3 mode | {PAIR_HEAD} | ours needs a 2nd transfer | within 60 min, baseline / ours | diff of medians (secondary) |", "|---|---|---|---|---|---|---|---|"]
    for m in E3_MODES:
        p = P(m, 0.5, 40, "all")
        md.append(f"| {m} | {fmt_p(p)} | {p['second']:.0%} | {p['base_within60']:.0%} / {p['within60']:.0%} | {p['diff_of_medians']:+.0f} |")
    md += ["\n## Crashes whose nearest hospital CAN treat (target 0.5, delay 40): the knock-on cost\n",
           "Both policies normally pick the same hospital here, so any difference is a side effect: a different hospital inside the 5 min near-tie band, "
           "or ambulances kept busy longer by other crashes' longer direct trips, so this crash waits for an ambulance.\n",
           f"| E3 mode | n | {PAIR_HEAD} | crashes that waited for an ambulance, baseline / ours |", "|---|---|---|---|---|---|---|"]
    for m in E3_MODES:
        p = P(m, 0.5, 40, "meets")
        rb_, ro_ = runs[(m, 0.5, 40)]
        md.append(f"| {m} | {p['n']} | {fmt_p(p)} | {summarise(rb_)['waited_for_ambulance']:.0%} / {summarise(ro_)['waited_for_ambulance']:.0%} |")
    md += ["\n## Full sweep: E3 mode x nearest-lacks share x handling delay\n",
           "Group = crashes whose nearest hospital cannot treat. Differences are baseline minus ours, minutes.\n",
           f"| E3 mode | lacks | delay | n | {PAIR_HEAD} | diff of medians (secondary) | all crashes: median diff / faster / slower |", "|---|---|---|---|---|---|---|---|---|---|"]
    for m in E3_MODES:
        for s_ in SHARES + [REF_SHARE]:
            for d_ in DELAYS if s_ != REF_SHARE else [40]:
                p, q = P(m, s_, d_), P(m, s_, d_, "all")
                tag = f"{s_:.3f} (ref)" if s_ == REF_SHARE else f"{s_:.1f}"
                md.append(f"| {m} | {tag} | {d_} | {p['n']} | {fmt_p(p)} | {p['diff_of_medians']:+.0f} | {q['med']:+.0f} / {q['faster']:.0%} / {q['slower']:.0%} |")
    # decomposition and causes, drafted mode
    dec = decompose(*runs[("drafted", 0.5, 40)])
    md += ["\n## Why `drafted` still has second transfers (target 0.5, delay 40)\n", "| cause | crashes | share of all crashes |", "|---|---|---|"]
    for k, v in sorted(dec["causes"].items(), key=lambda kv: -kv[1]):
        md.append(f"| {k} | {v} | {v / dec['n']:.1%} |")
    md += ["", f"These are the E3 rule as drafted (not a code bug). Going straight to the capable hospital would have been faster in {dec['e3_direct_faster']:.0%} of those {dec['e3_n']} crashes "
           f"(median {dec['e3_median_cost']:.0f} min), which is why the `unstable_only` and `off` modes are compared. In the group where the nearest hospital already meets the need, "
           f"{dec['diffA_n']} of {dec['n_A']} crashes differ by more than 0.5 min: {dec['diffA_hosp']} because ours chose another hospital inside the 5 min near-tie band, the rest because the policies keep "
           "ambulances busy for different times, so a later crash can wait under one policy and not the other.",
           "\n## Caution on `off` and `unstable_only`\n",
           "This model counts only minutes to definitive care. It gives no value to stabilising a patient who might not survive a long unmonitored drive, which is the clinical reason for E3. "
           "So `off` looks best here by construction. The choice between modes is a clinical decision; these numbers show the time cost of each, nothing more.",
           "\n## Realism notes\n"]
    rb = runs[("drafted", 0.5, 40)][0]
    sb = summarise(rb)
    md += [f"- Realised share of crashes whose nearest hospital lacks the need at target 0.5: {sb['realised_nearest_lacks']:.2f}.",
           f"- Crashes that waited for a free ambulance (baseline, target 0.5, delay 40): {sb['waited_for_ambulance']:.1%}. No 108 back-up in this comparison.",
           f"- Crashes where no hospital in the data meets the need: {sb['no_capable_in_system']:.1%} (excluded from paired differences).",
           "- 0.677 is the referral share reported for a Puducherry tertiary centre (JEHP 2021, as cited in the brief). A reference point, not a calibrated target.",
           "\n## Assumptions (all ASSUMED unless stated)\n",
           f"- Speeds, turn time, load/handover: `src/config.py`. Accept delay {config.UNIT_ACCEPT_DELAY_MIN} min; load {config.LOAD_MIN} min; handover {config.HANDOVER_MIN} min; tau {config.TAU_MIN} min; E3 limit {config.E3_HOSPITAL_ETA_MIN} min; no air ambulance.",
           f"- Collision mix {MIX}; need mix {NEED_W}; unstable probability per need {UNSTABLE_P}; hour weights favour 18:00-21:00. MoRTH 2025 shares not entered.",
           "- Hospital capabilities and unit sites are ASSUMED (OSM names and coordinates are real). The nearest-lacks share is a sensitivity parameter, not a measurement.",
           f"\nRuntime: {time.time() - t_start:.0f} s."]
    (RESULTS / "compare_policies.md").write_text("\n".join(md) + "\n", encoding="utf-8")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    colors = {"drafted": "#6B7280", "unstable_only": "#D97706", "off": "#1D6FD6"}
    fig, axes = plt.subplots(1, 3, figsize=(12, 4.2), sharey=True)
    for ax, d_ in zip(axes, DELAYS):
        for m in E3_MODES:
            ax.plot(SHARES, [P(m, s_, d_)["med"] for s_ in SHARES], "o-", color=colors[m], lw=2, label=f"E3 {m}")
        ax.axhline(0, color="#9CA3AF", lw=1)
        ax.set_title(f"handling delay {d_} min", fontsize=10)
        ax.set_xlabel("share of crashes whose nearest hospital cannot treat"); ax.set_xticks(SHARES)
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
        ax.grid(axis="y", alpha=0.25)
    axes[0].set_ylabel("median per-crash saving, min\n(baseline minus ours, nearest cannot treat)")
    axes[0].legend(frameon=False, fontsize=8, loc="upper left")
    fig.suptitle(f"Simulated: {a.n} crashes, assumed capabilities and speeds. Paired per-crash saving by E3 mode.", fontsize=9, y=0.99)
    fig.tight_layout()
    fig.savefig(RESULTS / "compare_policies.png", dpi=130)
    for m in E3_MODES:
        p, q = P(m, 0.5, 40), P(m, 0.5, 40, "all")
        print(f"[{m}] nearest-cannot-treat (n={p['n']}): median diff {p['med']:+.0f}, p90 {p['p90']:+.0f}, faster/equal/slower {p['faster']:.0%}/{p['equal']:.0%}/{p['slower']:.0%}; "
              f"all crashes median diff {q['med']:+.0f}, faster {q['faster']:.0%}, slower {q['slower']:.0%}")
    print(f"done in {time.time() - t_start:.0f} s; wrote results/compare_policies.csv/.md/.png")


if __name__ == "__main__":
    main()
