"""
decide(): merge -> provisional -> triage -> assets -> hospital -> escalation -> notify.

Deterministic by construction: no wall-clock reads, no randomness, no network and no LLM calls.
Time comes from ``state.now_min`` (the simulation clock). ``decide`` never mutates its inputs; it returns
a Decision holding an updated deep copy of the case, the actions to perform through the Toolbox
(``src/tools.py``) and trace steps in Sentinel's shape ``{"thought","tool","args","observation"}``.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

from .. import config, corridor, digipin
from ..models import SEVERITY_RANK, Action, Case, Decision, Event, LOCATION_PRECEDENCE, TraceStep
from . import rules as R
from .hospital import rank_hospitals
from .state import (SOURCE_TRUST, TRUST_FLAG_BELOW, EngineState, is_human, needs_facts, parse_minute, tri, triage_facts)

ASSET_TYPES = ("ambulance", "patrol", "crane", "fire_service")
ROW_KEY = {"ambulance": "ambulances", "patrol": "patrol", "crane": "crane", "fire_service": "fire_service"}
NEED_ORDER = ["ct_24x7", "neurosurgery_on_call", "trauma_bay", "blood_bank", "general_surgery", "burns_unit", "orthopaedics", "casualty"]


def _step(thought: str, tool: str, args: Optional[dict] = None, obs: Optional[dict] = None) -> TraceStep:
    return TraceStep(thought=thought, tool=tool, args=args or {}, observation=obs if obs is not None else {"status": "success"})


# ---------------------------------------------------------------------------
# readable one-line reasons that name the rule (the "thought" of each trace step)
# ---------------------------------------------------------------------------
def _assets_text(row: Dict[str, Any]) -> str:
    parts = []
    for label, key in (("ambulance", "ambulances"), ("patrol", "patrol"), ("crane", "crane"), ("fire service", "fire_service")):
        n = int(row.get(key, 0) or 0)
        if n:
            parts.append(f"{n} {label}" if n > 1 else label)
    return " and ".join(parts) if parts else "no extra assets"


def _triage_thought(row: Dict[str, Any], case: Case) -> str:
    rid = row["rule_id"]
    why = {
        "T1": "fire = yes", "T2": "trapped = yes", "T4": f"pedestrian/two-wheeler with unresponsive = {case.unresponsive}",
        "T5": "head-on collision", "T6": "rear-end, everyone walking, nobody trapped",
        "T3": ("a bus is involved" if "bus" in case.vehicles and case.casualties_reported < 5 else f"{case.casualties_reported} casualties reported"),
    }.get(rid, "")
    extra = "; 2 hospitals pre-alerted; supervisor alerted" if rid == "T3" else ""
    adds = "ambulance only on request" if row.get("ambulance_if_requested") else f"adds {_assets_text(row)}"
    return f"{rid} fired: {why} -> {row['severity']}; {adds}{extra}"


# ---------------------------------------------------------------------------
# location and facts
# ---------------------------------------------------------------------------
def _event_position(ev: Event) -> Tuple[float, str, float]:
    loc = ev.location
    if loc.method == "operator_chainage" and loc.chainage_km is not None and loc.carriageway:
        return loc.chainage_km, loc.carriageway, 0.0
    if loc.method == "operator_chainage" and loc.chainage_km is not None:
        return loc.chainage_km, "pune_bound", 0.0  # carriageway not stated: nominal value, the case is flagged carriageway_unconfirmed
    return corridor.locate(loc.lat, loc.lon)


def _carriageway_unknown(ev: Event) -> bool:
    return ev.location.method == "operator_chainage" and ev.location.chainage_km is not None and not ev.location.carriageway


def _event_facts(ev: Event) -> Dict[str, Any]:
    p, out = ev.payload, {"source": ev.source}
    if ev.source in ("call_ticket", "crew_update"):
        for k in ("crash_type",):
            if p.get(k):
                out[k] = p[k]
        if p.get("vehicles"):
            out["vehicles"] = list(p["vehicles"]) if isinstance(p["vehicles"], (list, tuple)) else [str(p["vehicles"])]
        if p.get("casualties_reported") is not None:
            out["casualties_reported"] = int(p["casualties_reported"])
        if p.get("walking_wounded") is not None:
            out["walking_wounded"] = int(p["walking_wounded"])
        for k in ("trapped", "fire", "unresponsive", "all_walking", "major_bleeding", "burns", "fracture_suspected", "conscious"):
            if k in p:
                out[k] = tri(p[k])
        for k in ("ambulance_requested", "cashless_requested", "nothing_found"):
            if p.get(k):
                out[k] = True
    elif ev.source == "app_sos":
        out["is_crash"] = p.get("is_crash")
        out["hurt_count"] = p.get("hurt_count")
        if p.get("hurt_count"):
            out["casualties_reported"] = int(p["hurt_count"])
        if "trapped" in p:
            out["trapped"] = tri(p["trapped"])
        if p.get("voice_on_line") is False:
            out["voice_silent"] = True
    elif ev.source == "ais140_panic":
        if p.get("vehicle_class"):
            out["vehicles"] = [p["vehicle_class"]]
        out["stopped"] = float(p.get("speed_kmh", 0) or 0) < 1
    elif ev.source == "phone_crash":
        if p.get("voice_on_line") is False:
            out["voice_silent"] = True
    return out


def _contradicts(case: Case, f: Dict[str, Any]) -> Optional[str]:
    for k in ("crash_type", "fire", "trapped"):
        a, b = getattr(case, k), f.get(k)
        if b and b != "unknown" and a != "unknown" and a != b:
            return f"{k}: case says {a}, report says {b}"
    return None


def _apply_event(case: Case, ev: Event, ch: float, cw: str, snap: float, override: bool) -> None:
    f = _event_facts(ev)
    case.facts_by_event[ev.event_id] = f
    if ev.event_id not in case.events:
        case.events.append(ev.event_id)
        case.sources.append(ev.source)
    em = parse_minute(ev.received_at)
    case.last_event_min = max(case.last_event_min, em)
    if ev.simulated:
        case.simulated = True
    for k in ("trapped", "fire", "all_walking", "major_bleeding", "burns", "fracture_suspected", "conscious"):
        v = f.get(k)
        if v and v != "unknown" and (override or getattr(case, k) == "unknown"):
            setattr(case, k, v)
    v = f.get("unresponsive")
    if v and v != "unknown" and (override or case.unresponsive == "unknown" or case.unresponsive_assumed):
        case.unresponsive, case.unresponsive_assumed = v, False
    if f.get("crash_type") and f["crash_type"] != "unknown" and (override or case.crash_type == "unknown"):
        case.crash_type = f["crash_type"]
    for veh in f.get("vehicles", []):
        if veh not in case.vehicles:
            case.vehicles.append(veh)
    if "casualties_reported" in f:
        case.casualties_reported = f["casualties_reported"] if override else max(case.casualties_reported, f["casualties_reported"])
    if "walking_wounded" in f:
        case.walking_wounded = f["walking_wounded"] if override else max(case.walking_wounded, f["walking_wounded"])
    if f.get("ambulance_requested"):
        case.ambulance_requested = True
    if f.get("cashless_requested"):
        case.cashless_requested = True
    if f.get("nothing_found"):
        case.nothing_found = True
    if f.get("voice_silent"):
        case.voice_silent = True
    if ev.source in ("call_ticket", "crew_update"):
        case.voice_silent = False  # a human is talking
    if f.get("stopped") and case.vehicle_stopped_since_min is None:
        case.vehicle_stopped_since_min = em
    # "the most precise location wins": method precedence, then accuracy
    loc = ev.location
    new_rank = LOCATION_PRECEDENCE.index(loc.method)
    cur_rank = LOCATION_PRECEDENCE.index(case.location_method) if case.location_method in LOCATION_PRECEDENCE else 99
    if len(case.events) == 1 or new_rank < cur_rank or (new_rank == cur_rank and loc.accuracy_m < case.accuracy_m):
        case.chainage_km, case.carriageway, case.location_method, case.accuracy_m = ch, cw, loc.method, loc.accuracy_m
        case.carriageway_unconfirmed = _carriageway_unknown(ev)
        if loc.method == "operator_chainage" and loc.chainage_km is not None:
            case.lat, case.lon = corridor.get_corridor().latlon_at(ch, cw)
        else:
            case.lat, case.lon = loc.lat, loc.lon
        try:
            case.digipin = digipin.encode(case.lat, case.lon)
        except ValueError:
            case.digipin = ""
    trust = SOURCE_TRUST.get(ev.source, 0.5)
    case.reporter_trust = max(case.reporter_trust if len(case.events) > 1 else 0.0, trust)


# ---------------------------------------------------------------------------
# merge (M1)
# ---------------------------------------------------------------------------
def _find_merge(ev: Event, ch: float, cw: str, state: EngineState) -> Tuple[Optional[Case], Optional[Case], str]:
    """Returns (case to merge into, contradicting nearby case, note)."""
    em, f = parse_minute(ev.received_at), _event_facts(ev)
    near: List[Tuple[float, Case]] = []
    for c in state.cases:
        if c.status in ("false_alarm", "closed"):
            continue
        if c.carriageway == cw and abs(c.chainage_km - ch) <= config.MERGE_RADIUS_KM and abs(em - c.last_event_min) <= config.MERGE_WINDOW_MIN:
            near.append((abs(c.chainage_km - ch), c))
    near.sort(key=lambda x: (x[0], x[1].case_id))
    contradicted: Optional[Case] = None
    note = ""
    for dist, c in near:
        why = _contradicts(c, f)
        if why:
            contradicted, note = contradicted or c, why
            continue
        return c, None, f"{dist:.1f} km, {abs(em - c.last_event_min):.0f} min from {c.case_id}, same carriageway, no contradicting facts"
    return None, contradicted, note


def ingest(ev: Event, state: EngineState) -> Tuple[Case, str, List[TraceStep]]:
    ch, cw, snap = _event_position(ev)
    trace: List[TraceStep] = []
    if ev.source == "crew_update":
        u = state.unit(ev.payload.get("unit_id", ""))
        cid = u.case_id if u else None
        tgt = state.case(cid) if cid else None
        if tgt is not None:
            c = tgt.model_copy(deep=True)
            _apply_event(c, ev, c.chainage_km, c.carriageway, snap, override=True)
            c.carriageway_unconfirmed = False  # the crew is on the road at the scene: the carriageway is now known
            c.add_timeline(parse_minute(ev.received_at), "event", f"crew update from {ev.payload.get('unit_id')}: facts corrected on scene")
            trace.append(_step(f"crew update from {ev.payload.get('unit_id')} joins {c.case_id}; scene facts override earlier reports and triage re-runs",
                               "merge_case", {"event_id": ev.event_id, "case_id": c.case_id}, {"status": "success", "result": "crew_link"}))
            return c, "crew", trace
    match, contradicted, note = _find_merge(ev, ch, cw, state)
    if match is not None:
        c = match.model_copy(deep=True)
        c.add_rule("M1")
        _apply_event(c, ev, ch, cw, snap, override=False)
        c.add_timeline(parse_minute(ev.received_at), "event", f"{ev.source} merged into the case ({note})", "M1")
        trace.append(_step(f"M1 fired: {ev.source} {ev.event_id} joins {c.case_id} ({note})", "merge_case",
                           {"event_id": ev.event_id, "case_id": c.case_id}, {"status": "success", "result": "merged", "rule_id": "M1"}))
        return c, "merged", trace
    n = len(state.cases) + 1
    em = parse_minute(ev.received_at)
    c = Case(case_id=f"CASE-{n:03d}", first_alarm_min=em, first_alarm_at=config.sim_time(em).isoformat(), last_event_min=em)
    c.add_rule("M1") if contradicted else None
    if contradicted is not None:
        c.possible_duplicate = True
    _apply_event(c, ev, ch, cw, snap, override=False)
    c.add_timeline(em, "event", f"first alarm: {ev.source} at km {ch:.1f} {cw.replace('_', ' ')} ({ev.location.method}, +/-{ev.location.accuracy_m:.0f} m)")
    if contradicted is not None:
        c.add_timeline(em, "note", f"possible duplicate of {contradicted.case_id}: close in space and time but contradicts it ({note})", "M1")
        trace.append(_step(f"M1 checked: {ev.event_id} is close to {contradicted.case_id} but contradicts it ({note}); new case opened and flagged possible_duplicate",
                           "merge_case", {"event_id": ev.event_id}, {"status": "success", "result": "possible_duplicate", "rule_id": "M1"}))
    else:
        trace.append(_step(f"M1 checked: no open case within {config.MERGE_RADIUS_KM:.0f} km / {config.MERGE_WINDOW_MIN:.0f} min on this carriageway; new case {c.case_id}",
                           "merge_case", {"event_id": ev.event_id}, {"status": "success", "result": "new_case"}))
    return c, "new", trace


# ---------------------------------------------------------------------------
# decide
# ---------------------------------------------------------------------------
def _e3_allows_stabilise(case: Case) -> bool:
    """E3 mode switch (config.E3_MODE). unstable_only is an ASSUMED rule pending clinician review."""
    mode = config.E3_MODE
    if mode == "off":
        return False
    if mode == "unstable_only":
        return case.unresponsive == "yes" and (case.major_bleeding == "yes" or case.trapped == "yes")
    return True


def _eta_to_scene(u, case: Case, night: bool) -> float:
    extra = getattr(u, "activation_delay_min", 0.0) if getattr(u, "backup_108", False) and u.status == "available" else 0.0
    return corridor.unit_eta_to_scene(u, case.chainage_km, case.carriageway, night) + extra


def _may_use(u, case: Case) -> bool:
    """State 108 back-up ambulances (ASSUMED) can only be called by a T3 mass casualty."""
    return not getattr(u, "backup_108", False) or case.severity == "Mass casualty"


def trips_left(case: Case) -> int:
    """Ambulance trips still needed: one per stretcher patient, walking wounded share a trip (ASSUMED capacity)."""
    w = case.walking_left()
    cap = config.WALKING_WOUNDED_PER_TRIP if config.SHARE_WALKING_TRANSPORT else 1
    return case.stretcher_left() + (-(-w // cap) if w else 0)


def _best_free_units(state: EngineState, case: Case, utype: str, n: int, exclude: set) -> List[Tuple[float, Any]]:
    cands = [(_eta_to_scene(u, case, state.night), u) for u in state.units
             if u.type == utype and u.status in ("available", "returning") and u.case_id is None
             and u.unit_id not in exclude and u.unit_id not in case.declined_units and _may_use(u, case)]
    cands.sort(key=lambda x: (x[0], x[1].unit_id))
    return cands[:n]


def _unit_count(state: EngineState, case: Case, utype: str) -> int:
    return sum(1 for uid in case.assigned_units if (state.unit(uid) and state.unit(uid).type == utype))


def decide(case: Optional[Case], state: EngineState, event: Optional[Event] = None) -> Decision:
    trace: List[TraceStep] = []
    actions: List[Action] = []
    fired_now: List[str] = []
    now = state.now_min
    kind = "tick"

    if event is not None:
        c, kind, mt = ingest(event, state)
        trace += mt
        if kind in ("merged", "crew"):
            fired_now += ["M1"] if kind == "merged" else []
    elif case is not None:
        c = case.model_copy(deep=True)
    else:
        raise ValueError("decide needs a case or an event")

    if c.status in ("false_alarm", "closed"):
        return Decision(case=c, trace=trace, new_case=(kind == "new"), merged=(kind == "merged"))

    if c.carriageway_unconfirmed and kind != "tick" and c.transport_start_min is None:
        # carriageway not stated: compute the best free ambulance ETA for BOTH sides and plan on the worse one (worst-case-safe)
        etas = {}
        for cw_ in corridor.DIR:
            free = [corridor.unit_eta_to_scene(u, c.chainage_km, cw_, state.night) + (u.activation_delay_min if getattr(u, "backup_108", False) and u.status == "available" else 0.0)
                    for u in state.units if u.type == "ambulance" and u.status in ("available", "returning") and u.case_id is None and _may_use(u, c)]
            etas[cw_] = min(free) if free else 999.0
        worse = max(sorted(etas), key=lambda k: etas[k])
        c.carriageway = worse
        c.lat, c.lon = corridor.get_corridor().latlon_at(c.chainage_km, worse)
        msg = (f"carriageway not stated: best ambulance ETA is {etas['pune_bound']:.1f} min if Pune-bound and {etas['mumbai_bound']:.1f} min if Mumbai-bound; "
               f"planning on the worse side ({worse.replace('_', ' ')}); case flagged carriageway_unconfirmed until the crew or a GNSS fix confirms it")
        c.add_timeline(now, "note", msg)
        trace.append(_step(msg, "flag_carriageway", {"case_id": c.case_id}, {"status": "success", "eta_min_by_carriageway": {k: round(v, 1) for k, v in etas.items()}, "planned_on": worse, "flag": "carriageway_unconfirmed"}))

    def note_rule(rid: str) -> bool:
        """True the first time a rule fires for this case (so the trace records changes, not every minute)."""
        first = rid not in c.rules_fired
        c.add_rule(rid)
        if first:
            fired_now.append(rid)
        return first

    if c.possible_duplicate:
        note_rule("M1")

    # reporter trust: only flags, never blocks a dispatch
    c.trust_flag = c.reporter_trust < TRUST_FLAG_BELOW and len(c.events) == 1
    if c.trust_flag and kind != "tick":
        trace.append(_step(f"low reporter trust ({c.reporter_trust:.2f}) flags the case for the operator; it does not block any dispatch",
                           "flag_trust", {"case_id": c.case_id}, {"status": "success", "reporter_trust": c.reporter_trust}))

    # ---- provisional (P1-P6) -------------------------------------------------
    nearby_other = any(o.case_id != c.case_id and o.status in ("provisional", "confirmed") and o.carriageway == c.carriageway
                       and abs(o.chainage_km - c.chainage_km) <= config.P2_RADIUS_KM and abs(o.last_event_min - c.last_event_min) <= config.P2_WINDOW_MIN
                       for o in state.cases)
    human = is_human(c)
    pf = {
        "human_report": human, "has_machine": any(s in ("ais140_panic", "phone_crash", "app_sos") for s in c.sources),
        "voice_silent": c.voice_silent, "has_ais140": "ais140_panic" in c.sources, "has_app_sos": "app_sos" in c.sources,
        "has_phone_crash": "phone_crash" in c.sources, "other_report_nearby": nearby_other or len(c.events) > 1,
        "contact_answered": c.contact_answered, "stopped_min": (now - c.vehicle_stopped_since_min) if c.vehicle_stopped_since_min is not None else 0,
        "age_min": now - c.first_alarm_min, "nothing_found": c.nothing_found,
    }
    prow = (R.evaluate("provisional", pf) or [None])[0]
    dispatch_mode = "by_triage"
    if prow:
        rid = prow["rule_id"]
        dispatch_mode = prow.get("dispatch", "by_triage")
        new_status = prow["status"]
        if prow.get("assume_unresponsive") and c.unresponsive == "unknown":
            c.unresponsive, c.unresponsive_assumed = "yes", True
        if note_rule(rid):
            c.add_timeline(now, "rule", f"{rid}: {prow.get('note', '')}", rid)
            trace.append(_step(f"{rid} fired: {prow.get('note', '')} -> {new_status}" + (f"; dispatch {dispatch_mode}" if dispatch_mode not in ("by_triage",) else ""),
                               "evaluate_rules", {"table": "provisional", "facts": pf},
                               {"status": "success", "backend": R.active_engine(), "results": [{"rule_id": rid, "text": prow.get("note", "")}]}))
        if rid in ("P2", "P4") and c.contact_call_due_min is None:
            c.contact_call_due_min = now + float(prow.get("operator_call_within_min", 1))
    else:
        new_status = "confirmed" if human else "provisional"
        dispatch_mode = "by_triage" if human else "hold"
    if c.status == "confirmed" and new_status == "provisional":
        new_status = "confirmed"  # never step back
    if new_status != c.status:
        c.add_timeline(now, "status", f"status {c.status} -> {new_status}", prow["rule_id"] if prow else None)
        c.status = new_status  # type: ignore[assignment]
    if c.status == "false_alarm":
        c.closed_min = now
        c.add_timeline(now, "status", "false alarm: reason recorded: unconfirmed for 10 min and the unit found nothing at the location", "P6")
        return Decision(case=c, actions=[Action(tool="escalate_to_operator", args={"case_id": c.case_id, "reason": "P6 false alarm: stand down units"}, rule="P6")],
                        trace=trace, rules_fired=fired_now, new_case=(kind == "new"), merged=(kind == "merged"))

    # ---- triage (T0-T6) -------------------------------------------------------
    rows = R.evaluate("triage", triage_facts(c))
    if rows:
        required: Dict[str, int] = {t: max([int(r.get(ROW_KEY[t], 0) or 0) for r in rows]) for t in ASSET_TYPES}
        sev = max((r["severity"] for r in rows), key=lambda s: SEVERITY_RANK[s])
        prealert_n = max([int(r.get("prealert_hospitals", 0) or 0) for r in rows])
        supervisor = any(r.get("supervisor") for r in rows)
        if any(r.get("ambulance_if_requested") for r in rows) and c.ambulance_requested:
            required["ambulance"] = max(required["ambulance"], 1)
        c.critical_unconfirmed = False
        seen = set()
        for r in rows:
            if r["rule_id"] in seen:
                continue
            seen.add(r["rule_id"])
            if note_rule(r["rule_id"]):
                c.add_timeline(now, "rule", _triage_thought(r, c), r["rule_id"])
                trace.append(_step(_triage_thought(r, c), "rule_fired", {"table": "triage", "rule_id": r["rule_id"]}, {"status": "success", "row": r}))
    else:
        d = R.defaults("triage") or {}
        required = {t: 0 for t in ASSET_TYPES}
        required["ambulance"] = int(d.get("ambulances", 1))
        sev, prealert_n, supervisor = d.get("severity", "Critical"), 0, False
        c.critical_unconfirmed = True
        if note_rule("T0"):
            msg = "T0 fired: no triage rule matched -> Critical until confirmed (safe default); adds ambulance"
            c.add_timeline(now, "rule", msg, "T0")
            trace.append(_step(msg, "rule_fired", {"table": "triage", "rule_id": "T0"}, {"status": "success", "row": d}))
    c.severity = sev  # type: ignore[assignment]
    c.assets_required = dict(required)

    # provisional gating of what is dispatched
    if dispatch_mode == "hold":
        plan_req = {t: 0 for t in ASSET_TYPES}
    elif dispatch_mode == "patrol_first":
        plan_req = {t: 0 for t in ASSET_TYPES}
        plan_req["patrol"] = 1
        c.patrol_sent_p3 = True
    elif dispatch_mode == "immediate":
        plan_req = dict(required)
        plan_req["ambulance"] = max(plan_req["ambulance"], 1)
    else:
        plan_req = dict(required)

    # ---- assets: dispatch what is missing ------------------------------------------
    new_units: List[Tuple[float, Any, str]] = []
    exclude = set(c.assigned_units)
    why_by_type = {"ambulance": None, "patrol": None, "crane": "T2", "fire_service": "T1"}
    for utype in ASSET_TYPES:
        missing = plan_req[utype] - _unit_count(state, c, utype)
        if missing <= 0:
            continue
        picks = _best_free_units(state, c, utype, missing, exclude)
        for eta, u in picks:
            exclude.add(u.unit_id)
            rule = ("P1" if dispatch_mode == "immediate" else "P3" if dispatch_mode == "patrol_first" else why_by_type[utype]
                    or next((r["rule_id"] for r in (rows or []) if int(r.get(ROW_KEY[utype], 0) or 0) > 0), "T0"))
            new_units.append((eta, u, rule))
        if len(picks) < missing:
            trace.append(_step(f"no {utype.replace('_', ' ')} available for {c.case_id} ({len(picks)} of {missing} found); the operator is told",
                               "escalate_to_operator", {"case_id": c.case_id}, {"status": "success", "note": "unit shortage"}))
            actions.append(Action(tool="escalate_to_operator", args={"case_id": c.case_id, "reason": f"unit shortage: {missing - len(picks)} {utype} not available"}))
    for eta, u, rule in sorted(new_units, key=lambda x: (x[0], x[1].unit_id)):
        actions.append(Action(tool="dispatch_unit", args={"unit_id": u.unit_id, "case_id": c.case_id, "eta_min": round(eta, 1)}, rule=rule))
        c.assigned_units.append(u.unit_id)
        c.dispatch_offered[u.unit_id] = now
        c.add_timeline(now, "dispatch", f"dispatch {u.name}: ETA {eta:.1f} min", rule)
        trace.append(_step(f"{rule} -> dispatch {u.name} (nearest free {u.type.replace('_', ' ')} by ETA: {eta:.1f} min)", "evaluate_rules",
                           {"table": "assets", "unit": u.unit_id}, {"status": "success", "backend": "python", "results": [{"rule_id": rule, "text": f"{u.unit_id} ETA {eta:.1f} min"}]}))
        if c.dispatch_min is None:
            c.dispatch_min = now
            c.golden_hour.crash_to_dispatch = round(now - c.first_alarm_min, 1)
    # patients still on scene: every reported casualty needs a ride. When all of the case's ambulances have left with patients
    # (or none is left on the way), send the nearest free ambulance again (a returning unit included).
    if c.scene_arrival_min is not None and dispatch_mode in ("by_triage", "immediate") and plan_req.get("ambulance", 0) > 0:
        active_amb = [uid for uid in c.assigned_units if state.unit(uid) and state.unit(uid).type == "ambulance"
                      and state.unit(uid).case_id == c.case_id and state.unit(uid).status in ("dispatched", "on_scene")]
        waiting = trips_left(c) - len(active_amb) - sum(1 for _, u, _ in new_units if u.type == "ambulance")
        if waiting > 0:
            busy_here = {uid for uid in c.assigned_units if state.unit(uid) and state.unit(uid).case_id == c.case_id}
            cands = sorted(((_eta_to_scene(u, c, state.night), u) for u in state.units
                            if u.type == "ambulance" and u.status in ("available", "returning") and u.case_id is None
                            and u.unit_id not in busy_here and u.unit_id not in c.declined_units and _may_use(u, c)), key=lambda x: (x[0], x[1].unit_id))
            if cands:
                eta, u = cands[0]
                rule = next((r for r in c.rules_fired if r.startswith("T")), "T0")
                actions.append(Action(tool="dispatch_unit", args={"unit_id": u.unit_id, "case_id": c.case_id, "eta_min": round(eta, 1)}, rule=rule))
                if u.unit_id not in c.assigned_units:
                    c.assigned_units.append(u.unit_id)
                c.dispatch_offered[u.unit_id] = now
                c.unit_accepted.pop(u.unit_id, None)  # a new offer must be accepted again (E1)
                msg = (f"{waiting} ambulance trip(s) still needed for patients on scene -> dispatch {u.name}"
                       + (" (state 108 back-up, ASSUMED, called by T3)" if getattr(u, "backup_108", False) else " again") + f" (ETA {eta:.1f} min)")
                c.add_timeline(now, "dispatch", msg, rule)
                trace.append(_step(msg, "evaluate_rules", {"table": "assets", "unit": u.unit_id},
                                   {"status": "success", "backend": "python", "results": [{"rule_id": rule, "text": "patients remain on scene"}]}))

    if supervisor and not c.supervisor_alerted:
        c.supervisor_alerted = True
        actions.append(Action(tool="escalate_to_operator", args={"case_id": c.case_id, "reason": "T3 mass casualty: supervisor alert"}, rule="T3"))

    # ---- hospital needs and choice -----------------------------------------------
    need_rows = R.evaluate("hospital_needs", needs_facts(c))
    needs: List[str] = []
    for r in need_rows:
        for k in NEED_ORDER:
            if r.get(k) and k not in needs:
                needs.append(k)
        if note_rule(r["rule_id"]):
            c.add_timeline(now, "rule", f"{r['rule_id']}: hospital must have {', '.join(k for k in NEED_ORDER if r.get(k))}", r["rule_id"])
    needs.sort(key=NEED_ORDER.index)
    if needs != c.needs:
        trace.append(_step("hospital need " + "/".join(sorted({r['rule_id'] for r in need_rows})) + ": " + ", ".join(needs),
                           "evaluate_rules", {"table": "hospital_needs"},
                           {"status": "success", "backend": R.active_engine(), "results": [{"rule_id": r["rule_id"], "text": ", ".join(k for k in NEED_ORDER if r.get(k))} for r in need_rows]}))
        c.needs = needs

    amb_units = [state.unit(uid) for uid in c.assigned_units if state.unit(uid) and state.unit(uid).type == "ambulance"]
    amb_etas = [0.0 if c.scene_arrival_min is not None else _eta_to_scene(u, c, state.night) for u in amb_units]
    planned_amb = [e for e, u, _ in new_units if u.type == "ambulance"]
    best_amb_eta = min(amb_etas + planned_amb) if (amb_etas or planned_amb) else None
    ranking = None
    ground_projection = None
    if c.transport_start_min is None and (amb_units or planned_amb) and dispatch_mode in ("by_triage", "immediate"):
        stable = c.conscious == "yes" and c.unresponsive == "no" and c.trapped != "yes"
        scene_part = (best_amb_eta or 0.0) + config.LOAD_MIN if c.scene_arrival_min is None else config.LOAD_MIN
        base = (now - c.first_alarm_min) + scene_part
        ranking = rank_hospitals(c.chainage_km, c.carriageway, c.needs, state.hospitals, now, state.night, state.tau_min,
                                 c.cashless_requested, stable, base)
        ground_projection = base + (ranking.chosen_eta if ranking.chosen_eta is not None else 999.0)
        c.projected_crash_to_care_min = round(ground_projection, 1)

    # ---- escalation facts -------------------------------------------------------
    pending = [now - c.dispatch_offered[uid] for uid in c.assigned_units if uid not in c.unit_accepted and uid in c.dispatch_offered
               and (state.unit(uid) and state.unit(uid).status in ("dispatched",) or any(uid == nu.unit_id for _, nu, _ in new_units))]
    unacked = [now - t for h, t in c.prealert_at.items() if h not in c.hospital_acked]
    esc_facts = {
        "pending_offer_age_min": max(pending) if pending else -1,
        "best_scene_eta_min": best_amb_eta if (best_amb_eta is not None and c.scene_arrival_min is None) else -1,
        "projected_crash_to_care_min": ground_projection if ground_projection is not None else -1,
        "air_available": state.air_available,
        "unacked_prealert_min": max(unacked) if unacked else -1,
        "minutes_since_alarm": now - c.first_alarm_min,
        "unit_on_scene": c.scene_arrival_min is not None,
        "has_unit_assigned_or_needed": bool(c.assigned_units) or dispatch_mode in ("by_triage", "immediate"),
    }
    erows = R.evaluate("escalation", esc_facts)
    e3_row = next((r for r in erows if r["rule_id"] == "E3"), None)
    e3_stabilise = bool(e3_row and e3_row["action"] == "stabilise_and_transfer" and _e3_allows_stabilise(c))

    # ---- hospital selection (after E3 is known) -----------------------------------
    if ranking is not None:
        targets: List[Any] = []
        why = ranking.reason
        if e3_stabilise and ranking.nearest_any is not None:
            targets = [ranking.nearest_any.hospital]
            transfer = ranking.chosen.name if ranking.chosen else "a capable hospital (to be found)"
            why = f"E3: projected crash-to-care {ground_projection:.0f} min exceeds {config.E3_HOSPITAL_ETA_MIN:.0f}; stabilise at {ranking.nearest_any.hospital.name} then transfer to {transfer}"
            c.stabilise_and_transfer = True
        elif ranking.chosen is not None:
            n_alert = max(1, prealert_n)
            targets = [cand.hospital for cand in ranking.ordered[:n_alert]]
        if targets:
            primary = targets[0]
            if primary.hospital_id != c.target_hospital:
                actions.append(Action(tool="select_hospital", args={"case_id": c.case_id, "hospital_id": primary.hospital_id, "e3": e3_stabilise,
                                                                     "eta_min": round(ranking.chosen_eta if (ranking.chosen and not c.stabilise_and_transfer) else ranking.nearest_any.eta_min, 1)},
                                      rule="E3" if c.stabilise_and_transfer else (need_rows[0]["rule_id"] if need_rows else None)))
                c.add_timeline(now, "hospital", f"target hospital: {primary.name}. {why}", "E3" if c.stabilise_and_transfer else None)
                trace.append(_step(f"hospital choice: {primary.name} ({why})", "evaluate_rules",
                                   {"table": "hospital_ranking", "needs": c.needs, "tau_min": state.tau_min},
                                   {"status": "success", "backend": "python", "ranking": ranking.summary(),
                                    "results": [{"rule_id": r["rule_id"], "text": "need"} for r in need_rows[:1]] or [{"rule_id": "H2", "text": "default"}]}))
                c.target_hospital = primary.hospital_id
                c.target_eta_min = round(ranking.nearest_any.eta_min if c.stabilise_and_transfer else ranking.chosen_eta, 1)
            for h in targets:
                if h.hospital_id not in c.prealerted_hospitals:
                    c.prealerted_hospitals.append(h.hospital_id)
                    c.prealert_at[h.hospital_id] = now
                    actions.append(Action(tool="prealert_hospital", args={"case_id": c.case_id, "hospital_id": h.hospital_id,
                                                                          "profile": f"{c.severity}: {c.crash_type.replace('_', ' ')}, needs {', '.join(c.needs) or 'casualty'}"}))
        elif ranking.chosen is None and ranking.nearest_any is None:
            trace.append(_step("no hospital available at all; the operator is told", "escalate_to_operator", {"case_id": c.case_id}, {"status": "success"}))

    # ---- escalation actions -----------------------------------------------------------
    for r in erows:
        rid, act = r["rule_id"], r["action"]
        if act == "offer_next_unit":
            for uid in [u for u in list(c.assigned_units) if u not in c.unit_accepted and u in c.dispatch_offered and now - c.dispatch_offered[u] >= config.E1_ACCEPT_MIN
                        and state.unit(u) and state.unit(u).status == "dispatched"]:
                old = state.unit(uid)
                nxt = _best_free_units(state, c, old.type, 1, set(c.assigned_units) | {uid} | set(c.declined_units))
                c.declined_units.append(uid)
                c.assigned_units.remove(uid)
                note_rule("E1")
                if nxt:
                    eta, nu = nxt[0]
                    actions.append(Action(tool="dispatch_unit", args={"unit_id": nu.unit_id, "case_id": c.case_id, "eta_min": round(eta, 1), "replaces": uid}, rule="E1"))
                    c.assigned_units.append(nu.unit_id)
                    c.dispatch_offered[nu.unit_id] = now
                    msg = f"E1 fired: {old.name} did not accept within {config.E1_ACCEPT_MIN:.0f} min -> offered to {nu.name} (ETA {eta:.1f} min)"
                else:
                    actions.append(Action(tool="escalate_to_operator", args={"case_id": c.case_id, "reason": f"E1: {old.name} did not accept and no replacement is free"}, rule="E1"))
                    msg = f"E1 fired: {old.name} did not accept within {config.E1_ACCEPT_MIN:.0f} min and no replacement is free; operator alerted"
                actions.append(Action(tool="release_unit", args={"unit_id": uid, "case_id": c.case_id}, rule="E1"))
                c.add_timeline(now, "rule", msg, "E1")
                trace.append(_step(msg, "rule_fired", {"table": "escalation", "rule_id": "E1"}, {"status": "success", "row": r}))
        elif act == "alert_volunteers_and_second_unit":
            if not c.volunteers_alerted:
                c.volunteers_alerted = True
                note_rule("E2")
                msg = f"E2 fired: best ambulance ETA {best_amb_eta:.1f} min exceeds {config.E2_SCENE_ETA_MIN:.0f} min -> alert volunteers ahead of the scene"
                actions.append(Action(tool="alert_volunteers", args={"case_id": c.case_id, "chainage_km": c.chainage_km, "carriageway": c.carriageway, "radius_km": 5}, rule="E2"))
                second = _best_free_units(state, c, "ambulance", 1, set(c.assigned_units) | set(c.declined_units)) if not c.second_unit_sent else []
                free_amb = sum(1 for u in state.units if u.type == "ambulance" and u.status == "available" and u.unit_id not in c.assigned_units and not getattr(u, "backup_108", False)
                               and not any(a.tool == "dispatch_unit" and a.args.get("unit_id") == u.unit_id for a in actions))
                held = bool(second) and c.severity != "Mass casualty" and free_amb - 1 < config.E2_AMBULANCE_RESERVE
                if held:
                    c.e2_held = True
                    msg += f"; E2 held: reserve rule (only {free_amb} free ambulance(s) on the corridor and {config.E2_AMBULANCE_RESERVE} must stay free for other crashes; not a mass casualty)"
                    second = []
                elif second:
                    eta, su = second[0]
                    c.second_unit_sent = True
                    c.assigned_units.append(su.unit_id)
                    c.dispatch_offered[su.unit_id] = now
                    actions.append(Action(tool="dispatch_unit", args={"unit_id": su.unit_id, "case_id": c.case_id, "eta_min": round(eta, 1)}, rule="E2"))
                    msg += f"; second ambulance {su.name} (ETA {eta:.1f} min)"
                elif not held:
                    msg += "; no second ambulance is free"
                c.add_timeline(now, "rule", msg, "E2")
                trace.append(_step(msg, "rule_fired", {"table": "escalation", "rule_id": "E2"}, {"status": "success", "row": r}))
        elif act in ("request_air", "stabilise_and_transfer"):
            if not c.air_requested and act == "request_air":
                c.air_requested = True
                note_rule("E3")
                actions.append(Action(tool="escalate_to_operator", args={"case_id": c.case_id, "reason": "E3: ground ETA to a capable hospital exceeds 60 min; air ambulance requested"}, rule="E3"))
                msg = f"E3 fired: projected crash-to-care {ground_projection:.0f} min > {config.E3_HOSPITAL_ETA_MIN:.0f}; air ambulance requested"
                c.add_timeline(now, "rule", msg, "E3")
                trace.append(_step(msg, "rule_fired", {"table": "escalation", "rule_id": "E3"}, {"status": "success", "row": r}))
            elif act == "stabilise_and_transfer" and note_rule("E3"):
                if e3_stabilise:
                    msg = (f"E3 fired (E3 mode {config.E3_MODE}): projected crash-to-care {ground_projection:.0f} min > {config.E3_HOSPITAL_ETA_MIN:.0f}, no air ambulance -> stabilise at the nearest hospital, plan a transfer"
                           + (" (patient unstable: unresponsive and bleeding/trapped; E3 mode unstable_only, ASSUMED)" if config.E3_MODE == "unstable_only" else ""))
                else:
                    msg = (f"E3 flagged: projected crash-to-care {ground_projection:.0f} min > {config.E3_HOSPITAL_ETA_MIN:.0f}, no air ambulance; E3 mode {config.E3_MODE}: "
                           + ("patient not unstable, " if config.E3_MODE == "unstable_only" else "") + "go direct to the nearest capable hospital")
                c.add_timeline(now, "rule", msg, "E3")
                trace.append(_step(msg, "rule_fired", {"table": "escalation", "rule_id": "E3"}, {"status": "success", "row": r}))
        elif act == "operator_calls_hospital":
            for h, t in sorted(c.prealert_at.items()):
                if h not in c.hospital_acked and now - t >= config.E4_HOSPITAL_ACK_MIN and h not in c.ack_escalated:
                    c.ack_escalated.append(h)
                    note_rule("E4")
                    hosp = state.hospital(h)
                    msg = f"E4 fired: {hosp.name if hosp else h} has not acknowledged the pre-alert for {now - t:.0f} min -> operator calls the hospital"
                    actions.append(Action(tool="escalate_to_operator", args={"case_id": c.case_id, "reason": msg}, rule="E4"))
                    c.add_timeline(now, "rule", msg, "E4")
                    trace.append(_step(msg, "rule_fired", {"table": "escalation", "rule_id": "E4"}, {"status": "success", "row": r}))
        elif act == "supervisor_alert":
            if not c.supervisor_alerted:
                c.supervisor_alerted = True
                note_rule("E5")
                msg = f"E5 fired: {now - c.first_alarm_min:.0f} min since the first alarm and no unit on scene -> supervisor alert"
                actions.append(Action(tool="escalate_to_operator", args={"case_id": c.case_id, "reason": msg}, rule="E5"))
                c.add_timeline(now, "rule", msg, "E5")
                trace.append(_step(msg, "rule_fired", {"table": "escalation", "rule_id": "E5"}, {"status": "success", "row": r}))

    # ---- notify -----------------------------------------------------------------------------
    if actions and any(a.tool == "dispatch_unit" for a in actions) and not c.caller_notified and any(s in c.sources for s in ("call_ticket", "app_sos", "phone_crash")):
        c.caller_notified = True
        eta = min([a.args["eta_min"] for a in actions if a.tool == "dispatch_unit"])
        actions.append(Action(tool="notify_caller", args={"case_id": c.case_id, "message": f"Help is on the way, first unit ETA about {eta:.0f} min. Stay safe, keep clear of the carriageway."}))
    if c.severity != "Minor" and not c.corridor_requested and any(a.tool == "dispatch_unit" for a in actions):
        c.corridor_requested = True
        actions.append(Action(tool="request_corridor", args={"case_id": c.case_id, "chainage_km": c.chainage_km, "carriageway": c.carriageway}))

    c.rules_fired = list(dict.fromkeys(c.rules_fired))
    return Decision(case=c, actions=actions, trace=trace, rules_fired=fired_now, new_case=(kind == "new"), merged=(kind == "merged"))

