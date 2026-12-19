"""
Every tunable number in one place.

Anything marked ``# ASSUMED:`` is a team assumption, not a measured or
published value. All of them are listed in ``docs/assumptions.md``.
Nothing in here is read from the wall clock or from randomness.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
RULES = ROOT / "rules"
RESULTS = ROOT / "results"

IST = timezone(timedelta(hours=5, minutes=30))

# --- simulation clock -------------------------------------------------------
# ASSUMED: demo date and start time. 19:30 IST so that night is the default case.
SIM_DATE = datetime(2026, 12, 19, 0, 0, tzinfo=IST)
SIM_START_MIN = 19 * 60 + 30  # minutes after midnight
NIGHT_FROM_H, NIGHT_TO_H = 19, 6  # ASSUMED: speeds drop between 19:00 and 06:00

# --- travel speeds (km/h) --------------------------------------------------
SPEEDS = {
    # ASSUMED: ambulance on the expressway, day / night
    "ambulance_expressway": 80.0,
    "ambulance_expressway_night": 70.0,
    # ASSUMED: ambulance on access roads (exit to hospital), day / night
    "ambulance_access": 35.0,
    "ambulance_access_night": 30.0,
    # ASSUMED: patrol car, crane (heavy, slower), fire tender
    "patrol_expressway": 90.0,
    "patrol_expressway_night": 80.0,
    "crane_expressway": 60.0,
    "crane_expressway_night": 55.0,
    "fire_service_expressway": 70.0,
    "fire_service_expressway_night": 60.0,
}
ACCESS_DETOUR_FACTOR = 1.4  # ASSUMED: access-road length = straight line x 1.4
INTERCHANGE_TURN_MIN = 2.0  # ASSUMED: minutes lost to leave, turn and rejoin at an interchange
LOAD_MIN = 6.0  # ASSUMED: minutes on scene to stabilise and load a patient
HANDOVER_MIN = 5.0  # ASSUMED: minutes to hand over at the hospital door
SCENE_CLEAR_MIN = 30.0  # ASSUMED: minutes a patrol/crane stays on scene

# --- hospital ranking ---------------------------------------------------------
TAU_MIN = 5.0  # ASSUMED: near-tie band tau in minutes. THE editable cell referenced in the brief.
CAPABILITY_STALE_H = 12.0  # brief: capability older than 12 h counts as unknown
GOLDEN_HOUR_MIN = 60.0  # NHAI: nearest hospital within one hour

# --- merge rule M1 ----------------------------------------------------------
MERGE_RADIUS_KM = 2.0
MERGE_WINDOW_MIN = 15.0

# --- provisional rules P1-P6 ------------------------------------------------
P2_RADIUS_KM = 2.0
P2_WINDOW_MIN = 15.0
P2_CALL_BY_MIN = 1.0  # operator calls the registered contact within 1 min
P3_STOPPED_MIN = 3.0  # vehicle stopped on carriageway for 3 min
P6_UNCONFIRMED_MIN = 10.0

# --- escalation E1-E5 ---------------------------------------------------------
E1_ACCEPT_MIN = 1.0  # NHAI: ambulance accepts in 1 min
E2_SCENE_ETA_MIN = 10.0  # NHAI: scene within 10 min
E3_HOSPITAL_ETA_MIN = 60.0
# E3 mode when crash-to-arrival at a capable hospital would exceed 60 min and no air ambulance is available:
#   "drafted"       stabilise at the nearest hospital, then transfer (the table as drafted)
#   "unstable_only" ASSUMED, pending clinician review: stabilise first only if unresponsive = yes AND (major bleeding OR trapped)
#   "off"           always go direct to the nearest capable hospital; E3 only flags an air ambulance if one is available
E3_MODES = ("drafted", "unstable_only", "off")
# Default: unstable_only, an ASSUMED rule PENDING CLINICIAN REVIEW. Set E3_MODE=drafted or off to switch (or use the UI switch).
E3_MODE_DEFAULT = os.environ.get("E3_MODE", "unstable_only")
if E3_MODE_DEFAULT not in E3_MODES:
    E3_MODE_DEFAULT = "unstable_only"
# E3_MODE is the live value: the UI switch changes it for the running server; Reset (and a page load) restore E3_MODE_DEFAULT
E3_MODE = E3_MODE_DEFAULT
E3_MODE_LABELS = {
    "drafted": "drafted: stabilise at the nearest hospital whenever capable care is over 60 min away",
    "unstable_only": "unstable_only (pending clinician review): stabilise first only if unresponsive and (major bleeding or trapped)",
    "off": "off: always go direct; E3 only flags an air ambulance if one is available",
}
E2_AMBULANCE_RESERVE = 1
STATE_108_BACKUP = os.environ.get("STATE_108_BACKUP", "1") != "0"  # ASSUMED: 4 state 108 ambulances a T3 mass casualty can call (data/units.json)
SHARE_WALKING_TRANSPORT = True  # ASSUMED: walking wounded (T6-minor) may share one transport
WALKING_WOUNDED_PER_TRIP = 4  # ASSUMED: seated walking wounded one ambulance can carry  # ASSUMED: E2 may send a second ambulance only if at least this many ambulances stay free for the corridor (T3 mass casualty is exempt)
E4_HOSPITAL_ACK_MIN = 3.0
E5_NO_UNIT_MIN = 15.0

# --- simulator ----------------------------------------------------------------
UNIT_ACCEPT_DELAY_MIN = 1  # ASSUMED: crews accept after one minute
HOSPITAL_ACK_DELAY_MIN = 2  # ASSUMED: hospitals acknowledge a pre-alert after 2 min
AIR_AMBULANCE_AVAILABLE = False  # ASSUMED: no air ambulance on this corridor in the demo
HOSPITAL_HANDLING_DELAY_MIN = 40.0  # ASSUMED: delay of a second (inter-hospital) transfer
MCI_SPLIT_MAX_EXTRA_MIN = 15.0  # ASSUMED: in a mass-casualty case the 2nd hospital takes patients only if it is at most 15 min further

# --- corridor -----------------------------------------------------------------
CORRIDOR_STEP_M = 100
CARRIAGEWAYS = ("pune_bound", "mumbai_bound")


def is_night(minute_of_day: float) -> bool:
    h = (minute_of_day // 60) % 24
    return h >= NIGHT_FROM_H or h < NIGHT_TO_H


def sim_time(minutes_since_midnight: float) -> datetime:
    return SIM_DATE + timedelta(minutes=minutes_since_midnight)
