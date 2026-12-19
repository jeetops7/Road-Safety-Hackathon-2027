"""
Hospital choice (Python, not a decision table).

  C  = hospitals that meet the need (capability older than 12 h counts as unknown -> not in C)
  h* = argmin ETA over C
  T  = near-tie set {h in C : ETA <= ETA(h*) + tau}      (tau = config.TAU_MIN, one editable cell)
  inside T prefer a PM RAHAT designated hospital, then more free ICU beds; otherwise take h*.
A conscious, stable victim asking for cashless care goes to the nearest designated hospital in C
if it is still within the time limit. If the projected crash-to-arrival exceeds 60 min, E3 takes over.

Pure and deterministic: ties are broken by (ETA, hospital_id).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set

from .. import config, corridor
from ..models import Hospital


@dataclass
class Candidate:
    hospital: Hospital
    eta_min: float


@dataclass
class Ranking:
    chosen: Optional[Hospital]
    chosen_eta: Optional[float]
    capable: List[Candidate]  # C, nearest first
    near_tie: List[str]  # hospital ids in T
    reason: str
    nearest_any: Optional[Candidate]  # nearest hospital with a casualty department (stabilise-and-transfer target)
    stale: List[str] = field(default_factory=list)  # hospitals excluded because their capability is older than 12 h
    ordered: List[Candidate] = field(default_factory=list)  # chosen first, then the rest of C by ETA

    def summary(self) -> Dict[str, Any]:
        return {"chosen": self.chosen.hospital_id if self.chosen else None, "chosen_eta_min": self.chosen_eta,
                "capable": [{"id": c.hospital.hospital_id, "eta_min": round(c.eta_min, 1)} for c in self.capable[:6]],
                "near_tie": self.near_tie, "stale_excluded": self.stale, "reason": self.reason}


NEED_FIELDS = ("ct_24x7", "neurosurgery_on_call", "trauma_bay", "blood_bank", "general_surgery", "burns_unit", "orthopaedics", "casualty")


def meets(h: Hospital, needs: Iterable[str]) -> bool:
    return h.online and all(bool(getattr(h, n, False)) for n in needs)


def capability_known(h: Hospital, now_min: float) -> bool:
    return (now_min - h.capability_updated_min) <= config.CAPABILITY_STALE_H * 60.0


def rank_hospitals(chainage_km: float, carriageway: str, needs: Sequence[str], hospitals: Sequence[Hospital], now_min: float,
                   night: bool = False, tau_min: float = config.TAU_MIN, cashless: bool = False, stable: bool = False,
                   base_min: float = 0.0, limit_min: float = config.GOLDEN_HOUR_MIN) -> Ranking:
    """Rank hospitals for one patient. `base_min` = minutes already elapsed/needed before the ambulance leaves the scene."""
    etas = {h.hospital_id: corridor.scene_to_hospital_eta(chainage_km, carriageway, h, night) for h in hospitals if h.online}
    stale = sorted(h.hospital_id for h in hospitals if not capability_known(h, now_min))
    capable = sorted((Candidate(h, etas[h.hospital_id]) for h in hospitals
                      if h.online and capability_known(h, now_min) and meets(h, needs)),
                     key=lambda c: (c.eta_min, c.hospital.hospital_id))
    anyc = sorted((Candidate(h, etas[h.hospital_id]) for h in hospitals if h.online and h.casualty),
                  key=lambda c: (c.eta_min, c.hospital.hospital_id))
    nearest_any = anyc[0] if anyc else None
    if not capable:
        return Ranking(None, None, [], [], "no hospital known to meet the need (capability unknown or missing)", nearest_any, stale)

    best = capable[0]
    tie = [c for c in capable if c.eta_min <= best.eta_min + tau_min + 1e-9]
    chosen, reason = best, f"nearest capable hospital ({best.eta_min:.1f} min)"
    if cashless and stable:
        designated = [c for c in capable if c.hospital.pm_rahat_designated and base_min + c.eta_min <= limit_min]
        if designated:
            chosen, reason = designated[0], f"cashless request: nearest PM RAHAT designated hospital in C ({designated[0].eta_min:.1f} min, within the {limit_min:.0f} min limit)"
    if chosen is best and len(tie) > 1:
        pick = sorted(tie, key=lambda c: (not c.hospital.pm_rahat_designated, -c.hospital.icu_beds_free, c.eta_min, c.hospital.hospital_id))[0]
        if pick is not best:
            chosen = pick
            reason = (f"inside the {tau_min:.0f} min near-tie band ({len(tie)} hospitals): prefer "
                      f"{'PM RAHAT designated, ' if pick.hospital.pm_rahat_designated else ''}{pick.hospital.icu_beds_free} free ICU beds "
                      f"(+{pick.eta_min - best.eta_min:.1f} min)")
        else:
            reason = f"nearest capable hospital ({best.eta_min:.1f} min); also best by RAHAT/ICU inside the {tau_min:.0f} min band"
    ordered = [chosen] + [c for c in capable if c is not chosen]
    return Ranking(chosen.hospital, chosen.eta_min, capable, [c.hospital.hospital_id for c in tie], reason, nearest_any, stale, ordered)


def transfer_eta(a: Hospital, needs: Sequence[str], hospitals: Sequence[Hospital], night: bool, now_min: float = 19 * 60):
    """Road time hospital `a` -> nearest hospital that meets `needs` (access leg + expressway + access leg), excluding the handling delay.
    Returns (minutes, target hospital) or (None, None) when no other hospital qualifies. Shared by the simulator and compare_policies."""
    to_exit = a.access_km / corridor.speed_kmh("ambulance", "access", night) * 60
    best = (None, None)
    for cw in corridor.DIR:
        r = rank_hospitals(a.exit_chainage_km, cw, needs, [h for h in hospitals if h.hospital_id != a.hospital_id], now_min, night, 0.0)
        if r.chosen_eta is not None and (best[0] is None or r.chosen_eta < best[0]):
            best = (r.chosen_eta, r.chosen)
    return (None, None) if best[0] is None else (to_exit + best[0], best[1])
