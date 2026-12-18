"""
MVP 3: coverage along the corridor and the best place for ONE extra ambulance.

    python -m scripts.coverage

For every 100 m segment of each carriageway: fastest ambulance ETA (share within 10 min) and ETA to a capable hospital
(share within 60 min). Weighted by data/crash_zones.json if present, else uniform. Then greedy maximal-covering placement
of one extra ambulance among candidate sites (OSM toll/fuel sites, else evenly spaced points). Uses the engine's own ETA
functions. Writes results/coverage.csv, results/coverage.png and results/coverage_segments.json (used by /api/coverage).
"""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import config, corridor  # noqa: E402
from src.engine.hospital import rank_hospitals  # noqa: E402
from src.models import Hospital, Unit  # noqa: E402

NEED = ["trauma_bay", "blood_bank", "general_surgery"]  # a representative "capable" need (H2)


def main() -> None:
    corr = corridor.get_corridor()
    hosp = [Hospital(**h) for h in json.loads((config.DATA / "hospitals.json").read_text(encoding="utf-8"))]
    units = [Unit(**u) for u in json.loads((config.DATA / "units.json").read_text(encoding="utf-8"))["units"] if u["type"] == "ambulance"]
    night = True  # night is the default demo case, so coverage is shown for night speeds
    step = 0.5  # km; 5 consecutive 100 m segments share one value (the engine is the same, the plot is smoother)
    cks = list(np.arange(0.0, corr.length_km, step))
    zones = (config.DATA / "crash_zones.json")
    zones = json.loads(zones.read_text(encoding="utf-8")) if zones.exists() else None

    def weight(ch: float) -> float:
        if not zones:
            return 1.0
        return sum(z["weight"] for z in zones if z["from_km"] <= ch <= z["to_km"]) or 0.05

    cands = [{"name": s["name"], "chainage_km": s["chainage_km"]} for s in corr.sites if s.get("kind") in ("toll", "site")]
    if len(cands) < 4:
        cands = [{"name": f"evenly spaced {k}", "chainage_km": round(k * corr.length_km / 12, 2)} for k in range(1, 12)]
    seen, uniq = set(), []
    for c in cands:
        k = round(c["chainage_km"])
        if k not in seen:
            seen.add(k); uniq.append(c)
    cands = uniq

    def amb(uid, ch, cw):
        return Unit(unit_id=uid, type="ambulance", name=uid, base_site="x", base_chainage_km=ch, base_carriageway=cw, chainage_km=ch, carriageway=cw)

    def eval_fleet(fleet):
        rows = []
        for cw in corridor.DIR:
            for ch in cks:
                eta = min(corridor.unit_eta_to_scene(u, ch, cw, night) for u in fleet)
                r = rank_hospitals(ch, cw, NEED, hosp, 19 * 60, night, config.TAU_MIN)
                h_eta = r.chosen_eta if r.chosen_eta is not None else 999.0
                rows.append({"carriageway": cw, "chainage_km": round(float(ch), 2), "amb_eta_min": round(eta, 1), "capable_hospital_eta_min": round(h_eta, 1), "w": weight(ch)})
        return rows

    def share(rows):
        w = sum(r["w"] for r in rows)
        return (sum(r["w"] for r in rows if r["amb_eta_min"] <= 10) / w, sum(r["w"] for r in rows if r["amb_eta_min"] + config.LOAD_MIN + r["capable_hospital_eta_min"] <= 60) / w)

    base_rows = eval_fleet(units)
    b10, b60 = share(base_rows)
    best = None
    for c in cands:
        for cw in corridor.DIR:
            rows = eval_fleet(units + [amb("EXTRA", c["chainage_km"], cw)])
            s10, s60 = share(rows)
            if best is None or s10 > best[0] + 1e-9:
                best = (s10, s60, c, cw, rows)
    e10, e60, site, cw, new_rows = best
    print(f"Baseline ({len(units)} ambulances, night): {b10:.0%} of corridor within 10 min of an ambulance; {b60:.0%} reaching a capable hospital within 60 min of the crash")
    print(f"+1 ambulance at '{site['name']}' km {site['chainage_km']} {cw}: {e10:.0%} within 10 min; {e60:.0%} within 60 min")

    config.RESULTS.mkdir(exist_ok=True)
    with open(config.RESULTS / "coverage.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["carriageway", "chainage_km", "baseline_amb_eta_min", "plus1_amb_eta_min", "capable_hospital_eta_min"])
        for a, b in zip(base_rows, new_rows):
            w.writerow([a["carriageway"], a["chainage_km"], a["amb_eta_min"], b["amb_eta_min"], a["capable_hospital_eta_min"]])
    seg = {"night": night, "need": NEED, "baseline": {"within_10": float(b10), "within_60": float(b60)}, "plus1": {"site": site, "carriageway": cw, "within_10": float(e10), "within_60": float(e60)},
           "weighting": "crash_zones.json" if zones else "uniform (no crash zones yet)",
           "segments": [{"cw": a["carriageway"], "km": a["chainage_km"], "eta": a["amb_eta_min"], "eta_plus1": b["amb_eta_min"],
                         "ok60": bool(a["amb_eta_min"] + config.LOAD_MIN + a["capable_hospital_eta_min"] <= 60)} for a, b in zip(base_rows, new_rows)]}
    (config.RESULTS / "coverage_segments.json").write_text(json.dumps(seg), encoding="utf-8")

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(2, 1, figsize=(11, 5.6), sharex=True)
    for ax, cwn in zip(axes, corridor.DIR):
        xs = [r["chainage_km"] for r in base_rows if r["carriageway"] == cwn]
        ax.step(xs, [r["amb_eta_min"] for r in base_rows if r["carriageway"] == cwn], where="post", color="#6B7280", lw=2, label="today: nearest ambulance ETA")
        ax.step(xs, [r["amb_eta_min"] for r in new_rows if r["carriageway"] == cwn], where="post", color="#1D6FD6", lw=2, label=f"with +1 ambulance at km {site['chainage_km']:g}")
        ax.axhline(10, color="#D14343", ls="--", lw=1)
        ax.text(0.5, 10.8, "10 min target", color="#D14343", fontsize=8)
        ax.set_ylabel("minutes"); ax.set_title(cwn.replace("_", "-") + " carriageway", fontsize=10, loc="left")
        ax.set_ylim(0, 60)
        for sp in ("top", "right"):
            ax.spines[sp].set_visible(False)
        ax.grid(axis="y", alpha=0.25)
    axes[0].legend(frameon=False, fontsize=8, loc="upper right")
    axes[1].set_xlabel("chainage (km from Kalamboli)")
    fig.suptitle(f"Simulated coverage at night, assumed unit sites. Within 10 min: {b10:.0%} -> {e10:.0%} with one extra ambulance", fontsize=9)
    fig.tight_layout()
    fig.savefig(config.RESULTS / "coverage.png", dpi=130)
    print("wrote results/coverage.csv, coverage.png, coverage_segments.json")


if __name__ == "__main__":
    main()

