"""
Generate ``rules/*.json`` (GoRules ZEN JDM decision tables) from the readable definitions below.

    python -m scripts.build_rules

The JSON files are the source of truth once written: edit them directly (or in the GoRules
editor) if you prefer. This script exists so the table content is easy to review in one place.
Each rule's ``_description`` carries its source. Cells are ZEN unary expressions.
"""

from __future__ import annotations

import json
from pathlib import Path

RULES = Path(__file__).resolve().parent.parent / "rules"
TEAM = "team assumption, pending clinician review"


def table(title: str, policy: str, inputs: list, outputs: list, rows: list, notes: str, defaults: dict | None = None) -> dict:
    in_cols = [{"id": f"i{k}", "name": f, "field": f} for k, f in enumerate(inputs)]
    out_cols = [{"id": f"o{k}", "name": f, "field": f} for k, f in enumerate(outputs)]
    rules = []
    for n, (rid, source, cond, out) in enumerate(rows):
        r = {"_id": f"{rid.lower()}-{n}", "_description": f"{rid}: {source}"}
        for k, f in enumerate(inputs):
            r[f"i{k}"] = cond.get(f, "")
        for k, f in enumerate(outputs):
            r[f"o{k}"] = out.get(f, "")
        rules.append(r)
    doc = {
        "contentType": "application/vnd.gorules.decision",
        "nodes": [
            {"id": "in", "type": "inputNode", "name": "Request", "position": {"x": 0, "y": 100}},
            {"id": "t", "type": "decisionTableNode", "name": title, "description": notes, "position": {"x": 260, "y": 100},
             "content": {"hitPolicy": policy, "inputs": in_cols, "outputs": out_cols, "rules": rules}},
            {"id": "out", "type": "outputNode", "name": "Response", "position": {"x": 520, "y": 100}},
        ],
        "edges": [{"id": "e1", "sourceId": "in", "targetId": "t", "type": "edge"},
                  {"id": "e2", "sourceId": "t", "targetId": "out", "type": "edge"}],
    }
    if defaults:
        doc["defaults"] = defaults  # used by the runner when nothing matches (T0)
    return doc


def S(x: str) -> str:
    return f'"{x}"'


# ----------------------------------------------------------------------------- triage (collect)
TRIAGE_OUT = ["rule_id", "severity", "ambulances", "patrol", "crane", "fire_service", "prealert_hospitals", "supervisor", "ambulance_if_requested"]
triage = table(
    "Triage", "collect",
    ["fire", "trapped", "unresponsive", "casualties", "bus", "crash_type", "vulnerable", "all_walking"],
    TRIAGE_OUT,
    [
        ("T1", f"fire = yes -> Critical; fire service + ambulance. Source: {TEAM}; fire response per NHAI incident management", {"fire": S("yes")},
         {"rule_id": S("T1"), "severity": S("Critical"), "ambulances": "1", "fire_service": "1"}),
        ("T2", f"trapped = yes -> Critical; crane/cutter + ambulance. Source: {TEAM}; extrication per NHAI incident management", {"trapped": S("yes")},
         {"rule_id": S("T2"), "severity": S("Critical"), "ambulances": "1", "crane": "1"}),
        ("T3", "casualties >= 5 -> Mass casualty; 3 ambulances, 2 hospitals pre-alerted, supervisor alerted. Source: START mass-casualty triage; " + TEAM,
         {"casualties": ">= 5"},
         {"rule_id": S("T3"), "severity": S("Mass casualty"), "ambulances": "3", "prealert_hospitals": "2", "supervisor": "true"}),
        ("T3", "a bus is involved -> Mass casualty (same outputs as above). Source: START; " + TEAM, {"bus": "true"},
         {"rule_id": S("T3"), "severity": S("Mass casualty"), "ambulances": "3", "prealert_hospitals": "2", "supervisor": "true"}),
        ("T4", "pedestrian / two-wheeler AND unresponsive = yes -> Critical; ambulance. Source: CDC Field Triage Guidelines 2021 (altered mental status, vulnerable road user)",
         {"vulnerable": "true", "unresponsive": S("yes")}, {"rule_id": S("T4"), "severity": S("Critical"), "ambulances": "1"}),
        ("T4", "pedestrian / two-wheeler AND unresponsive = unknown -> Critical; ambulance (unknown is treated as yes). Source: CDC Field Triage Guidelines 2021; " + TEAM,
         {"vulnerable": "true", "unresponsive": S("unknown")}, {"rule_id": S("T4"), "severity": S("Critical"), "ambulances": "1"}),
        ("T5", "head-on -> Critical; ambulance + patrol. Source: CDC Field Triage Guidelines 2021 (high-energy mechanism); " + TEAM,
         {"crash_type": S("head_on")}, {"rule_id": S("T5"), "severity": S("Critical"), "ambulances": "1", "patrol": "1"}),
        ("T6", "rear-end AND everyone walking AND nobody trapped -> Minor; patrol, ambulance only if requested. Source: START (walking wounded = minor); " + TEAM,
         {"crash_type": S("rear_end"), "all_walking": S("yes"), "trapped": S("no")},
         {"rule_id": S("T6"), "severity": S("Minor"), "ambulances": "0", "patrol": "1", "ambulance_if_requested": "true"}),
    ],
    "Hit policy collect: every matching row adds its assets (max count per asset type); severity = highest matched (Minor < Critical < Mass casualty). "
    "T0 (nothing matched) is the default below: Critical until confirmed.",
    defaults={"rule_id": "T0", "severity": "Critical", "ambulances": 1, "note": "Critical until confirmed (safe default). Source: team assumption"},
)

# ----------------------------------------------------------------------------- provisional (first)
PROV_OUT = ["rule_id", "status", "dispatch", "assume_unresponsive", "operator_call_within_min", "note"]
provisional = table(
    "Provisional", "first",
    ["human_report", "has_machine", "voice_silent", "has_ais140", "has_app_sos", "has_phone_crash", "other_report_nearby", "contact_answered", "stopped_min", "age_min", "nothing_found"],
    PROV_OUT,
    [
        ("P5", "a machine alert merged with a human report -> confirmed; human facts fill the record; the most precise location wins. Source: " + TEAM,
         {"human_report": "true", "has_machine": "true"},
         {"rule_id": S("P5"), "status": S("confirmed"), "dispatch": S("by_triage"), "note": S("machine alert corroborated by a human report")}),
        ("P6", "unconfirmed after 10 min and the unit finds nothing -> false alarm, reason recorded. Source: " + TEAM,
         {"human_report": "false", "age_min": ">= 10", "nothing_found": "true"},
         {"rule_id": S("P6"), "status": S("false_alarm"), "dispatch": S("stand_down"), "note": S("unconfirmed for 10 min and the unit found nothing at the location")}),
        ("P1", "phone crash alert and nobody speaks -> Critical at once, treat as unresponsive, dispatch without waiting. Source: Android/iOS crash detection behaviour; " + TEAM,
         {"human_report": "false", "voice_silent": "true", "has_phone_crash": "true"},
         {"rule_id": S("P1"), "status": S("provisional"), "dispatch": S("immediate"), "assume_unresponsive": "true", "note": S("silent line after phone crash alert: dispatch without waiting")}),
        ("P1", "a silent 112 app SOS line is handled as P1. Source: " + TEAM,
         {"human_report": "false", "voice_silent": "true", "has_app_sos": "true"},
         {"rule_id": S("P1"), "status": S("provisional"), "dispatch": S("immediate"), "assume_unresponsive": "true", "note": S("silent SOS line handled as P1")}),
        ("P3", "P2 call unanswered and the vehicle stopped on the carriageway for 3 min -> send nearest patrol; add an ambulance on confirmation or a second report. Source: " + TEAM,
         {"human_report": "false", "has_ais140": "true", "contact_answered": S("no"), "stopped_min": ">= 3"},
         {"rule_id": S("P3"), "status": S("provisional"), "dispatch": S("patrol_first"), "note": S("contact unanswered and vehicle stopped 3 min: patrol first")}),
        ("P2", "AIS-140 panic with no other report within 2 km / 15 min -> provisional; operator calls the registered contact within 1 min. Source: AIS-140 panic-button spec (MoRTH); " + TEAM,
         {"human_report": "false", "has_ais140": "true", "other_report_nearby": "false"},
         {"rule_id": S("P2"), "status": S("provisional"), "dispatch": S("hold"), "operator_call_within_min": "1", "note": S("operator calls the registered contact within 1 min")}),
        ("P4", "112 app SOS with location only -> provisional; a silent line is handled as P1 (row above). Source: 112 India SOS app; " + TEAM,
         {"human_report": "false", "has_app_sos": "true"},
         {"rule_id": S("P4"), "status": S("provisional"), "dispatch": S("hold"), "operator_call_within_min": "1", "note": S("SOS with location only: operator calls back")}),
    ],
    "Hit policy first: rows are evaluated top to bottom. No row matching means the case has a human report (or nothing machine-originated): status confirmed.",
)

# ----------------------------------------------------------------------------- escalation (collect)
ESC_OUT = ["rule_id", "action"]
escalation = table(
    "Escalation", "collect",
    ["pending_offer_age_min", "best_scene_eta_min", "projected_crash_to_care_min", "air_available", "unacked_prealert_min", "minutes_since_alarm", "unit_on_scene", "has_unit_assigned_or_needed"],
    ESC_OUT,
    [
        ("E1", "no unit accepts within 1 min -> offer the next unit. Source: NHAI incident management circular (accept in 1 min)", {"pending_offer_age_min": ">= 1"},
         {"rule_id": S("E1"), "action": S("offer_next_unit")}),
        ("E2", "best unit ETA to scene > 10 min -> alert volunteers ahead and send a second unit. Source: NHAI circular (reach scene in 10 min within 10 km); Good Samaritan rules",
         {"best_scene_eta_min": "> 10"}, {"rule_id": S("E2"), "action": S("alert_volunteers_and_second_unit")}),
        ("E3", "ground ETA to a capable hospital > 60 min and air ambulance available -> air. Source: NHAI circular (nearest hospital within 1 h)",
         {"projected_crash_to_care_min": "> 60", "air_available": "true"}, {"rule_id": S("E3"), "action": S("request_air")}),
        ("E3", "ground ETA to a capable hospital > 60 min and no air ambulance -> stabilise at the nearest hospital and plan a transfer. Source: NHAI circular; " + TEAM,
         {"projected_crash_to_care_min": "> 60", "air_available": "false"}, {"rule_id": S("E3"), "action": S("stabilise_and_transfer")}),
        ("E4", "no hospital acknowledgement within 3 min -> operator calls the hospital. Source: " + TEAM, {"unacked_prealert_min": ">= 3"},
         {"rule_id": S("E4"), "action": S("operator_calls_hospital")}),
        ("E5", "15 min since first alarm with no unit on scene -> supervisor alert. Source: " + TEAM,
         {"minutes_since_alarm": ">= 15", "unit_on_scene": "false", "has_unit_assigned_or_needed": "true"}, {"rule_id": S("E5"), "action": S("supervisor_alert")}),
    ],
    "Hit policy collect, evaluated on every simulated minute.",
)

# ----------------------------------------------------------------------------- hospital needs (collect)
NEED_OUT = ["rule_id", "ct_24x7", "neurosurgery_on_call", "trauma_bay", "blood_bank", "general_surgery", "burns_unit", "orthopaedics", "casualty"]
needs = table(
    "Hospital needs", "collect",
    ["severity", "unresponsive", "vulnerable", "trapped", "major_bleeding", "several_injuries", "burns", "fracture_suspected", "critical_unconfirmed"],
    NEED_OUT,
    [
        ("H1", "suspected head injury (unresponsive) -> CT 24x7 and neurosurgery on call. Source: CDC Field Triage Guidelines 2021; " + TEAM, {"unresponsive": S("yes")},
         {"rule_id": S("H1"), "ct_24x7": "true", "neurosurgery_on_call": "true"}),
        ("H1", "suspected head injury (pedestrian / two-wheeler) -> CT 24x7 and neurosurgery on call. Source: CDC Field Triage Guidelines 2021; " + TEAM, {"vulnerable": "true"},
         {"rule_id": S("H1"), "ct_24x7": "true", "neurosurgery_on_call": "true"}),
        ("H2", "trapped -> trauma bay, blood bank, surgery. Source: " + TEAM, {"trapped": S("yes")},
         {"rule_id": S("H2"), "trauma_bay": "true", "blood_bank": "true", "general_surgery": "true"}),
        ("H2", "major bleeding -> trauma bay, blood bank, surgery. Source: " + TEAM, {"major_bleeding": S("yes")},
         {"rule_id": S("H2"), "trauma_bay": "true", "blood_bank": "true", "general_surgery": "true"}),
        ("H2", "several injuries -> trauma bay, blood bank, surgery. Source: " + TEAM, {"several_injuries": "true"},
         {"rule_id": S("H2"), "trauma_bay": "true", "blood_bank": "true", "general_surgery": "true"}),
        ("H2", "Critical until confirmed (T0): the safe default is a trauma-capable hospital. Source: " + TEAM, {"critical_unconfirmed": "true"},
         {"rule_id": S("H2"), "trauma_bay": "true", "blood_bank": "true", "general_surgery": "true"}),
        ("H3", "burns -> burns unit. Source: " + TEAM, {"burns": S("yes")}, {"rule_id": S("H3"), "burns_unit": "true"}),
        ("H4", "suspected stable fractures -> orthopaedics. Source: " + TEAM, {"fracture_suspected": S("yes")}, {"rule_id": S("H4"), "orthopaedics": "true"}),
        ("H5", "minor -> any casualty department. Source: " + TEAM, {"severity": S("Minor")}, {"rule_id": S("H5"), "casualty": "true"}),
    ],
    "Hit policy collect: the needs of every matching row are combined (OR).",
)


def main() -> None:
    RULES.mkdir(exist_ok=True)
    for name, doc in (("triage", triage), ("provisional", provisional), ("escalation", escalation), ("hospital_needs", needs)):
        (RULES / f"{name}.json").write_text(json.dumps(doc, indent=1, ensure_ascii=False), encoding="utf-8")
        print("wrote", RULES / f"{name}.json")


if __name__ == "__main__":
    main()
