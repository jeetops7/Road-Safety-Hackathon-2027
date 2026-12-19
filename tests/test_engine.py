"""Tests for the rules engine, merge rule, hospital choice, ETA, DIGIPIN, guardrails and scenario determinism.

Run: python -m pytest -q
"""

from __future__ import annotations

import json
import os
import statistics
import time

import pytest
from hypothesis import given, settings, strategies as st

from src import config, corridor, digipin
from src.engine import rules as R
from src.engine.hospital import rank_hospitals
from src.engine.runner import decide
from src.engine.state import EngineState
from src.models import SEVERITY_RANK, Hospital
from src.simulator import CrashSimulator

TRI = ["yes", "no", "unknown"]


def triage_outcome(facts, engine=None):
    """Mirror of the runner: collect rows, severity = max, T0 default when nothing matched."""
    rows = R.evaluate("triage", facts, engine)
    if not rows:
        d = R.defaults("triage")
        return "Critical", ["T0"], {"ambulances": d["ambulances"]}
    sev = max((r["severity"] for r in rows), key=lambda s: SEVERITY_RANK[s])
    return sev, sorted({r["rule_id"] for r in rows}), rows


BASE = {"fire": "no", "trapped": "no", "unresponsive": "no", "casualties": 1, "bus": False, "crash_type": "other",
        "vulnerable": False, "all_walking": "unknown"}


def with_(**kw):
    return {**BASE, **kw}


# ------------------------------------------------------------------ rule tables
@pytest.mark.parametrize("engine", ["zen", "fallback"])
def test_every_triage_rule_fires(engine):
    if engine == "zen" and not R.ZEN_AVAILABLE:
        pytest.skip("zen-engine not installed")
    cases = {
        "T1": with_(fire="yes"), "T2": with_(trapped="yes"), "T3": with_(casualties=5),
        "T4": with_(vulnerable=True, unresponsive="yes"), "T5": with_(crash_type="head_on"),
        "T6": with_(crash_type="rear_end", all_walking="yes", trapped="no"),
    }
    for rid, facts in cases.items():
        _, ids, _ = triage_outcome(facts, engine)
        assert rid in ids, (rid, ids)
    assert "T3" in triage_outcome(with_(bus=True), engine)[1]


def test_unmatched_input_lands_on_t0():
    sev, ids, _ = triage_outcome(with_(crash_type="other"))
    assert (sev, ids) == ("Critical", ["T0"])


def test_every_provisional_escalation_and_need_rule_fires():
    pf = {"human_report": False, "has_machine": True, "voice_silent": False, "has_ais140": False, "has_app_sos": False, "has_phone_crash": False,
          "other_report_nearby": False, "contact_answered": "unknown", "stopped_min": 0, "age_min": 0, "nothing_found": False}
    cases = {
        "P1": {**pf, "voice_silent": True, "has_phone_crash": True},
        "P2": {**pf, "has_ais140": True},
        "P3": {**pf, "has_ais140": True, "contact_answered": "no", "stopped_min": 3},
        "P4": {**pf, "has_app_sos": True},
        "P5": {**pf, "human_report": True},
        "P6": {**pf, "has_ais140": True, "age_min": 10, "nothing_found": True},
    }
    for rid, f in cases.items():
        assert R.evaluate("provisional", f)[0]["rule_id"] == rid, rid
    ef = {"pending_offer_age_min": 0, "best_scene_eta_min": 5, "projected_crash_to_care_min": 30, "air_available": False,
          "unacked_prealert_min": 0, "minutes_since_alarm": 0, "unit_on_scene": False, "has_unit_assigned_or_needed": True}
    esc = {"E1": {"pending_offer_age_min": 1}, "E2": {"best_scene_eta_min": 11}, "E3": {"projected_crash_to_care_min": 61},
           "E4": {"unacked_prealert_min": 3}, "E5": {"minutes_since_alarm": 15}}
    for rid, delta in esc.items():
        assert rid in {r["rule_id"] for r in R.evaluate("escalation", {**ef, **delta})}, rid
    nf = {"severity": "Critical", "unresponsive": "no", "vulnerable": False, "trapped": "no", "major_bleeding": "no", "several_injuries": False,
          "burns": "no", "fracture_suspected": "no", "critical_unconfirmed": False}
    needs = {"H1": {"unresponsive": "yes"}, "H2": {"trapped": "yes"}, "H3": {"burns": "yes"}, "H4": {"fracture_suspected": "yes"}, "H5": {"severity": "Minor"}}
    for rid, delta in needs.items():
        assert rid in {r["rule_id"] for r in R.evaluate("hospital_needs", {**nf, **delta})}, rid


@settings(max_examples=300, deadline=None)
@given(fire=st.sampled_from(TRI), trapped=st.sampled_from(TRI), unresponsive=st.sampled_from(TRI), casualties=st.integers(0, 40),
       bus=st.booleans(), crash=st.sampled_from(["head_on", "rear_end", "rollover", "pedestrian", "side_impact", "other"]),
       vulnerable=st.booleans(), walking=st.sampled_from(TRI))
def test_rule_conflicts_resolve_to_the_highest_severity(fire, trapped, unresponsive, casualties, bus, crash, vulnerable, walking):
    facts = {"fire": fire, "trapped": trapped, "unresponsive": unresponsive, "casualties": casualties, "bus": bus, "crash_type": crash,
             "vulnerable": vulnerable, "all_walking": walking}
    sev, ids, rows = triage_outcome(facts, "fallback")
    if isinstance(rows, list):
        assert SEVERITY_RANK[sev] == max(SEVERITY_RANK[r["severity"]] for r in rows)
    if fire == "yes" or trapped == "yes":
        assert SEVERITY_RANK[sev] >= SEVERITY_RANK["Critical"]  # never downgraded by another matching rule (e.g. T6)
    if casualties >= 5 or bus:
        assert sev == "Mass casualty"
    if R.ZEN_AVAILABLE:
        assert triage_outcome(facts, "zen")[:2] == (sev, ids)


@pytest.mark.skipif(not R.ZEN_AVAILABLE, reason="zen-engine not installed")
def test_zen_and_fallback_agree_on_all_tables():
    ef = {"pending_offer_age_min": 2, "best_scene_eta_min": 14, "projected_crash_to_care_min": 70, "air_available": False,
          "unacked_prealert_min": 4, "minutes_since_alarm": 20, "unit_on_scene": False, "has_unit_assigned_or_needed": True}
    assert R.evaluate("escalation", ef, "zen") == R.evaluate("escalation", ef, "fallback")


# ------------------------------------------------------------------ DIGIPIN + ETA
def test_digipin_published_vectors():
    assert digipin.encode(13.11179621, 80.20264269) == "4T396F42L7"  # India Post repository test vector
    assert digipin.encode(28.622788, 77.213033, hyphens=True) == "39J-49L-L8T4"  # Dak Bhawan
    lat, lon = digipin.decode("4T396F42L7")
    assert abs(lat - 13.11179621) < 1e-3 and abs(lon - 80.20264269) < 1e-3


def test_eta_same_carriageway_30km_is_22_5_min():
    legs = corridor.route_legs((10.0, "pune_bound"), (40.0, "pune_bound"), 80.0)
    assert abs(corridor.legs_minutes(legs) - 22.5) < 0.01


def test_wrong_carriageway_needs_a_detour_via_an_interchange():
    same = corridor.legs_minutes(corridor.route_legs((10.0, "pune_bound"), (40.0, "pune_bound"), 80.0))
    other = corridor.route_legs((10.0, "pune_bound"), (40.0, "mumbai_bound"), 80.0)
    assert corridor.legs_minutes(other) > same + config.INTERCHANGE_TURN_MIN - 1e-6
    assert any(leg.get("cw_to") for leg in other)  # a carriageway change happens at an interchange


def test_chainage_round_trip():
    c = corridor.get_corridor()
    lat, lon = c.latlon_at(33.3, "pune_bound")
    ch, cw, off = c.locate(lat, lon)
    assert abs(ch - 33.3) < 0.2 and cw == "pune_bound"


# ------------------------------------------------------------------ merge M1, provisional
def ev(sim, source, ch, cw, payload=None, method="android_els", acc=50):
    return sim.make_event(source, {"chainage_km": ch, "carriageway": cw}, method=method, accuracy_m=acc, payload=payload or {})


CALL = {"crash_type": "rear_end", "vehicles": ["car"], "casualties_reported": 1, "trapped": "no", "fire": "no", "unresponsive": "no"}


def test_merge_same_carriageway_within_2km_15min():
    sim = CrashSimulator()
    sim.post_event(ev(sim, "call_ticket", 40.0, "pune_bound", CALL))
    sim.now += 5
    d = sim.post_event(ev(sim, "call_ticket", 41.0, "pune_bound", CALL))
    assert len(sim.cases) == 1 and d.merged and "M1" in sim.cases[0].rules_fired


def test_no_merge_other_carriageway_far_apart_or_late():
    for ch, cw, dt in [(40.5, "mumbai_bound", 1), (45.0, "pune_bound", 1), (40.5, "pune_bound", 20)]:
        sim = CrashSimulator()
        sim.post_event(ev(sim, "call_ticket", 40.0, "pune_bound", CALL))
        sim.now += dt
        sim.post_event(ev(sim, "call_ticket", ch, cw, CALL))
        assert len(sim.cases) == 2, (ch, cw, dt)


def test_contradicting_report_does_not_merge_and_flags_possible_duplicate():
    sim = CrashSimulator()
    sim.post_event(ev(sim, "call_ticket", 40.0, "pune_bound", {**CALL, "fire": "yes"}))
    sim.now += 1
    sim.post_event(ev(sim, "call_ticket", 40.5, "pune_bound", {**CALL, "fire": "no", "crash_type": "rollover"}))
    assert len(sim.cases) == 2 and sim.cases[1].possible_duplicate


def test_provisional_p1_phone_crash_silent_dispatches_immediately():
    sim = CrashSimulator()
    sim.post_event(ev(sim, "phone_crash", 50.0, "pune_bound", {"platform": "android", "voice_on_line": False}))
    c = sim.cases[0]
    assert "P1" in c.rules_fired and c.status == "provisional" and c.assigned_units


def test_provisional_p2_p5_transition():
    sim = CrashSimulator()
    sim.post_event(ev(sim, "ais140_panic", 60.0, "pune_bound", {"vehicle_reg": "MH-00-SIM-1", "vehicle_class": "car"}, method="device_gnss", acc=10))
    assert sim.cases[0].status == "provisional" and "P2" in sim.cases[0].rules_fired
    sim.now += 2
    sim.post_event(ev(sim, "call_ticket", 60.2, "pune_bound", CALL))
    assert sim.cases[0].status == "confirmed" and "P5" in sim.cases[0].rules_fired and len(sim.cases) == 1


# ------------------------------------------------------------------ hospitals
def _hospitals():
    return [Hospital(**h) for h in json.loads((config.DATA / "hospitals.json").read_text(encoding="utf-8"))]


def test_hospital_choice_meets_needs_and_is_deterministic():
    hs = _hospitals()
    now = config.SIM_START_MIN
    a = rank_hospitals(50.0, "pune_bound", ["ct_24x7", "neurosurgery_on_call"], hs, now, night=True)
    b = rank_hospitals(50.0, "pune_bound", ["ct_24x7", "neurosurgery_on_call"], hs, now, night=True)
    assert a.chosen is not None and a.chosen.hospital_id == b.chosen.hospital_id
    assert a.chosen.ct_24x7 and a.chosen.neurosurgery_on_call
    assert all(c.hospital.ct_24x7 and c.hospital.neurosurgery_on_call for c in a.capable)


def test_stale_capability_counts_as_unknown():
    hs = _hospitals()
    now = config.SIM_START_MIN
    r = rank_hospitals(50.0, "pune_bound", ["trauma_bay"], hs, now)
    assert r.chosen is not None
    old = [h.model_copy(update={"capability_updated_min": now - (config.CAPABILITY_STALE_H * 60 + 1)}) if h.hospital_id == r.chosen.hospital_id else h for h in hs]
    r2 = rank_hospitals(50.0, "pune_bound", ["trauma_bay"], old, now)
    assert r.chosen.hospital_id in r2.stale and (r2.chosen is None or r2.chosen.hospital_id != r.chosen.hospital_id)


def test_tau_band_prefers_pm_rahat_then_icu_beds():
    hs = _hospitals()
    now = config.SIM_START_MIN
    r = rank_hospitals(50.0, "pune_bound", ["casualty"], hs, now)
    inside = [c for c in r.capable if c.eta_min <= r.capable[0].eta_min + config.TAU_MIN]
    assert r.chosen.hospital_id in {c.hospital.hospital_id for c in inside}
    r0 = rank_hospitals(50.0, "pune_bound", ["casualty"], hs, now, tau_min=0.0)
    assert r0.chosen.hospital_id == r0.capable[0].hospital.hospital_id  # tau = 0: purely nearest


def test_cashless_stable_goes_to_pm_rahat_within_limit():
    hs = _hospitals()
    now = config.SIM_START_MIN
    r = rank_hospitals(50.0, "pune_bound", ["casualty"], hs, now, cashless=True, stable=True)
    if any(c.hospital.pm_rahat_designated for c in r.capable):
        assert r.chosen.pm_rahat_designated


def test_e3_fires_when_projection_exceeds_golden_hour():
    sim = CrashSimulator()
    keep = sim.hospitals[0].hospital_id  # only the far-away Kalamboli hospital stays open
    sim.hospitals = [h if h.hospital_id == keep else h.model_copy(update={"online": False}) for h in sim.hospitals]
    sim.post_event(ev(sim, "call_ticket", 80.0, "mumbai_bound", {**CALL, "trapped": "yes"}))
    c = sim.cases[0]
    assert c.projected_crash_to_care_min > config.GOLDEN_HOUR_MIN and "E3" in c.rules_fired


# ------------------------------------------------------------------ guardrails
def test_toolbox_guardrails():
    sim = CrashSimulator()
    sim.post_event(ev(sim, "call_ticket", 40.0, "pune_bound", {**CALL, "casualties_reported": 2}))
    tb = sim.toolbox
    cid = sim.cases[0].case_id
    assert tb.call("nope", {})["status"] == "error"
    assert tb.call("dispatch_unit", {"unit_id": "XX-9", "case_id": cid})["status"] == "error"
    assert tb.call("dispatch_unit", {"unit_id": "AMB-1", "case_id": "CASE-999"})["status"] == "error"
    assert tb.call("notify_caller", {"case_id": cid, "message": "  "})["status"] == "error"
    assert tb.call("escalate_to_operator", {"case_id": cid, "reason": ""})["status"] == "error"
    busy = next(u for u in sim.units if u.status != "available")
    assert tb.call("dispatch_unit", {"unit_id": busy.unit_id, "case_id": cid})["status"] == "error"


# ------------------------------------------------------------------ determinism + scenarios
def run_scenario(sid, minutes=90):
    sim = CrashSimulator()
    sim.inject(sid)
    for _ in range(minutes):
        sim.tick()
    return sim


def fingerprint(sim):
    return json.dumps({"cases": [c.model_dump() for c in sim.cases], "inv": sim.investigations, "audit": sim.board, "n": sim.notifications}, sort_keys=True, default=str)


@pytest.mark.parametrize("sid", ["S1", "S2", "S3", "S4"])
def test_scenarios_are_deterministic(sid):
    assert fingerprint(run_scenario(sid)) == fingerprint(run_scenario(sid))


def test_scenarios_produce_expected_rules():
    s1 = run_scenario("S1")
    assert len(s1.cases) == 1 and {"M1", "T2", "T5"} <= set(s1.cases[0].rules_fired)
    s2 = run_scenario("S2")
    assert "T3" in s2.cases[0].rules_fired
    s3 = run_scenario("S3")
    assert "P1" in s3.cases[0].rules_fired
    s4 = run_scenario("S4")
    assert s4.cases[0].status == "false_alarm" and "P6" in s4.cases[0].rules_fired
    assert not any(u.status == "transporting" for u in s4.units)


def test_engine_is_pure():
    """decide() does not mutate the state it is given."""
    sim = CrashSimulator()
    sim.post_event(ev(sim, "call_ticket", 40.0, "pune_bound", CALL))
    snap = fingerprint(sim)
    state = sim.state()
    decide(sim.cases[0], state)
    assert fingerprint(sim) == snap


def test_decide_latency_budget():
    sim = CrashSimulator()
    sim.post_event(ev(sim, "call_ticket", 40.0, "pune_bound", {**CALL, "trapped": "yes", "casualties_reported": 3}))
    case, state = sim.cases[0], sim.state()
    times = []
    for _ in range(200):
        t = time.perf_counter()
        decide(case, state)
        times.append((time.perf_counter() - t) * 1000)
    assert statistics.median(times) < 200  # generous; the measured figure is in results/latency.md


# ------------------------------------------------------------------ E2 reserve rule, unknown carriageway, definitive care
def _first_amb_wait(c):
    return min([t.minute - c.first_alarm_min for t in c.timeline if t.kind == "arrival" and t.text.startswith("Ambulance")] or [999.0])


def _two_crashes(reserve):
    old = config.E2_AMBULANCE_RESERVE
    config.E2_AMBULANCE_RESERVE = reserve
    try:
        sim = CrashSimulator()
        trapped = {**CALL, "trapped": "yes", "crash_type": "head_on", "unresponsive": "yes"}
        sim.post_event(ev(sim, "call_ticket", 30.0, "pune_bound", trapped))
        sim.post_event(ev(sim, "call_ticket", 31.0, "mumbai_bound", trapped))
        for _ in range(150):
            sim.tick()
        return sim
    finally:
        config.E2_AMBULANCE_RESERVE = old


def test_two_simultaneous_crashes_e2_reserve_keeps_an_ambulance_for_the_second():
    before, after = _two_crashes(0), _two_crashes(1)
    assert len(before.cases) == len(after.cases) == 2
    assert _first_amb_wait(after.cases[1]) < _first_amb_wait(before.cases[1])  # the second crash no longer waits for the first one's ambulance
    assert after.cases[0].e2_held and any("E2 held: reserve rule" in t.text for t in after.cases[0].timeline)
    assert all(any(u.startswith("AMB") for u in c.assigned_units) for c in after.cases)


def test_e2_second_unit_still_sent_for_mass_casualty():
    sim = CrashSimulator()
    sim.post_event(ev(sim, "call_ticket", 30.0, "pune_bound", {**CALL, "casualties_reported": 8}))
    assert sum(1 for u in sim.cases[0].assigned_units if u.startswith("AMB")) == 2


def test_unknown_carriageway_plans_on_worse_side_and_flags_case():
    sim = CrashSimulator()
    e = sim.make_event("call_ticket", {"chainage_km": 30.0}, method="operator_chainage", accuracy_m=500, payload=dict(CALL))
    assert e.location.carriageway is None
    sim.post_event(e)
    c = sim.cases[0]
    assert c.carriageway_unconfirmed
    step = next(t for t in sim.investigations[-1]["steps"] if t["tool"] == "flag_carriageway")
    etas = step["observation"]["eta_min_by_carriageway"]
    assert c.carriageway == max(etas, key=etas.get)  # the worse side
    # a crew update confirms the location
    sim.post_event(ev(sim, "crew_update", 30.0, "pune_bound", {"unit_id": c.assigned_units[0], "casualties_reported": 1}))
    assert not sim.cases[0].carriageway_unconfirmed


def test_crash_to_care_is_definitive_not_first_hospital(monkeypatch):
    monkeypatch.setattr(config, "E3_MODE", "drafted")  # stabilise-and-transfer path
    sim = CrashSimulator()
    keep = sim.hospitals[0].hospital_id  # only H01 (far from km 80) can treat; the engine stabilises at a nearer hospital first (E3)
    sim.hospitals = [h if h.hospital_id == keep else h.model_copy(update={"trauma_bay": False, "blood_bank": False, "general_surgery": False}) for h in sim.hospitals]
    sim.post_event(ev(sim, "call_ticket", 80.0, "mumbai_bound", {**CALL, "trapped": "yes"}))
    for _ in range(300):
        sim.tick()
    c = sim.cases[0]
    g = c.golden_hour
    assert c.stabilise_and_transfer
    assert g.crash_to_first_hospital is not None and g.crash_to_care is not None
    assert g.crash_to_care >= g.crash_to_first_hospital + config.HOSPITAL_HANDLING_DELAY_MIN  # handling delay plus a second leg


def test_case_does_not_close_with_patients_left_on_scene():
    sim = run_scenario("S1", 150)  # 2 casualties; E2 holds the second ambulance, the "patients remain" dispatch must still move patient 2
    c = sim.cases[0]
    assert c.patients_transported >= c.casualties_reported == 2
    assert any("patients on scene" in t.text for t in c.timeline)


def test_no_e1_race_with_acceptance():
    sim = run_scenario("S1", 60)  # AMB-2 accepts normally; E1 must not fire on it
    assert "E1" not in sim.cases[0].rules_fired


@pytest.mark.parametrize("mode,expect_stabilise", [("drafted", True), ("off", False), ("unstable_only", False)])
def test_e3_modes(mode, expect_stabilise):
    old = config.E3_MODE
    config.E3_MODE = mode
    try:
        sim = CrashSimulator()
        keep = sim.hospitals[0].hospital_id
        sim.hospitals = [h if h.hospital_id == keep else h.model_copy(update={"trauma_bay": False, "blood_bank": False, "general_surgery": False}) for h in sim.hospitals]
        # trapped but responsive: unstable_only must NOT stabilise first
        sim.post_event(ev(sim, "call_ticket", 80.0, "mumbai_bound", {**CALL, "trapped": "yes", "unresponsive": "no"}))
        c = sim.cases[0]
        assert "E3" in c.rules_fired
        assert c.stabilise_and_transfer is expect_stabilise
        if not expect_stabilise:
            assert c.target_hospital == keep  # straight to the only capable hospital
    finally:
        config.E3_MODE = old


def test_e3_unstable_only_stabilises_unstable_patient():
    old = config.E3_MODE
    config.E3_MODE = "unstable_only"
    try:
        sim = CrashSimulator()
        keep = sim.hospitals[0].hospital_id
        sim.hospitals = [h if h.hospital_id == keep else h.model_copy(update={"trauma_bay": False, "blood_bank": False, "general_surgery": False}) for h in sim.hospitals]
        sim.post_event(ev(sim, "call_ticket", 80.0, "mumbai_bound", {**CALL, "trapped": "yes", "unresponsive": "yes"}))
        assert sim.cases[0].stabilise_and_transfer
    finally:
        config.E3_MODE = old


def test_state_108_backup_only_for_mass_casualty():
    sim = CrashSimulator()
    sim.inject("S1")
    for _ in range(60):
        sim.tick()
    assert not any(u.startswith("108-") for c in sim.cases for u in c.assigned_units)
    sim = CrashSimulator()
    sim.inject("S2")
    for _ in range(60):
        sim.tick()
    assert any(u.startswith("108-") for u in sim.cases[0].assigned_units)


def test_walking_wounded_share_a_transport():
    sim = CrashSimulator()
    sim.inject("S2")
    for _ in range(400):
        sim.tick()
    c = sim.cases[0]
    assert c.walking_wounded == 8
    shared = [t for t in c.timeline if "walking wounded (shared transport" in t.text]
    assert shared and c.patients_transported == c.casualties_reported


def test_default_e3_mode_is_unstable_only_and_recorded_in_trace():
    assert config.E3_MODE == "unstable_only"
    sim = CrashSimulator()
    sim.inject("S1")
    for _ in range(5):
        sim.tick()
    assert sim.investigations and all(i["e3_mode"] == "unstable_only" for i in sim.investigations)
    assert "pending clinician review" in sim.investigations[0]["e3_mode_label"]


def test_api_results_and_e3_setting():
    from fastapi.testclient import TestClient
    from src.server import app
    cl = TestClient(app)
    r = cl.get("/api/results").json()
    assert r["compare"] and {"lacks", "meets", "all"} <= {x["group"] for x in r["compare"]}
    assert r["mci"] and r["coverage"]["plus1"]["within_10"] > r["coverage"]["baseline"]["within_10"]
    old = config.E3_MODE
    try:
        assert cl.post("/api/settings", json={"e3_mode": "off"}).json()["settings"]["e3_mode"] == "off"
        assert cl.post("/api/settings", json={"e3_mode": "bogus"}).status_code == 422
    finally:
        config.E3_MODE = old
    assert cl.get("/results.html").status_code == 200 and cl.get("/results/compare_policies.png").status_code == 200


DEMO_SEQUENCE = [("S1", 26), ("S3", 19), ("S4", 11)]  # must match DEMO in web/app.js


def _play_demo(cl):
    out = []
    for sid, ticks in DEMO_SEQUENCE:
        cl.post("/api/reset", json={})
        s = cl.post("/api/inject", json={"scenario_id": sid}).json()
        for _ in range(ticks):
            s = cl.post("/api/tick", json={}).json()
        out.append(json.dumps({"cases": s["cases"], "investigations": s["investigations"], "units": s["units"]}, sort_keys=True))
    return out, s


def test_demo_sequence_is_deterministic_and_shows_its_rules():
    from fastapi.testclient import TestClient
    from src.server import app
    cl = TestClient(app)
    a, last = _play_demo(cl)
    b, _ = _play_demo(cl)
    assert a == b
    s1, s3, s4 = (json.loads(x)["cases"][0] for x in a)
    assert "M1" in s1["rules_fired"] and len(s1["events"]) >= 2  # duplicate call merged
    assert "P1" in s3["rules_fired"]
    assert {"P2", "P3", "P6"} <= set(s4["rules_fired"]) and s4["status"] == "false_alarm"
    assert "SIMULATED INPUT" in last["label"]


def test_demo_sequence_matches_front_end():
    import re
    js = (config.ROOT / "web" / "app.js").read_text(encoding="utf-8")
    found = [(m[0], int(m[1])) for m in re.findall(r"\{id: '(S\d)', ticks: (\d+)", js)]
    assert found == DEMO_SEQUENCE and "S2" not in [x[0] for x in found]


@pytest.mark.parametrize("name", ["corridor", "hospitals", "scenarios", "units"])
def test_data_matches_schema(name):
    jsonschema = pytest.importorskip("jsonschema")
    data = json.loads((config.ROOT / "data" / f"{name}.json").read_text(encoding="utf-8"))
    schema = json.loads((config.ROOT / "docs" / "schemas" / f"{name}.schema.json").read_text(encoding="utf-8"))
    errors = sorted(jsonschema.Draft202012Validator(schema).iter_errors(data), key=lambda e: list(e.absolute_path))
    assert not errors, [f"{list(e.absolute_path)}: {e.message}" for e in errors[:5]]
