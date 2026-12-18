"""
Corridor geometry, locating a point on it, and travel-time (ETA) functions.

The expressway is two directed carriageways that share one chainage axis (km from Kalamboli):
``pune_bound`` is driven in increasing chainage, ``mumbai_bound`` in decreasing chainage.
A vehicle can only change carriageway at an interchange (turn time ``INTERCHANGE_TURN_MIN``).

Public functions (as specified in the brief):
  locate(lat, lon)                                      -> (chainage_km, carriageway, snap_distance_m)
  unit_eta_to_scene(unit, chainage_km, carriageway)     -> minutes   (handles the wrong-carriageway detour)
  scene_to_hospital_eta(chainage_km, carriageway, hospital) -> minutes (expressway to an exit, then an access road)
Pure functions of their inputs: no clock, no randomness, no network.
"""

from __future__ import annotations

import bisect
import json
import math
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from . import config

DIR = {"pune_bound": 1, "mumbai_bound": -1}
OTHER = {"pune_bound": "mumbai_bound", "mumbai_bound": "pune_bound"}


# ---------------------------------------------------------------------------
# speeds
# ---------------------------------------------------------------------------
def speed_kmh(unit_type: str, road: str = "expressway", night: bool = False) -> float:
    """km/h for a unit type on 'expressway' or 'access' roads. All values are ASSUMED (config.SPEEDS)."""
    if road == "access":
        return config.SPEEDS["ambulance_access_night" if night else "ambulance_access"]
    key = f"{unit_type}_expressway" + ("_night" if night else "")
    return config.SPEEDS[key]


def _unit_type(u: Any) -> str:
    return u["type"] if isinstance(u, dict) else u.type


def _unit_pos(u: Any) -> Tuple[float, str]:
    return (u["chainage_km"], u["carriageway"]) if isinstance(u, dict) else (u.chainage_km, u.carriageway)


# ---------------------------------------------------------------------------
# geometry
# ---------------------------------------------------------------------------
class Corridor:
    def __init__(self, path=None) -> None:
        path = path or (config.DATA / "corridor.json")
        raw = json.loads(path.read_text(encoding="utf-8"))
        self.raw = raw
        self.length_km: float = raw["length_km"]
        self.step_km = raw["step_m"] / 1000.0
        self.source: str = raw["source"]
        self.pts: Dict[str, np.ndarray] = {cw: np.array(raw["carriageways"][cw]["points"], dtype=float) for cw in DIR}
        n = len(self.pts["pune_bound"])
        self.chainage = np.minimum(np.arange(n) * self.step_km, self.length_km)
        self.chainage[-1] = self.length_km
        self.lat0, self.lon0 = 18.8, 73.4
        self.kx = 111_320 * math.cos(math.radians(self.lat0))
        self.ky = 110_574.0
        self.xy = {cw: self._xy(p) for cw, p in self.pts.items()}
        # interchanges: merge ones closer than 0.5 km, keep names
        js = sorted(raw["interchanges"], key=lambda j: j["chainage_km"])
        merged: List[dict] = []
        for j in js:
            if merged and j["chainage_km"] - merged[-1]["chainage_km"] < 0.5:
                if merged[-1].get("name", "junction") == "junction" and j.get("name", "junction") != "junction":
                    merged[-1] = {**j}
                continue
            merged.append({**j})
        self.interchanges = merged
        self.ix_km = [j["chainage_km"] for j in merged]
        self.sites = raw.get("sites", [])

    # -- helpers
    def _xy(self, p: np.ndarray) -> np.ndarray:
        return np.column_stack([(p[:, 1] - self.lon0) * self.kx, (p[:, 0] - self.lat0) * self.ky])

    def latlon_at(self, chainage_km: float, carriageway: str) -> Tuple[float, float]:
        c = min(max(chainage_km, 0.0), self.length_km)
        i = min(int(c / self.step_km), len(self.chainage) - 2)
        c0, c1 = self.chainage[i], self.chainage[i + 1]
        f = 0.0 if c1 == c0 else (c - c0) / (c1 - c0)
        a, b = self.pts[carriageway][i], self.pts[carriageway][i + 1]
        return float(a[0] + (b[0] - a[0]) * f), float(a[1] + (b[1] - a[1]) * f)

    def polyline(self, carriageway: str, c_from: float, c_to: float) -> List[List[float]]:
        """Points along a carriageway between two chainages, in the order of travel."""
        lo, hi = sorted((c_from, c_to))
        i0 = int(math.ceil(lo / self.step_km - 1e-9))
        i1 = int(math.floor(hi / self.step_km + 1e-9))
        pts = [list(self.latlon_at(lo, carriageway))]
        pts += [[float(x[0]), float(x[1])] for x in self.pts[carriageway][i0:i1 + 1]]
        pts.append(list(self.latlon_at(hi, carriageway)))
        return pts if c_to >= c_from else pts[::-1]

    # -- locate
    def locate(self, lat: float, lon: float) -> Tuple[float, str, float]:
        px, py = (lon - self.lon0) * self.kx, (lat - self.lat0) * self.ky
        best = (1e18, 0.0, "pune_bound")
        for cw in DIR:
            xy = self.xy[cw]
            d2 = (xy[:, 0] - px) ** 2 + (xy[:, 1] - py) ** 2
            i = int(np.argmin(d2))
            for j in (max(0, i - 1), i):  # refine by projecting onto the two adjacent segments
                if j + 1 >= len(xy):
                    continue
                a, b = xy[j], xy[j + 1]
                ab = b - a
                t = float(np.clip(np.dot([px - a[0], py - a[1]], ab) / max(1e-9, np.dot(ab, ab)), 0, 1))
                q = a + ab * t
                d = math.hypot(px - q[0], py - q[1])
                if d < best[0]:
                    c = self.chainage[j] + t * (self.chainage[j + 1] - self.chainage[j])
                    best = (d, float(c), cw)
        return round(best[1], 3), best[2], round(best[0], 1)

    # -- interchange helpers
    def exits_ahead(self, c: float, cw: str) -> List[float]:
        d = DIR[cw]
        return [k for k in self.ix_km if (k - c) * d >= -1e-9]


_corridor: Optional[Corridor] = None


def get_corridor() -> Corridor:
    global _corridor
    if _corridor is None:
        _corridor = Corridor()
    return _corridor


def locate(lat: float, lon: float) -> Tuple[float, str, float]:
    return get_corridor().locate(lat, lon)


# ---------------------------------------------------------------------------
# routing on the 1-D corridor
# ---------------------------------------------------------------------------
def _leg(kind: str, cw: str, a: float, b: float, speed: float, extra_min: float = 0.0, cw_to: Optional[str] = None) -> Dict[str, Any]:
    km = abs(b - a)
    return {"kind": kind, "cw": cw, "cw_to": cw_to or cw, "from_km": a, "to_km": b, "km": km,
            "minutes": km / speed * 60.0 + extra_min}


def route_legs(start: Tuple[float, str], target: Tuple[float, str], speed: float, ix: Optional[List[float]] = None) -> List[Dict[str, Any]]:
    """Cheapest legs from start to target on the directed carriageways (the wrong-carriageway detour lives here)."""
    ix = ix if ix is not None else get_corridor().ix_km
    (u, cu), (t, ct) = start, target
    du, dt = DIR[cu], DIR[ct]
    turn = config.INTERCHANGE_TURN_MIN
    best: Optional[Tuple[float, List[Dict[str, Any]]]] = None

    def consider(legs: List[Dict[str, Any]]) -> None:
        nonlocal best
        total = sum(l["minutes"] for l in legs)
        if best is None or total < best[0] - 1e-9:
            best = (total, legs)

    if cu == ct and (t - u) * du >= -1e-9:
        consider([_leg("drive", cu, u, t, speed)])
    elif cu != ct:
        for j in ix:
            if (j - u) * du >= -1e-9 and (t - j) * dt >= -1e-9:
                consider([_leg("drive", cu, u, j, speed), _leg("turn", cu, j, j, speed, turn, ct), _leg("drive", ct, j, t, speed)])
    else:  # same carriageway but the target is behind: out to one interchange, back on the other carriageway, turn again
        oc = OTHER[cu]
        for j1 in ix:
            if (j1 - u) * du < -1e-9:
                continue
            for j2 in ix:
                if (j2 - j1) * (-du) >= -1e-9 and (t - j2) * du >= -1e-9:
                    consider([_leg("drive", cu, u, j1, speed), _leg("turn", cu, j1, j1, speed, turn, oc),
                              _leg("drive", oc, j1, j2, speed), _leg("turn", oc, j2, j2, speed, turn, cu), _leg("drive", cu, j2, t, speed)])
    if best is None:  # cannot happen when both corridor ends are interchanges; keep the engine total
        d = abs(t - u) + 2 * max(ix) if ix else abs(t - u)
        return [_leg("drive", cu, u, t, speed, extra_min=(d - abs(t - u)) / speed * 60)]
    return best[1]


def legs_minutes(legs: List[Dict[str, Any]]) -> float:
    return sum(l["minutes"] for l in legs)


def unit_route_to_scene(unit: Any, chainage_km: float, carriageway: str, night: bool = False) -> List[Dict[str, Any]]:
    return route_legs(_unit_pos(unit), (chainage_km, carriageway), speed_kmh(_unit_type(unit), "expressway", night))


_UNIT_ETA_CACHE: Dict[Tuple, float] = {}


def unit_eta_to_scene(unit: Any, chainage_km: float, carriageway: str, night: bool = False) -> float:
    """Minutes for a unit to reach the scene, including the detour to an interchange if it is on the wrong carriageway."""
    pos, utype = _unit_pos(unit), _unit_type(unit)
    key = (utype, round(pos[0], 3), pos[1], round(chainage_km, 3), carriageway, night)
    hit = _UNIT_ETA_CACHE.get(key)
    if hit is None:  # pure function of its arguments, so memoising is safe (and keeps 500-crash simulations fast)
        hit = _UNIT_ETA_CACHE[key] = round(legs_minutes(unit_route_to_scene(unit, chainage_km, carriageway, night)), 3)
    return hit


def _access_km(hospital: Any, ix: dict) -> float:
    h = hospital if isinstance(hospital, dict) else hospital.model_dump()
    c = get_corridor()
    dx = (h["lon"] - ix["lon"]) * c.kx
    dy = (h["lat"] - ix["lat"]) * c.ky
    return math.hypot(dx, dy) / 1000.0 * config.ACCESS_DETOUR_FACTOR


@lru_cache(maxsize=4096)
def _hospital_exits(hid: str, lat: float, lon: float) -> Tuple[Tuple[float, float], ...]:
    """(exit chainage, access-road km) for every interchange, nearest-first."""
    c = get_corridor()
    h = {"lat": lat, "lon": lon}
    return tuple(sorted(((j["chainage_km"], _access_km(h, j)) for j in c.interchanges), key=lambda x: x[1]))


def hospital_route(chainage_km: float, carriageway: str, hospital: Any, night: bool = False,
                   vehicle: str = "ambulance") -> Tuple[float, List[Dict[str, Any]]]:
    """Best (minutes, legs) from the scene to the hospital: expressway to an exit, then an access-road leg."""
    h = hospital if isinstance(hospital, dict) else hospital.model_dump()
    sp = speed_kmh(vehicle, "expressway", night)
    sa = speed_kmh(vehicle, "access", night)
    best: Optional[Tuple[float, List[Dict[str, Any]]]] = None
    for ex_km, acc_km in _hospital_exits(h["hospital_id"], h["lat"], h["lon"])[:4]:  # the four nearest exits are plenty
        # leave the expressway at ex_km; either carriageway has an exit ramp there
        legs = route_legs((chainage_km, carriageway), (ex_km, carriageway), sp)
        legs2 = route_legs((chainage_km, carriageway), (ex_km, OTHER[carriageway]), sp)
        for cand in (legs, legs2):
            tail = {"kind": "access", "cw": cand[-1]["cw_to"], "cw_to": cand[-1]["cw_to"], "from_km": ex_km, "to_km": ex_km,
                    "km": acc_km, "minutes": acc_km / sa * 60.0, "hospital_id": h["hospital_id"]}
            full = cand + [tail]
            m = legs_minutes(full)
            if best is None or m < best[0]:
                best = (m, full)
    assert best is not None
    return best


_HOSP_ETA_CACHE: Dict[Tuple, float] = {}


def scene_to_hospital_eta(chainage_km: float, carriageway: str, hospital: Any, night: bool = False) -> float:
    """Minutes by ambulance from scene to hospital door: expressway to the best exit + access road at access speed."""
    hid = hospital["hospital_id"] if isinstance(hospital, dict) else hospital.hospital_id
    key = (round(chainage_km, 3), carriageway, hid, night)
    hit = _HOSP_ETA_CACHE.get(key)
    if hit is None:  # pure function of its arguments: memoised
        hit = _HOSP_ETA_CACHE[key] = round(hospital_route(chainage_km, carriageway, hospital, night)[0], 3)
    return hit


# ---------------------------------------------------------------------------
# movement along legs (used by the simulator)
# ---------------------------------------------------------------------------
def position_along(legs: List[Dict[str, Any]], elapsed_min: float) -> Tuple[float, str, bool]:
    """(chainage_km, carriageway, finished) after `elapsed_min` minutes on the legs (access legs hold at the exit)."""
    t = max(0.0, elapsed_min)
    for leg in legs:
        if t <= leg["minutes"] + 1e-9 or leg is legs[-1]:
            f = 1.0 if leg["minutes"] <= 0 else min(1.0, t / leg["minutes"])
            ch = leg["from_km"] + (leg["to_km"] - leg["from_km"]) * f
            cw = leg["cw"] if f < 1.0 or leg["kind"] != "turn" else leg["cw_to"]
            if leg is legs[-1] and t >= leg["minutes"] - 1e-9:
                return ch, leg["cw_to"], True
            return ch, cw, False
        t -= leg["minutes"]
    last = legs[-1]
    return last["to_km"], last["cw_to"], True
