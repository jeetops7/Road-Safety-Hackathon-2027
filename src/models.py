"""
Shared formats (PROPOSAL for the team to confirm). One module on purpose:
changing the event envelope, case object or trace step is a one-file edit.

Pydantic v2. See ``docs/formats.md`` for the human-readable version.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field

from . import config

# ---------------------------------------------------------------------------
# Enumerations
# ---------------------------------------------------------------------------
Source = Literal["call_ticket", "app_sos", "ais140_panic", "phone_crash", "crew_update"]
LocationMethod = Literal["device_gnss", "android_els", "operator_chainage"]
# precedence when merging: lower index = more precise
LOCATION_PRECEDENCE: List[str] = ["device_gnss", "android_els", "operator_chainage"]

CaseStatus = Literal["provisional", "confirmed", "false_alarm", "closed"]
Carriageway = Literal["pune_bound", "mumbai_bound"]
CrashType = Literal["head_on", "rear_end", "side", "rollover", "pedestrian", "run_off", "unknown"]
Tri = Literal["yes", "no", "unknown"]
Severity = Literal["Minor", "Critical", "Mass casualty"]
SEVERITY_RANK: Dict[str, int] = {"Minor": 1, "Critical": 2, "Mass casualty": 3}

UnitType = Literal["ambulance", "patrol", "crane", "fire_service"]
UnitStatus = Literal["available", "dispatched", "on_scene", "transporting", "returning"]


# ---------------------------------------------------------------------------
# Event envelope: every source posts this to POST /api/events
# ---------------------------------------------------------------------------
class Location(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lat: float
    lon: float
    method: LocationMethod = "device_gnss"
    accuracy_m: float = 10.0
    # operator_chainage events may carry the km marker the operator typed
    chainage_km: Optional[float] = None
    carriageway: Optional[Carriageway] = None


class Event(BaseModel):
    event_id: str
    source: Source
    received_at: str  # ISO-8601 with +05:30
    location: Location
    payload: Dict[str, Any] = Field(default_factory=dict)
    simulated: bool = False  # True for anything the simulator generated (shown as SIMULATED INPUT)


# payload fields per source (documentation + light validation in the engine)
PAYLOAD_FIELDS: Dict[str, List[str]] = {
    "call_ticket": ["crash_type", "vehicles", "casualties_reported", "trapped", "fire", "unresponsive",
                    "operator_id", "free_text",
                    # proposed extras the decision tables need (see docs/formats.md)
                    "all_walking", "major_bleeding", "burns", "fracture_suspected", "conscious",
                    "ambulance_requested", "cashless_requested", "walking_wounded"],
    "app_sos": ["user_ref", "generated_call_id", "is_crash", "hurt_count", "trapped"],
    "ais140_panic": ["vehicle_reg", "vehicle_class", "alert_id"],
    "phone_crash": ["platform", "voice_on_line"],
    "crew_update": ["unit_id", "crash_type", "vehicles", "casualties_reported", "trapped", "fire", "unresponsive",
                    "all_walking", "major_bleeding", "burns", "fracture_suspected", "conscious",
                    "nothing_found", "cashless_requested", "walking_wounded"],
}


# ---------------------------------------------------------------------------
# Trace step: exactly Sentinel's shape so the Agent tab renders it unchanged
# ---------------------------------------------------------------------------
class TraceStep(BaseModel):
    thought: str
    tool: str
    args: Dict[str, Any] = Field(default_factory=dict)
    observation: Dict[str, Any] = Field(default_factory=dict)

    def as_dict(self) -> Dict[str, Any]:
        return self.model_dump()


# ---------------------------------------------------------------------------
# Case object
# ---------------------------------------------------------------------------
class TimelineEntry(BaseModel):
    t: str  # ISO time on the simulation clock
    minute: float  # minutes since sim midnight
    kind: str  # event | rule | dispatch | arrival | hospital | status | note
    text: str
    rule: Optional[str] = None


class GoldenHour(BaseModel):
    crash_to_dispatch: Optional[float] = None
    crash_to_scene: Optional[float] = None
    crash_to_care: Optional[float] = None  # definitive care: arrival at a hospital that meets the need (via a transfer if needed)
    crash_to_first_hospital: Optional[float] = None  # arrival at the first hospital, which may only stabilise


class Case(BaseModel):
    case_id: str
    status: CaseStatus = "provisional"
    possible_duplicate: bool = False
    first_alarm_at: str = ""
    first_alarm_min: float = 0.0
    events: List[str] = Field(default_factory=list)  # linked event_ids
    sources: List[str] = Field(default_factory=list)  # one entry per linked event, e.g. call_ticket
    chainage_km: float = 0.0
    carriageway: Carriageway = "pune_bound"
    lat: float = 0.0
    lon: float = 0.0
    location_method: str = "operator_chainage"
    accuracy_m: float = 100.0
    digipin: str = ""
    crash_type: CrashType = "unknown"
    vehicles: List[str] = Field(default_factory=list)
    casualties_reported: int = 0
    trapped: Tri = "unknown"
    fire: Tri = "unknown"
    unresponsive: Tri = "unknown"
    # proposed extras (docs/formats.md)
    all_walking: Tri = "unknown"
    major_bleeding: Tri = "unknown"
    burns: Tri = "unknown"
    fracture_suspected: Tri = "unknown"
    conscious: Tri = "unknown"
    ambulance_requested: bool = False
    cashless_requested: bool = False
    voice_silent: bool = False  # P1: phone crash alert with nobody on the line
    vehicle_stopped_since_min: Optional[float] = None  # AIS-140: stopped on carriageway since
    contact_answered: Tri = "unknown"  # P2 call to the registered contact
    nothing_found: bool = False  # crew found nothing on scene (P6)
    unresponsive_assumed: bool = False  # set by P1; any human statement overrides it
    last_event_min: float = 0.0
    declined_units: List[str] = Field(default_factory=list)
    second_unit_sent: bool = False
    caller_notified: bool = False
    corridor_requested: bool = False
    ack_escalated: List[str] = Field(default_factory=list)
    patrol_sent_p3: bool = False
    contact_call_due_min: Optional[float] = None
    prov_note: str = ""
    target_eta_min: Optional[float] = None
    projected_crash_to_care_min: Optional[float] = None
    care_arrivals: List[float] = Field(default_factory=list)
    hospital_assignments: Dict[str, str] = Field(default_factory=dict)  # ambulance unit_id -> hospital_id of its CURRENT/last trip
    patients_transported: int = 0  # people that have left the scene, walking wounded included (an ambulance may make several trips)
    walking_wounded: int = 0  # proposed field: casualties able to walk (T6-minor), may share one transport
    walking_transported: int = 0
    reporter_trust: float = 0.5
    trust_flag: bool = False
    severity: Severity = "Critical"
    critical_unconfirmed: bool = False  # T0 fired
    needs: List[str] = Field(default_factory=list)  # hospital capability needs (H rules)
    assets_required: Dict[str, int] = Field(default_factory=dict)
    assigned_units: List[str] = Field(default_factory=list)
    unit_accepted: Dict[str, float] = Field(default_factory=dict)  # unit_id -> accept minute
    dispatch_offered: Dict[str, float] = Field(default_factory=dict)  # unit_id -> offer minute
    target_hospital: Optional[str] = None
    prealerted_hospitals: List[str] = Field(default_factory=list)
    prealert_at: Dict[str, float] = Field(default_factory=dict)
    hospital_acked: Dict[str, float] = Field(default_factory=dict)
    volunteers_alerted: bool = False
    supervisor_alerted: bool = False
    stabilise_and_transfer: bool = False
    air_requested: bool = False
    rules_fired: List[str] = Field(default_factory=list)
    timeline: List[TimelineEntry] = Field(default_factory=list)
    golden_hour: GoldenHour = Field(default_factory=GoldenHour)
    scene_arrival_min: Optional[float] = None
    transport_start_min: Optional[float] = None
    care_min: Optional[float] = None  # definitive care reached (sim minute)
    first_hospital_min: Optional[float] = None
    definitive_due_min: Optional[float] = None  # projected: first arrival + handling delay + second leg
    transfer_to: Optional[str] = None
    carriageway_unconfirmed: bool = False
    e2_held: bool = False
    closed_min: Optional[float] = None
    dispatch_min: Optional[float] = None
    simulated: bool = False
    # facts as last stated by each source, used for the "no contradicting facts" test
    facts_by_event: Dict[str, Dict[str, Any]] = Field(default_factory=dict)

    def add_timeline(self, minute: float, kind: str, text: str, rule: Optional[str] = None) -> None:
        self.timeline.append(TimelineEntry(t=config.sim_time(minute).isoformat(), minute=minute,
                                           kind=kind, text=text, rule=rule))

    def stretcher_left(self) -> int:
        """Stretcher (non-walking) patients still on scene."""
        total = max(1, self.casualties_reported) - min(self.walking_wounded, max(1, self.casualties_reported))
        return max(0, total - (self.patients_transported - self.walking_transported))

    def walking_left(self) -> int:
        return max(0, min(self.walking_wounded, max(1, self.casualties_reported)) - self.walking_transported)

    def add_rule(self, rule: str) -> None:
        if rule not in self.rules_fired:
            self.rules_fired.append(rule)


# ---------------------------------------------------------------------------
# Decision returned by engine.runner.decide
# ---------------------------------------------------------------------------
class Action(BaseModel):
    """One side effect the orchestrator should perform through the Toolbox."""
    tool: str
    args: Dict[str, Any] = Field(default_factory=dict)
    rule: Optional[str] = None


class Decision(BaseModel):
    case: Case
    actions: List[Action] = Field(default_factory=list)
    trace: List[TraceStep] = Field(default_factory=list)
    rules_fired: List[str] = Field(default_factory=list)  # fired in THIS decision
    merged: bool = False
    new_case: bool = False


# ---------------------------------------------------------------------------
# Static data records
# ---------------------------------------------------------------------------
class Unit(BaseModel):
    unit_id: str
    type: UnitType
    name: str
    base_site: str
    base_chainage_km: float
    base_carriageway: Carriageway
    chainage_km: float  # current position
    carriageway: Carriageway
    status: UnitStatus = "available"
    case_id: Optional[str] = None
    assumed: bool = True
    note: str = ""
    # filled by the simulator while moving
    legs: List[Dict[str, Any]] = Field(default_factory=list)
    leg_started_min: float = 0.0
    phase_done_min: Optional[float] = None
    backup_108: bool = False  # ASSUMED state 108 back-up: only a T3 mass casualty may call it
    activation_delay_min: float = 0.0  # extra minutes before a back-up unit rolls (ASSUMED)


class Hospital(BaseModel):
    hospital_id: str
    name: str
    lat: float
    lon: float
    osm_id: Optional[str] = None
    town: str = ""
    chainage_km: float = 0.0  # nearest point on the corridor
    exit_chainage_km: float = 0.0  # where a vehicle leaves the expressway
    exit_name: str = ""
    access_km: float = 0.0  # access-road leg, exit -> hospital
    trauma_bay: bool = False
    ct_24x7: bool = False
    neurosurgery_on_call: bool = False
    orthopaedics: bool = False
    burns_unit: bool = False
    blood_bank: bool = False
    general_surgery: bool = False  # proposed extra: H2 needs "surgery"
    casualty: bool = True  # proposed extra: H5 "any casualty department"
    icu_beds_free: int = 0
    pm_rahat_designated: bool = False
    last_updated: str = ""  # ISO; capability older than 12 h counts as unknown
    capability_updated_min: float = -60.0  # minutes on the sim clock
    assumed: bool = True  # ALL capability values are assumed in this PoC
    online: bool = True


CAPABILITY_FIELDS = ["trauma_bay", "ct_24x7", "neurosurgery_on_call", "orthopaedics", "burns_unit",
                     "blood_bank", "general_surgery", "casualty"]


