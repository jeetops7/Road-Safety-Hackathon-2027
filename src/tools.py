"""
Crash-response tools. Same pattern as LogiFlow Sentinel's Toolbox: every tool call has a real effect on
the live simulation state, is guardrailed, and is written to an audit log.

Tools: dispatch_unit, alert_volunteers, select_hospital, prealert_hospital, request_corridor,
notify_caller (logged only, no real SMS), escalate_to_operator, plus release_unit (frees a unit).

Guardrails
  * a unit cannot be dispatched twice (it must be free)
  * a hospital must exist and meet the case's need, unless the decision is E3 stabilise-and-transfer
  * a closed (or false-alarm) case cannot be changed
Audit-log times come from the simulation clock, never the wall clock, so runs are reproducible.
"""

from __future__ import annotations

from typing import Any, Callable, Dict

from . import config, corridor
from .engine.hospital import capability_known, meets


class Toolbox:
    """Executes tool calls against a ``CrashSimulator`` (duck-typed: units, hospitals, cases, now, board...)."""

    def __init__(self, sim) -> None:
        self.sim = sim
        self.audit_log: list = []
        self._registry: Dict[str, Callable[..., Dict[str, Any]]] = {
            "dispatch_unit": self.dispatch_unit,
            "alert_volunteers": self.alert_volunteers,
            "select_hospital": self.select_hospital,
            "prealert_hospital": self.prealert_hospital,
            "request_corridor": self.request_corridor,
            "notify_caller": self.notify_caller,
            "escalate_to_operator": self.escalate_to_operator,
            "release_unit": self.release_unit,
        }

    # ------------------------------------------------------------------
    def call(self, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        fn = self._registry.get(name)
        if fn is None:
            return {"status": "error", "message": f"Unknown tool '{name}'"}
        try:
            return fn(**args)
        except TypeError as exc:
            return {"status": "error", "message": f"Bad arguments: {exc}"}

    def _record(self, case_id: str, action: str, details: str, rule: str | None = None) -> None:
        self.audit_log.insert(0, {"time": config.sim_time(self.sim.now).strftime("%H:%M"), "minute": self.sim.now,
                                  "case_id": case_id, "action": action, "details": details, "rule": rule})

    def _open_case(self, case_id: str, allow_false_alarm: bool = False):
        case = self.sim.case(case_id)
        if case is None:
            return None, {"status": "error", "message": f"Case {case_id} not found"}
        if case.status == "closed" or (case.status == "false_alarm" and not allow_false_alarm):
            return None, {"status": "error", "message": f"Case {case_id} is {case.status} and cannot be changed"}
        return case, None

    # ------------------------------------------------------------------ tools
    def dispatch_unit(self, unit_id: str, case_id: str, eta_min: float = 0.0, replaces: str | None = None) -> Dict[str, Any]:
        case, err = self._open_case(case_id)
        if err:
            return err
        unit = self.sim.unit(unit_id)
        if unit is None:
            return {"status": "error", "message": f"Unit {unit_id} not found"}
        if unit.status not in ("available", "returning") or unit.case_id is not None:
            return {"status": "error", "message": f"{unit_id} is {unit.status}"
                    + (f" on {unit.case_id}" if unit.case_id else "") + " and cannot be dispatched twice"}
        night = self.sim.night
        legs = corridor.unit_route_to_scene(unit, case.chainage_km, case.carriageway, night)
        delay = unit.activation_delay_min if (unit.backup_108 and unit.status == "available") else 0.0  # ASSUMED 108 activation delay
        unit.status, unit.case_id = "dispatched", case_id
        unit.legs, unit.leg_started_min = legs, self.sim.now + delay
        unit.phase_done_min = self.sim.now + delay + corridor.legs_minutes(legs)
        eta = delay + corridor.legs_minutes(legs)
        self._record(case_id, "DISPATCH", f"{unit.name}: ETA {eta:.1f} min" + (f" (replaces {replaces})" if replaces else ""),
                     "E1" if replaces else None)
        return {"status": "success", "unit_id": unit_id, "eta_min": round(eta, 1), "legs": len(legs)}

    def release_unit(self, unit_id: str, case_id: str) -> Dict[str, Any]:
        unit = self.sim.unit(unit_id)
        if unit is None:
            return {"status": "error", "message": f"Unit {unit_id} not found"}
        if unit.case_id != case_id:
            return {"status": "error", "message": f"{unit_id} is not assigned to {case_id}"}
        self.sim.send_home(unit)
        self._record(case_id, "RELEASE", f"{unit.name} released")
        return {"status": "success", "unit_id": unit_id}

    def alert_volunteers(self, case_id: str, chainage_km: float, carriageway: str, radius_km: float = 5) -> Dict[str, Any]:
        case, err = self._open_case(case_id)
        if err:
            return err
        self.sim.volunteer_alerts.append({"case_id": case_id, "chainage_km": chainage_km, "carriageway": carriageway,
                                          "radius_km": radius_km, "minute": self.sim.now, "simulated": True})
        self._record(case_id, "VOLUNTEERS", f"volunteers within {radius_km:.0f} km ahead of km {chainage_km:.1f} alerted (simulated; Good Samaritan limits apply)", "E2")
        return {"status": "success", "radius_km": radius_km}

    def select_hospital(self, case_id: str, hospital_id: str, e3: bool = False, eta_min: float = 0.0) -> Dict[str, Any]:
        case, err = self._open_case(case_id)
        if err:
            return err
        h = self.sim.hospital(hospital_id)
        if h is None:
            return {"status": "error", "message": f"Hospital {hospital_id} not found"}
        if not e3:
            if not capability_known(h, self.sim.now):
                return {"status": "error", "message": f"{h.name}: capability data older than {config.CAPABILITY_STALE_H:.0f} h counts as unknown"}
            if not meets(h, case.needs):
                missing = [n for n in case.needs if not getattr(h, n, False)]
                return {"status": "error", "message": f"{h.name} does not meet the need (missing {', '.join(missing) or 'online status'})"}
        self._record(case_id, "HOSPITAL", f"target {h.name}" + (" (E3 stabilise-and-transfer)" if e3 else f", ETA {eta_min:.1f} min"), "E3" if e3 else None)
        return {"status": "success", "hospital_id": hospital_id, "name": h.name, "e3": e3}

    def prealert_hospital(self, case_id: str, hospital_id: str, profile: str = "") -> Dict[str, Any]:
        case, err = self._open_case(case_id)
        if err:
            return err
        h = self.sim.hospital(hospital_id)
        if h is None:
            return {"status": "error", "message": f"Hospital {hospital_id} not found"}
        self.sim.board.setdefault(hospital_id, []).append({
            "case_id": case_id, "profile": profile, "prealert_min": self.sim.now, "acked_min": None, "arrived_min": None,
            "status": "pending", "simulated": True})
        self._record(case_id, "PREALERT", f"{h.name} pre-alerted: {profile}")
        return {"status": "success", "hospital_id": hospital_id}

    def request_corridor(self, case_id: str, chainage_km: float, carriageway: str) -> Dict[str, Any]:
        case, err = self._open_case(case_id)
        if err:
            return err
        self.sim.corridor_requests.append({"case_id": case_id, "chainage_km": chainage_km, "carriageway": carriageway, "minute": self.sim.now})
        self._record(case_id, "CORRIDOR", f"traffic control asked to keep the {carriageway.replace('_', ' ')} lane clear near km {chainage_km:.1f} (logged only)")
        return {"status": "success"}

    def notify_caller(self, case_id: str, message: str) -> Dict[str, Any]:
        case, err = self._open_case(case_id)
        if err:
            return err
        if not message.strip():
            return {"status": "error", "message": "Message cannot be empty"}
        self.sim.notifications.append({"case_id": case_id, "message": message, "minute": self.sim.now, "logged_only": True})
        self._record(case_id, "NOTIFY", f"caller message (logged only, no SMS sent): {message}")
        return {"status": "success", "sent": False, "logged_only": True}

    def escalate_to_operator(self, case_id: str, reason: str) -> Dict[str, Any]:
        case, err = self._open_case(case_id, allow_false_alarm=True)
        if err:
            return err
        if not reason.strip():
            return {"status": "error", "message": "Escalation reason cannot be empty"}
        self.sim.operator_queue.append({"case_id": case_id, "reason": reason, "minute": self.sim.now})
        self._record(case_id, "ESCALATE", reason)
        return {"status": "success", "operator_notified": True}
