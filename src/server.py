"""
Mumbai-Pune Expressway crash-response command layer: web server.

    python -m src.server          # http://localhost:8501

FastAPI app that owns one simulation session (Session + lock pattern kept from LogiFlow Sentinel, our own earlier
project) and serves the static front end in ``web/``. Every input the simulator generates is labelled SIMULATED INPUT.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import config, corridor, geocode as geo
from .agent import BACKENDS, ReportParser, default_backend
from .engine import rules as R
from .engine.hospital import capability_known
from .models import Event, Location
from .rag import KnowledgeBase
from .simulator import CrashSimulator, load_scenarios

WEB = Path(__file__).resolve().parent.parent / "web"
COVERAGE_FILE = config.RESULTS / "coverage_segments.json"

app = FastAPI(title="Expressway crash-response command layer")
_lock = threading.Lock()


@app.middleware("http")
async def _revalidate_static(request, call_next):
    """Static files (HTML/JS/CSS) must be revalidated, so a browser never shows a stale UI after an update."""
    response = await call_next(request)
    if not request.url.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-cache"
    return response


class Session:
    def __init__(self, kb: KnowledgeBase) -> None:
        self.kb = kb
        d = default_backend()
        self.parser_backend = d if d in BACKENDS else "rules"
        self.reset()

    def reset(self) -> None:
        # the E3 switch is process-wide; without this a click on "drafted" outlived every Reset until a restart
        config.E3_MODE = config.E3_MODE_DEFAULT
        self.sim = CrashSimulator()


R.preload()  # load every decision table once at start-up and reuse it
session = Session(KnowledgeBase())


# ---------------------------------------------------------------------------
# snapshot
# ---------------------------------------------------------------------------
def _corridor_view() -> Dict[str, Any]:
    c = corridor.get_corridor()
    step = max(1, int(0.5 / c.step_km))  # a point every 500 m is plenty for drawing
    lines = {cw: [[round(p[0], 5), round(p[1], 5)] for p in c.pts[cw][::step]] for cw in corridor.DIR}
    return {"name": c.raw["name"], "length_km": c.length_km, "source": c.source, "interchange_source": c.raw.get("interchange_source"),
            "lines": lines, "interchanges": [{"name": j["name"], "chainage_km": j["chainage_km"], "lat": j["lat"], "lon": j["lon"], "assumed": j.get("assumed", False)}
                                              for j in c.interchanges]}


_CORRIDOR_VIEW = None


def _route_points(u) -> List[List[float]]:
    """Remaining route polyline of a moving unit (for the map)."""
    c = corridor.get_corridor()
    sim = session.sim
    pts: List[List[float]] = []
    elapsed = sim.now - u.leg_started_min
    t = 0.0
    for leg in u.legs:
        t_end = t + leg["minutes"]
        if t_end <= elapsed:
            t = t_end
            continue
        if leg["kind"] == "drive":
            f = 0.0 if leg["minutes"] <= 0 else max(0.0, (elapsed - t) / leg["minutes"])
            a = leg["from_km"] + (leg["to_km"] - leg["from_km"]) * f
            pts += c.polyline(leg["cw"], a, leg["to_km"])
        elif leg["kind"] == "access" and leg.get("hospital_id"):
            h = sim.hospital(leg["hospital_id"])
            if h:
                pts.append([h.lat, h.lon])
        t = t_end
    return pts[::2] if len(pts) > 60 else pts


def _case_view(c) -> Dict[str, Any]:
    sim = session.sim
    d = c.model_dump()
    counts: Dict[str, int] = {}
    for s in c.sources:
        counts[s] = counts.get(s, 0) + 1
    label = {"call_ticket": "call", "app_sos": "SOS app", "ais140_panic": "AIS-140", "phone_crash": "phone alert", "crew_update": "crew update"}
    d["sources_label"] = " + ".join(f"{n} {label[s]}{'s' if n > 1 and s in ('call_ticket',) else ''}" for s, n in counts.items())
    end = c.care_min if c.care_min is not None else (c.closed_min if c.closed_min is not None else sim.now)
    d["golden_clock_min"] = round(end - c.first_alarm_min, 1)
    d["golden_clock_running"] = c.care_min is None and c.closed_min is None
    hospital = sim.hospital(c.target_hospital) if c.target_hospital else None
    d["target_hospital_name"] = hospital.name if hospital else None
    d["provisional"] = c.status == "provisional"
    d["live_minutes"] = round(sim.now - c.first_alarm_min, 1)
    d["event_count"] = len(c.events)
    for k in ("facts_by_event",):
        d.pop(k, None)
    return d


def snapshot() -> Dict[str, Any]:
    global _CORRIDOR_VIEW
    if _CORRIDOR_VIEW is None:
        _CORRIDOR_VIEW = _corridor_view()
    s, sim = session, session.sim
    c = corridor.get_corridor()
    units = []
    for u in sim.units:
        lat, lon = c.latlon_at(u.chainage_km, u.carriageway)
        d = u.model_dump(exclude={"legs"})
        d.update(lat=lat, lon=lon, route=_route_points(u) if u.status in ("dispatched", "transporting", "returning") else [],
                 eta_remaining_min=round(max(0.0, (u.phase_done_min or sim.now) - sim.now), 1) if u.status in ("dispatched", "transporting", "returning", "on_scene") else None)
        units.append(d)
    incoming = {hid: sum(1 for e in es if e["status"] in ("pending", "acked")) for hid, es in sim.board.items()}
    hospitals = []
    for h in sim.hospitals:
        d = h.model_dump()
        d.update(capability_stale=not capability_known(h, sim.now), incoming=incoming.get(h.hospital_id, 0))
        hospitals.append(d)
    cases = [_case_view(x) for x in sim.cases]
    open_cases = [x for x in sim.cases if x.status in ("provisional", "confirmed")]
    done = {sc for sc in sim.injected}
    return {
        "tick": sim.tick_no,
        "minute": sim.now,
        "clock": config.sim_time(sim.now).isoformat(),
        "clock_hm": config.sim_time(sim.now).strftime("%H:%M"),
        "night": sim.night,
        "label": "SIMULATED INPUT: every alarm, unit position and hospital capability here is generated or assumed by the simulator",
        "engine": s.parser_backend, "engines": BACKENDS,
        "rules_engine": R.active_engine(),
        "retrieval": s.kb.backend,
        "corridor": _CORRIDOR_VIEW,
        "units": units,
        "hospitals": hospitals,
        "cases": cases,
        "events": [{"case_id": x.case_id, "lat": x.lat, "lng": x.lon, "severity": x.severity.upper(), "status": x.status} for x in open_cases],
        "scenarios": [{"event_id": sc["id"], "id": sc["id"], "type": sc["title"], "severity": "CRITICAL", "region": sc["stretch"],
                       "location": f"km {sc['at']['chainage_km']:g} {sc['at']['carriageway'].replace('_', ' ')}", "summary": sc["summary"]}
                      for sc in load_scenarios() if sc["id"] not in done],
        "investigations": sim.investigations[:40],
        "audit": sim.toolbox.audit_log[:40],
        "kpis": sim.kpis(),
        "notifications": sim.notifications[-10:],
        "operator_queue": sim.operator_queue[-10:],
        "volunteer_alerts": sim.volunteer_alerts[-10:],
        "settings": {"tau_min": sim.tau_min, "air_available": sim.air, "extra_108": sim.unit("AMB-108") is not None,
                     "e3_mode": config.E3_MODE, "e3_mode_default": config.E3_MODE_DEFAULT, "e3_modes": list(config.E3_MODES), "e3_mode_labels": config.E3_MODE_LABELS},
    }


# ---------------------------------------------------------------------------
# request models
# ---------------------------------------------------------------------------
class Inject(BaseModel):
    event_id: Optional[str] = None
    scenario_id: Optional[str] = None


class Engine(BaseModel):
    engine: str


class Query(BaseModel):
    query: str


class Parse(BaseModel):
    free_text: str


class Contact(BaseModel):
    answered: bool


class Ack(BaseModel):
    case_id: str


class Settings(BaseModel):
    tau_min: Optional[float] = None
    air_available: Optional[bool] = None
    extra_108: Optional[bool] = None
    e3_mode: Optional[str] = None


# ---------------------------------------------------------------------------
# routes
# ---------------------------------------------------------------------------
@app.get("/api/state")
def state():
    with _lock:
        return snapshot()


@app.post("/api/tick")
def tick():
    with _lock:
        session.sim.tick()
        return snapshot()


@app.post("/api/inject")
def inject(body: Inject):
    with _lock:
        session.sim.inject(body.scenario_id or body.event_id or "")
        return snapshot()


@app.post("/api/reset")
def reset():
    with _lock:
        session.reset()
        return snapshot()


@app.post("/api/settings")
def settings(body: Settings):
    with _lock:
        sim = session.sim
        if body.tau_min is not None:
            sim.tau_min = max(0.0, min(30.0, body.tau_min))
        if body.air_available is not None:
            sim.air = body.air_available
        if body.extra_108:
            sim.enable_extra_108()
        if body.e3_mode is not None:
            if body.e3_mode not in config.E3_MODES:
                raise HTTPException(status_code=422, detail=f"e3_mode must be one of {list(config.E3_MODES)}")
            config.E3_MODE = body.e3_mode  # live: the next decision uses it; every trace records the mode it ran under
        return snapshot()


@app.post("/api/engine")
def engine(body: Engine):
    """The 'Report parser' switch: Offline / Claude / Ollama. It only affects free-text parsing."""
    with _lock:
        if body.engine in BACKENDS:
            session.parser_backend = body.engine
        return snapshot()


@app.post("/api/parse")
def parse(body: Parse):
    """Free text -> proposed call_ticket fields, SHOWN to the operator. Nothing is dispatched by this call."""
    return ReportParser(session.parser_backend).parse(body.free_text)


@app.post("/api/events")
def post_event(raw: Dict[str, Any]):
    """The one door every alarm source uses (call ticket, SOS app, AIS-140, phone crash alert, crew update)."""
    with _lock:
        sim = session.sim
        raw = dict(raw)
        loc = dict(raw.get("location") or {})
        if loc.get("method") == "operator_chainage" and loc.get("chainage_km") is not None and "lat" not in loc:
            # a missing carriageway is allowed: the engine then plans on the worse side and flags carriageway_unconfirmed
            loc["lat"], loc["lon"] = corridor.get_corridor().latlon_at(float(loc["chainage_km"]), loc.get("carriageway") or "pune_bound")
            if not loc.get("carriageway"):
                loc.pop("carriageway", None)
        raw["location"] = loc
        raw.setdefault("event_id", f"evt-{sim._evt_no + 1:04d}")
        raw.setdefault("received_at", config.sim_time(sim.now).isoformat())
        try:
            ev = Event(**raw)
        except Exception as exc:  # noqa: BLE001
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        d = sim.post_event(ev)
        return {"case_id": d.case.case_id, "new_case": d.new_case, "merged": d.merged, "status": d.case.status, "severity": d.case.severity,
                "rules_fired": d.rules_fired, "state": snapshot()}


@app.get("/api/cases")
def cases():
    with _lock:
        return [_case_view(c) for c in session.sim.cases]


@app.get("/api/cases/{case_id}")
def case_detail(case_id: str):
    with _lock:
        c = session.sim.case(case_id)
        if c is None:
            raise HTTPException(status_code=404, detail="case not found")
        d = _case_view(c)
        d["trace"] = [i for i in session.sim.investigations if i["event"].get("case_id") == case_id]
        d["events_detail"] = [e.model_dump() for e in session.sim.events if e.event_id in c.events]
        return d


@app.post("/api/cases/{case_id}/contact")
def contact(case_id: str, body: Contact):
    """Operator reports the result of calling the registered contact (P2/P3)."""
    with _lock:
        if session.sim.case(case_id) is None:
            raise HTTPException(status_code=404, detail="case not found")
        session.sim.set_contact_result(case_id, body.answered)
        return snapshot()


@app.get("/api/hospital/{hospital_id}")
def hospital_board(hospital_id: str):
    with _lock:
        sim = session.sim
        h = sim.hospital(hospital_id)
        if h is None:
            raise HTTPException(status_code=404, detail="hospital not found")
        rows = []
        for e in sim.board.get(hospital_id, []):
            c = sim.case(e["case_id"])
            if c is None:
                continue
            if e["arrived_min"] is not None:
                eta = 0.0
            else:
                moving = [u for u in sim.units if u.case_id == c.case_id and u.status == "transporting" and c.hospital_assignments.get(u.unit_id) == hospital_id]
                if moving:
                    eta = max(0.0, (moving[0].phase_done_min or sim.now) - sim.now)
                else:
                    amb = [u for u in sim.units if u.case_id == c.case_id and u.type == "ambulance" and u.status in ("dispatched", "on_scene")]
                    to_scene = 0.0 if c.scene_arrival_min is not None else min([corridor.unit_eta_to_scene(u, c.chainage_km, c.carriageway, sim.night) for u in amb] or [0.0])
                    eta = to_scene + config.LOAD_MIN + corridor.scene_to_hospital_eta(c.chainage_km, c.carriageway, h, sim.night)
            rows.append({"case_id": c.case_id, "status": e["status"], "profile": e["profile"], "eta_min": round(eta, 1), "severity": c.severity,
                         "crash_type": c.crash_type, "needs": c.needs, "rules_fired": c.rules_fired, "casualties": c.casualties_reported,
                         "prealert_clock": config.sim_time(e["prealert_min"]).strftime("%H:%M"), "acked": e["acked_min"] is not None,
                         "case_status": c.status, "simulated": True})
        d = h.model_dump()
        d["capability_stale"] = not capability_known(h, sim.now)
        return {"hospital": d, "incoming": rows, "clock_hm": config.sim_time(sim.now).strftime("%H:%M"),
                "label": "SIMULATED INPUT: pre-alerts come from the simulator; capability values are ASSUMED"}


@app.post("/api/hospital/{hospital_id}/ack")
def hospital_ack(hospital_id: str, body: Ack):
    with _lock:
        sim = session.sim
        if sim.hospital(hospital_id) is None:
            raise HTTPException(status_code=404, detail="hospital not found")
        ok = sim.ack_hospital(hospital_id, body.case_id, by="hospital desk (button)")
        return {"acknowledged": ok}


@app.get("/api/coverage")
def coverage():
    """Per-100 m-segment coverage computed offline by scripts/coverage.py (green/amber/red on the map)."""
    if not COVERAGE_FILE.exists():
        return {"available": False, "note": "run `python -m scripts.coverage` to generate results/coverage_segments.json"}
    return {"available": True, **json.loads(COVERAGE_FILE.read_text(encoding="utf-8"))}


def _read_csv(name: str) -> List[Dict[str, Any]]:
    import csv
    f = config.RESULTS / name
    if not f.exists():
        return []
    def conv(v: str) -> Any:
        if v in ("True", "False"):
            return v == "True"
        try:
            return float(v) if any(ch in v for ch in ".e") else int(v)
        except ValueError:
            return v if v != "" else None
    with open(f, newline="", encoding="utf-8") as fh:
        return [{k: conv(v) for k, v in row.items()} for row in csv.DictReader(fh)]


@app.get("/api/results")
def results():
    """Every number on the Results page, read from files the result scripts wrote (results/*.csv, coverage_segments.json),
    with the assumptions behind them. Nothing here is computed on request; re-run the scripts to refresh."""
    cov = json.loads(COVERAGE_FILE.read_text(encoding="utf-8")) if COVERAGE_FILE.exists() else None
    if cov:
        cov.pop("segments", None)
    return {
        "label": "SIMULATED: every number below comes from simulation with ASSUMED speeds, unit sites and hospital capabilities",
        "compare": _read_csv("compare_policies.csv"),
        "mci": _read_csv("mci.csv"),
        "coverage": cov,
        "assumptions": {
            "n_crashes": 500, "days": 60, "ambulances": 2, "placement": "uniform along the corridor (no crash-zone data yet)",
            "accept_delay_min": config.UNIT_ACCEPT_DELAY_MIN, "load_min": config.LOAD_MIN, "handover_min": config.HANDOVER_MIN,
            "tau_min": config.TAU_MIN, "e3_limit_min": config.E3_HOSPITAL_ETA_MIN, "air_ambulance": config.AIR_AMBULANCE_AVAILABLE,
            "speeds": "ambulance 80/70 km/h day/night on the expressway, 35/30 km/h on access roads (ASSUMED)",
            "unstable_share": "head 0.45, trauma 0.40, burns 0.25, ortho 0.05, minor 0 (ASSUMED; only for E3 unstable_only in the comparison)",
            "hospital_capabilities": "ASSUMED (names and locations are real OSM data)",
            "nearest_lacks": "share of crashes whose nearest hospital cannot treat: 0.3 / 0.5 / 0.7 sensitivity, 0.677 reference (JEHP 2021, Puducherry referral share)",
            "mci": f"state 108 back-up: 4 ambulances at Panvel, Khopoli, Lonavala, Talegaon, +10 min activation (ASSUMED); walking wounded share up to {config.WALKING_WOUNDED_PER_TRIP} per trip (ASSUMED)",
            "coverage": "2 ambulances at ASSUMED toll-plaza sites, night speeds, 100 m segments; capable = trauma bay + blood bank + general surgery",
        },
        "e3_mode_labels": config.E3_MODE_LABELS,
        "charts": ["results/compare_policies.png", "results/coverage.png"],
    }


@app.post("/api/search")
def search(body: Query):
    hits = session.kb.retrieve(body.query, top_k=6) if body.query.strip() else []
    return {"backend": session.kb.backend, "results": [h.to_dict() for h in hits]}


PLACES_FILE = config.DATA / "places.json"


@app.get("/api/places")
def places():
    """The offline place index built by scripts/build_places.py (Natural Earth, OSM around the corridor, corridor landmarks)."""
    if not PLACES_FILE.exists():
        raise HTTPException(404, "data/places.json not found: run python -m scripts.build_places")
    return FileResponse(PLACES_FILE, media_type="application/json")


@app.get("/api/geocode")
def geocode(q: str = ""):
    """Optional online fallback for the search box: cached, rate-limited Nominatim proxy (see src/geocode.py)."""
    return geo.geocode(q)


@app.get("/api/policies")
def policies():
    return {"backend": session.kb.backend, "rules": session.kb.rules}


@app.get("/")
def index():
    return FileResponse(WEB / "index.html")


app.mount("/results", StaticFiles(directory=config.RESULTS, check_dir=False), name="results")
app.mount("/", StaticFiles(directory=WEB), name="web")


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8501, log_level="warning")
