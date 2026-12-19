"""
Crash-response simulator. One simulation clock in minutes (default start 19:30 IST so night is the default
case); one ``tick()`` = one simulated minute. Everything the simulator generates is labelled SIMULATED INPUT.

The engine (``src/engine``) decides; this module moves units along the corridor at their assumed speeds,
makes hospitals acknowledge pre-alerts after an assumed delay, plays the four scenario scripts, and applies
the engine's actions through the guardrailed Toolbox. No randomness anywhere: the same inputs give the same run.
"""

from __future__ import annotations

import json
import statistics
from typing import Any, Dict, List, Optional

from . import config, corridor
from .engine import rules as R
from .engine.hospital import meets, transfer_eta
from .engine.runner import decide
from .engine.state import EngineState, parse_minute
from .models import Case, Decision, Event, Hospital, Location, Unit
from .tools import Toolbox

SCENARIOS_FILE = config.DATA / "scenarios.json"
UNITS_FILE = config.DATA / "units.json"
HOSPITALS_FILE = config.DATA / "hospitals.json"


def load_scenarios() -> List[Dict[str, Any]]:
    return json.loads(SCENARIOS_FILE.read_text(encoding="utf-8"))["scenarios"]


class CrashSimulator:
    def __init__(self, start_min: float = config.SIM_START_MIN, extra_108: bool = False, air: bool = config.AIR_AMBULANCE_AVAILABLE,
                 tau_min: float = config.TAU_MIN) -> None:
        raw = json.loads(UNITS_FILE.read_text(encoding="utf-8"))
        self._extra_template = raw.get("extra_108_ambulance_template")
        self.units: List[Unit] = [Unit(**u) for u in raw["units"]]
        if config.STATE_108_BACKUP:
            self.units += [Unit(**u) for u in raw.get("state_108_backup", [])]  # ASSUMED back-up, callable by T3 only
        self.hospitals: List[Hospital] = [Hospital(**h) for h in json.loads(HOSPITALS_FILE.read_text(encoding="utf-8"))]
        self.start_min = start_min
        self.now: float = start_min
        self.tick_no = 0
        self.air = air
        self.tau_min = tau_min
        self.cases: List[Case] = []
        self.events: List[Event] = []
        self.board: Dict[str, List[Dict[str, Any]]] = {}
        self.volunteer_alerts: List[Dict[str, Any]] = []
        self.corridor_requests: List[Dict[str, Any]] = []
        self.notifications: List[Dict[str, Any]] = []
        self.operator_queue: List[Dict[str, Any]] = []
        self.investigations: List[Dict[str, Any]] = []
        self.declining: set = set()
        self.no_ack: set = set()
        self.queue: List[Dict[str, Any]] = []  # scheduled scenario items
        self.triggers: List[Dict[str, Any]] = []
        self.injected: List[str] = []
        self._evt_no = 0
        self._seq = 0
        self.toolbox = Toolbox(self)
        if extra_108:
            self.enable_extra_108()

    # ------------------------------------------------------------------ lookups
    @property
    def night(self) -> bool:
        return config.is_night(self.now % 1440)

    def unit(self, uid: str) -> Optional[Unit]:
        return next((u for u in self.units if u.unit_id == uid), None)

    def hospital(self, hid: str) -> Optional[Hospital]:
        return next((h for h in self.hospitals if h.hospital_id == hid), None)

    def case(self, cid: str) -> Optional[Case]:
        return next((c for c in self.cases if c.case_id == cid), None)

    def state(self) -> EngineState:
        return EngineState(now_min=self.now, units=self.units, hospitals=self.hospitals, cases=self.cases,
                           tau_min=self.tau_min, air_available=self.air)

    def enable_extra_108(self) -> None:
        if self._extra_template and not self.unit(self._extra_template["unit_id"]):
            self.units.append(Unit(**self._extra_template))

    # ------------------------------------------------------------------ events in
    def make_event(self, source: str, at: Dict[str, Any], method: str = "device_gnss", accuracy_m: float = 10.0, payload: Optional[dict] = None,
                   offset_km: float = 0.0, simulated: bool = True) -> Event:
        c = corridor.get_corridor()
        ch = at["chainage_km"] + offset_km
        cw = at.get("carriageway")  # None = carriageway not stated (operator_chainage only)
        lat, lon = c.latlon_at(ch, cw or "pune_bound")
        self._evt_no += 1
        loc = Location(lat=lat, lon=lon, method=method, accuracy_m=accuracy_m,
                       chainage_km=ch if method == "operator_chainage" else None, carriageway=cw if method == "operator_chainage" else None)
        return Event(event_id=f"evt-{self._evt_no:04d}", source=source, received_at=config.sim_time(self.now).isoformat(),
                     location=loc, payload=payload or {}, simulated=simulated)

    def post_event(self, ev: Event) -> Decision:
        if not ev.received_at:
            ev.received_at = config.sim_time(self.now).isoformat()
        if not any(e.event_id == ev.event_id for e in self.events):
            self._evt_no = max(self._evt_no, int(ev.event_id.split("-")[-1]) if ev.event_id.split("-")[-1].isdigit() else self._evt_no)
        self.events.append(ev)
        d = decide(None, self.state(), ev)
        return self._apply(d, f"{ev.source} {ev.event_id}", ev)

    def set_contact_result(self, case_id: str, answered: bool) -> Optional[Decision]:
        c = self.case(case_id)
        if c is None or c.status in ("closed", "false_alarm"):
            return None
        c.contact_answered = "yes" if answered else "no"
        c.add_timeline(self.now, "note", f"operator called the registered contact: {'answered' if answered else 'no answer'}")
        return self._reevaluate(c, "contact call result")

    # ------------------------------------------------------------------ apply decisions
    def _apply(self, d: Decision, trigger: str, event: Optional[Event] = None) -> Decision:
        case = d.case
        idx = next((i for i, c in enumerate(self.cases) if c.case_id == case.case_id), None)
        if idx is None:
            self.cases.append(case)
        else:
            self.cases[idx] = case  # the decision's case is a deep copy of the live one plus the engine's changes
        steps = [t.as_dict() for t in d.trace]
        before = len(self.toolbox.audit_log)
        for a in d.actions:
            res = self.toolbox.call(a.tool, a.args)
            thought = {
                "dispatch_unit": lambda: f"{a.rule + ' -> ' if a.rule else ''}dispatch {a.args.get('unit_id')} to {a.args.get('case_id')}",
                "select_hospital": lambda: f"{a.rule + ' -> ' if a.rule else ''}send the patient to {a.args.get('hospital_id')}",
                "prealert_hospital": lambda: f"pre-alert {a.args.get('hospital_id')} so the trauma team is ready",
                "alert_volunteers": lambda: "E2 -> alert volunteers ahead of the scene",
                "request_corridor": lambda: "ask traffic control to keep the lane clear (logged only)",
                "notify_caller": lambda: "tell the caller help is coming (logged only, no SMS sent)",
                "escalate_to_operator": lambda: f"{a.rule + ' -> ' if a.rule else ''}hand to the human operator",
                "release_unit": lambda: f"{a.rule + ' -> ' if a.rule else ''}release {a.args.get('unit_id')} from {a.args.get('case_id')}",
            }.get(a.tool, lambda: a.tool)()
            steps.append({"thought": thought, "tool": a.tool, "args": a.args, "observation": res})
            if res.get("status") == "error":
                if a.tool == "dispatch_unit":
                    uid = a.args["unit_id"]
                    if uid in case.assigned_units:
                        case.assigned_units.remove(uid)
                    case.dispatch_offered.pop(uid, None)
                elif a.tool == "select_hospital" and case.target_hospital == a.args.get("hospital_id"):
                    case.target_hospital = None
            if a.tool == "escalate_to_operator" and case.status == "false_alarm":
                for uid in list(case.assigned_units):
                    u = self.unit(uid)
                    if u and u.case_id == case.case_id:
                        self.toolbox.call("release_unit", {"unit_id": uid, "case_id": case.case_id})
        if steps:
            self._record_investigation(case, trigger, steps, len(self.toolbox.audit_log) - before)
        return d

    def _record_investigation(self, case: Case, trigger: str, steps: List[Dict[str, Any]], n_audit: int) -> None:
        engine = R.active_engine()
        self.investigations.insert(0, {
            "event": {"event_id": f"{case.case_id}@{int(self.now)}", "type": f"{case.case_id} · {trigger}", "severity": case.severity.upper(),
                      "case_id": case.case_id},
            "brain": f"decision tables ({engine})", "retrieval_backend": engine, "minute": self.now, "tick": self.tick_no,
            "clock": config.sim_time(self.now).strftime("%H:%M"),
            "steps": steps, "summary": f"{case.case_id}: {case.status}, {case.severity}; rules {', '.join(case.rules_fired) or 'none'}",
            "risk_level": case.severity, "policies": list(case.rules_fired), "actions": self.toolbox.audit_log[:n_audit],
            "simulated": case.simulated,
            "e3_mode": config.E3_MODE,
            "e3_mode_label": config.E3_MODE_LABELS[config.E3_MODE],
        })

    def _reevaluate(self, case: Case, trigger: str) -> Decision:
        d = decide(case, self.state(), None)
        return self._apply(d, trigger)

    # ------------------------------------------------------------------ unit movement
    def send_home(self, u: Unit) -> None:
        sp = corridor.speed_kmh(u.type, "expressway", self.night)
        legs = corridor.route_legs((u.chainage_km, u.carriageway), (u.base_chainage_km, u.base_carriageway), sp)
        u.status, u.case_id, u.legs, u.leg_started_min = "returning", None, legs, self.now
        u.phase_done_min = self.now + corridor.legs_minutes(legs)

    def _arrive_scene(self, u: Unit, case: Case) -> None:
        u.chainage_km, u.carriageway, u.legs = case.chainage_km, case.carriageway, []
        u.status = "on_scene"
        u.phase_done_min = self.now + (config.LOAD_MIN if u.type == "ambulance" else config.SCENE_CLEAR_MIN)
        first = case.scene_arrival_min is None
        if first:
            case.scene_arrival_min = self.now
            case.golden_hour.crash_to_scene = round(self.now - case.first_alarm_min, 1)
        case.add_timeline(self.now, "arrival", f"{u.name} on scene ({self.now - case.first_alarm_min:.0f} min after the first alarm)")
        for t in self.triggers:
            if not t["fired"] and t["case_id"] == case.case_id and t["unit_type"] == u.type:
                t["fired"] = True
                self._schedule(self.now + t["delay"], {"kind": "crew", "case_id": case.case_id, "unit_id": u.unit_id, "payload": t["payload"]})

    def _depart_with_patient(self, u: Unit, case: Case) -> bool:
        order = [case.target_hospital] if case.target_hospital else []
        if case.severity == "Mass casualty" and order:  # T3: spread patients over the 2 pre-alerted hospitals, if the 2nd is not too far
            first = self.hospital(order[0])
            base = corridor.scene_to_hospital_eta(case.chainage_km, case.carriageway, first, self.night)
            for hid in case.prealerted_hospitals:
                h2 = self.hospital(hid)
                if hid != order[0] and h2 and corridor.scene_to_hospital_eta(case.chainage_km, case.carriageway, h2, self.night) <= base + config.MCI_SPLIT_MAX_EXTRA_MIN:
                    order.append(hid)
        if not order:
            return False
        if case.stretcher_left() > 0:  # stretcher patients first, one per trip
            k = case.patients_transported - case.walking_transported
            hosp = self.hospital(order[k % len(order)])
            n, label = 1, "1 patient"
        elif case.walking_left() > 0:  # walking wounded (T6-minor): nearest casualty department, sharing a trip (ASSUMED capacity)
            cands = [h for h in self.hospitals if h.online and h.casualty]
            if not cands:
                return False
            hosp = min(cands, key=lambda h: (corridor.scene_to_hospital_eta(case.chainage_km, case.carriageway, h, self.night), h.hospital_id))
            cap = config.WALKING_WOUNDED_PER_TRIP if config.SHARE_WALKING_TRANSPORT else 1
            n = min(cap, case.walking_left())
            case.walking_transported += n
            label = f"{n} walking wounded (shared transport, ASSUMED)" if n > 1 else "1 walking wounded"
        else:
            return False  # every reported patient already has a ride
        minutes, legs = corridor.hospital_route(case.chainage_km, case.carriageway, hosp, self.night)
        case.hospital_assignments[u.unit_id] = hosp.hospital_id
        case.patients_transported += n
        u.legs, u.leg_started_min, u.status = legs, self.now, "transporting"
        u.phase_done_min = self.now + minutes
        if case.transport_start_min is None:
            case.transport_start_min = self.now
        case.add_timeline(self.now, "hospital", f"{u.name} leaves the scene with {label} for {hosp.name} (ETA {minutes:.0f} min); {max(1, case.casualties_reported) - case.patients_transported} still on scene")
        return True

    def _arrive_hospital(self, u: Unit, case: Case) -> None:
        hid = case.hospital_assignments.get(u.unit_id)
        case.care_arrivals.append(self.now)
        hosp = self.hospital(hid) if hid else None
        if case.first_hospital_min is None:
            case.first_hospital_min = self.now
            case.golden_hour.crash_to_first_hospital = round(self.now - case.first_alarm_min, 1)
            if hosp is not None and meets(hosp, case.needs):
                case.care_min = self.now
                case.golden_hour.crash_to_care = round(self.now - case.first_alarm_min, 1)
            else:  # stabilise-and-transfer: the clock keeps running until the hospital that CAN treat is reached
                tt, tgt = transfer_eta(hosp, case.needs, self.hospitals, self.night, self.now) if hosp else (None, None)
                if tt is not None:
                    case.definitive_due_min = self.now + config.HOSPITAL_HANDLING_DELAY_MIN + tt
                    case.transfer_to = tgt.hospital_id
                    case.add_timeline(self.now, "hospital", f"{hosp.name} cannot meet the need ({', '.join(case.needs)}): stabilise, then transfer to {tgt.name} "
                                      f"(handling delay {config.HOSPITAL_HANDLING_DELAY_MIN:.0f} min + {tt:.0f} min road); definitive care projected at +{case.definitive_due_min - case.first_alarm_min:.0f} min", "E3")
                else:
                    case.add_timeline(self.now, "note", f"{hosp.name if hosp else hid} cannot meet the need and no other hospital in the data can: definitive care NOT reached", "E3")
        hosp = self.hospital(hid) if hid else None
        case.add_timeline(self.now, "hospital", f"{u.name} arrives at {hosp.name if hosp else hid}: crash to this hospital {self.now - case.first_alarm_min:.0f} min")
        for entry in self.board.get(hid or "", []):
            if entry["case_id"] == case.case_id and entry["arrived_min"] is None:
                entry["arrived_min"], entry["status"] = self.now, "arrived"
                break
        self.send_home(u)

    def _advance_units(self) -> None:
        for u in self.units:
            case = self.case(u.case_id) if u.case_id else None
            if u.status == "dispatched" and case is not None:
                if u.unit_id in self.declining and u.unit_id not in case.unit_accepted:
                    continue  # the crew has not accepted: it does not roll (E1 will offer the next unit)
                ch, cw, done = corridor.position_along(u.legs, self.now - u.leg_started_min)
                u.chainage_km, u.carriageway = ch, cw
                if done:
                    self._arrive_scene(u, case)
            elif u.status == "on_scene" and case is not None:
                if u.type == "ambulance":
                    if self.now >= (u.phase_done_min or 0) and case.status in ("provisional", "confirmed"):
                        if not self._depart_with_patient(u, case) and case.patients_transported >= max(1, case.casualties_reported):
                            self.send_home(u)  # nobody left to carry
                elif self.now >= (u.phase_done_min or 0):
                    self.send_home(u)
            elif u.status == "transporting" and case is not None:
                ch, cw, done = corridor.position_along(u.legs, self.now - u.leg_started_min)
                u.chainage_km, u.carriageway = ch, cw
                if done:
                    self._arrive_hospital(u, case)
            elif u.status == "returning":
                ch, cw, done = corridor.position_along(u.legs, self.now - u.leg_started_min)
                u.chainage_km, u.carriageway = ch, cw
                if done:
                    u.status, u.legs = "available", []
                    u.chainage_km, u.carriageway = u.base_chainage_km, u.base_carriageway

    def _accept_and_ack(self) -> None:
        for case in self.cases:
            if case.status not in ("provisional", "confirmed"):
                continue
            for uid in case.assigned_units:
                u = self.unit(uid)
                if (u and u.status in ("dispatched", "on_scene") and u.case_id == case.case_id and uid not in case.unit_accepted
                        and uid not in self.declining and self.now - case.dispatch_offered.get(uid, self.now) >= config.UNIT_ACCEPT_DELAY_MIN):
                    case.unit_accepted[uid] = self.now
                    case.add_timeline(self.now, "dispatch", f"{u.name} accepted")
        for hid, entries in self.board.items():
            for e in entries:
                if e["status"] == "pending" and hid not in self.no_ack and self.now - e["prealert_min"] >= config.HOSPITAL_ACK_DELAY_MIN:
                    self.ack_hospital(hid, e["case_id"], by="simulator (assumed ack delay)")

    def ack_hospital(self, hid: str, case_id: str, by: str = "hospital desk") -> bool:
        for e in self.board.get(hid, []):
            if e["case_id"] == case_id and e["status"] == "pending":
                e["status"], e["acked_min"] = "acked", self.now
                c = self.case(case_id)
                if c is not None:
                    c.hospital_acked[hid] = self.now
                    h = self.hospital(hid)
                    c.add_timeline(self.now, "hospital", f"{h.name if h else hid} acknowledged the pre-alert ({by})")
                return True
        return False

    def _close_finished(self) -> None:
        for c in self.cases:
            if c.status not in ("provisional", "confirmed") or c.scene_arrival_min is None:
                continue
            active = [u for u in self.units if u.case_id == c.case_id and u.status in ("dispatched", "on_scene", "transporting")]
            needs_amb = c.assets_required.get("ambulance", 0) > 0
            waiting = needs_amb and c.patients_transported < max(1, c.casualties_reported)
            if not active and not waiting and (c.care_arrivals or not needs_amb) and c.status == "confirmed":
                c.status, c.closed_min = "closed", self.now
                c.add_timeline(self.now, "status", "case closed: units cleared and patient(s) delivered")

    # ------------------------------------------------------------------ scenario scripts
    def _schedule(self, minute: float, item: Dict[str, Any]) -> None:
        self._seq += 1
        item = {**item, "minute": minute, "seq": self._seq}
        self.queue.append(item)

    def _deliver_due(self) -> None:
        due = sorted([q for q in self.queue if q["minute"] <= self.now + 1e-9], key=lambda q: (q["minute"], q["seq"]))
        self.queue = [q for q in self.queue if q not in due]
        for q in due:
            k = q["kind"]
            if k == "event":
                self.post_event(self.make_event(q["source"], q["at"], q["method"], q["accuracy_m"], dict(q["payload"]), q.get("offset_km", 0.0)))
            elif k == "crew":
                c = self.case(q["case_id"])
                if c is None or c.status in ("closed", "false_alarm"):
                    continue
                payload = {"unit_id": q["unit_id"], **q["payload"]}
                self.post_event(self.make_event("crew_update", {"chainage_km": c.chainage_km, "carriageway": c.carriageway}, "device_gnss", 5, payload))
            elif k == "op":
                if q["type"] == "decline_unit":
                    self.declining.add(q["unit_id"])
                elif q["type"] == "contact_result":
                    live = [c for c in self.cases if c.status == "provisional"]
                    if live:
                        self.set_contact_result(live[-1].case_id, q["answered"])

    def inject(self, scenario_id: str) -> bool:
        sc = next((s for s in load_scenarios() if s["id"] == scenario_id), None)
        if sc is None or scenario_id in self.injected:
            return False
        self.injected.append(scenario_id)
        if sc.get("enable_108"):
            self.enable_extra_108()
        case_hint = f"CASE-{len(self.cases) + 1:03d}"
        for step in sc["steps"]:
            if "event" in step:
                e = step["event"]
                self._schedule(self.now + step["t"], {"kind": "event", "source": e["source"], "at": sc["at"], "method": e.get("method", "device_gnss"),
                                                      "accuracy_m": e.get("accuracy_m", 10), "payload": e["payload"], "offset_km": e.get("offset_km", 0.0)})
            elif "op" in step:
                self._schedule(self.now + step["t"], {"kind": "op", **step["op"]})
            elif step.get("on") == "unit_on_scene":
                self.triggers.append({"scenario": sc["id"], "unit_type": step["unit_type"], "delay": step["delay"], "payload": step["payload"],
                                      "fired": False, "case_id": None, "at": sc["at"]})
        self._pending_trigger_cases(sc, case_hint)
        self._deliver_due()
        self._bind_triggers()
        return True

    def _pending_trigger_cases(self, sc, case_hint) -> None:
        self._unbound = [t for t in self.triggers if t["scenario"] == sc["id"] and t["case_id"] is None]

    def _bind_triggers(self) -> None:
        """Triggers belong to the case created at the scenario's location."""
        for t in self.triggers:
            if t["case_id"] is None:
                c = next((c for c in self.cases if c.carriageway == t["at"]["carriageway"] and abs(c.chainage_km - t["at"]["chainage_km"]) <= 2.0
                          and c.status in ("provisional", "confirmed")), None)
                if c is not None:
                    t["case_id"] = c.case_id

    # ------------------------------------------------------------------ the clock
    def tick(self) -> None:
        self.now += 1
        self.tick_no += 1
        self._accept_and_ack()  # crews whose accept delay ends this minute accept BEFORE new events are decided (otherwise E1 races the acceptance)
        self._deliver_due()
        self._bind_triggers()
        self._accept_and_ack()
        self._advance_units()
        self._deliver_due()  # events scheduled with zero delay by an arrival
        self._accept_and_ack()
        for c in list(self.cases):
            if c.status in ("provisional", "confirmed"):
                self._reevaluate(c, "minute re-evaluation")
        for c in self.cases:
            if c.care_min is None and c.definitive_due_min is not None and self.now >= c.definitive_due_min:
                c.care_min = c.definitive_due_min
                c.golden_hour.crash_to_care = round(c.care_min - c.first_alarm_min, 1)
                tgt = self.hospital(c.transfer_to) if c.transfer_to else None
                c.add_timeline(self.now, "hospital", f"transfer arrives at {tgt.name if tgt else c.transfer_to}: definitive care at +{c.golden_hour.crash_to_care:.0f} min (PROJECTED, the transfer leg is not animated)", "E3")
        self._close_finished()

    # ------------------------------------------------------------------ views
    def kpis(self) -> Dict[str, Any]:
        open_cases = [c for c in self.cases if c.status in ("provisional", "confirmed")]
        to_scene = [c.golden_hour.crash_to_scene for c in self.cases if c.golden_hour.crash_to_scene is not None]
        to_care = [c.golden_hour.crash_to_care for c in self.cases if c.golden_hour.crash_to_care is not None]
        capable_ok = sum(1 for t in to_care if t <= config.GOLDEN_HOUR_MIN)  # crash_to_care is definitive care
        free = [u for u in self.units if u.status == "available"]
        return {
            "active_cases": len(open_cases),
            "units_free": len(free), "units_total": len(self.units),
            "median_time_to_scene": round(statistics.median(to_scene), 1) if to_scene else None,
            "median_crash_to_care": round(statistics.median(to_care), 1) if to_care else None,
            "pct_capable_within_60": round(100 * capable_ok / len(to_care)) if to_care else None,
            "cases_total": len(self.cases),
        }
