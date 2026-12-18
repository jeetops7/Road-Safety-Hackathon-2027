"""Engine-facing state and small pure helpers (time parsing, fact extraction)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional

from .. import config
from ..models import Case, Hospital, Unit

TWO_WHEELERS = {"two_wheeler", "motorcycle", "bike", "scooter", "bicycle", "moped"}
SOURCE_TRUST = {  # ASSUMED reporter trust per source (0-1). A low score only flags a case; it never blocks a critical dispatch.
    "call_ticket": 0.8, "crew_update": 0.95, "ais140_panic": 0.6, "app_sos": 0.5, "phone_crash": 0.4,
}
TRUST_FLAG_BELOW = 0.5  # ASSUMED


@dataclass
class EngineState:
    now_min: float  # simulation clock, minutes since 00:00 of config.SIM_DATE
    units: List[Unit]
    hospitals: List[Hospital]
    cases: List[Case]
    tau_min: float = config.TAU_MIN
    air_available: bool = config.AIR_AMBULANCE_AVAILABLE
    extra: Dict[str, Any] = field(default_factory=dict)

    @property
    def night(self) -> bool:
        return config.is_night(self.now_min % 1440)

    def unit(self, uid: str) -> Optional[Unit]:
        return next((u for u in self.units if u.unit_id == uid), None)

    def hospital(self, hid: str) -> Optional[Hospital]:
        return next((h for h in self.hospitals if h.hospital_id == hid), None)

    def case(self, cid: str) -> Optional[Case]:
        return next((c for c in self.cases if c.case_id == cid), None)


def parse_minute(iso: str) -> float:
    """ISO-8601 timestamp -> minutes since sim midnight."""
    dt = datetime.fromisoformat(iso)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=config.IST)
    return (dt - config.SIM_DATE).total_seconds() / 60.0


def tri(value: Any) -> str:
    if value is True or str(value).lower() in ("yes", "true", "y", "1"):
        return "yes"
    if value is False or str(value).lower() in ("no", "false", "n", "0"):
        return "no"
    return "unknown"


def is_human(case: Case) -> bool:
    """A human report is a call ticket, a crew update, or an app SOS that states facts."""
    for f in case.facts_by_event.values():
        src = f.get("source")
        if src == "call_ticket":
            return True
        if src == "crew_update" and not f.get("nothing_found"):  # a crew that finds nothing does not confirm a crash (P6)
            return True
        if src == "app_sos" and (f.get("is_crash") is True or f.get("hurt_count")):
            return True
    return False


def is_vulnerable(case: Case) -> bool:
    return case.crash_type == "pedestrian" or any(v in TWO_WHEELERS for v in case.vehicles)


def triage_facts(case: Case) -> Dict[str, Any]:
    return {
        "fire": case.fire, "trapped": case.trapped, "unresponsive": case.unresponsive,
        "casualties": int(case.casualties_reported), "bus": "bus" in case.vehicles, "crash_type": case.crash_type,
        "vulnerable": is_vulnerable(case), "all_walking": case.all_walking,
    }


def needs_facts(case: Case) -> Dict[str, Any]:
    return {
        "severity": case.severity, "unresponsive": case.unresponsive, "vulnerable": is_vulnerable(case), "trapped": case.trapped,
        "major_bleeding": case.major_bleeding, "several_injuries": case.casualties_reported >= 3,  # ASSUMED: 3+ casualties = several injuries
        "burns": case.burns, "fracture_suspected": case.fracture_suspected, "critical_unconfirmed": case.critical_unconfirmed,
    }
