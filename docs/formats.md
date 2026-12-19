# Shared formats

These are the contracts between the data files, the engine and the front end. Pydantic models in
`src/models.py` are the source of truth; JSON Schemas for the data files are in `docs/schemas/`.
Anything marked **proposed** is a field we added beyond the original brief because a decision
table needs it. Vinayak should confirm or rename these.

## Conventions

- Time is IST (+05:30). The simulator clock is minutes since midnight of 2026-12-19; default start 19:30 (night).
- Location along the road is **chainage**: km from the Kalamboli end of the Pune-bound line (`km 0`).
  Both carriageways use the same axis. `pune_bound` travels in increasing chainage, `mumbai_bound` in decreasing.
  Real km-marker posts may differ (see Known limitations in the README).
- Every assumed value carries `"assumed": true` or is listed in `docs/assumptions.md`.
- DIGIPIN: `src/digipin.py`, 10 characters, no hyphens by default (current India Post spec).

## Event envelope (`POST /api/events`)

```json
{
  "event_id": "evt-0001",
  "source": "call_ticket | app_sos | ais140_panic | phone_crash | crew_update",
  "received_at": "2026-12-19T19:30:00+05:30",
  "location": {"lat": 18.8, "lon": 73.4, "method": "device_gnss | android_els | operator_chainage",
               "accuracy_m": 50, "chainage_km": null, "carriageway": null},  // operator_chainage may omit carriageway
  "payload": {},
  "simulated": true
}
```

Payload fields per source (`PAYLOAD_FIELDS` in `src/models.py`):

| source | fields |
|---|---|
| call_ticket | crash_type, vehicles, casualties_reported, trapped, fire, unresponsive, operator_id, free_text, plus **proposed** all_walking, major_bleeding, burns, fracture_suspected, conscious, ambulance_requested, cashless_requested |
| app_sos | user_ref, generated_call_id, is_crash, hurt_count, trapped |
| ais140_panic | vehicle_reg, vehicle_class, alert_id (**proposed** speed_kmh) |
| phone_crash | platform (**proposed** voice_on_line: boolean, `false` = silent line) |
| crew_update | unit_id plus any call_ticket field, plus **proposed** nothing_found, walking_wounded (integer: casualties able to walk; they may share a transport) |

Tri-state fields (`trapped`, `fire`, `unresponsive`, ...) take `yes | no | unknown`.

## Case

One row per merged incident (rule M1). Key fields: `case_id`, `status` (provisional, confirmed, closed, false_alarm),
`carriageway`, `chainage_km`, `location_method`, `severity` (Minor / Critical / Mass casualty), `casualties`,
`rules_fired` (ordered rule IDs), `timeline` (each entry carries its rule), `hospital_id`,
`target_eta_min`, `projected_crash_to_care_min`, `golden_hour` (`crash_to_scene`; `crash_to_first_hospital`; `crash_to_care` = DEFINITIVE care, i.e. arrival at a hospital that meets the need, via a projected transfer if the first hospital only stabilises), `transfer_to`, `patients_transported` (people who have left the scene, walking wounded included), `walking_wounded`, `walking_transported`, `carriageway_unconfirmed` (call ticket with a chainage but no carriageway: planned on the worse side until confirmed), `e2_held` (E2 second unit withheld by the reserve rule).

## Decision (what `decide()` returns)

`Decision = {case, actions[], trace[], rules_fired[], merged, new_case}`.

- `Action = {tool, args, rule}` where `tool` is one of `dispatch_unit, alert_volunteers, select_hospital, prealert_hospital, request_corridor, notify_caller, escalate_to_operator, release_unit`.
- `TraceStep = {thought, tool, args, observation}` (rule IDs appear in `observation`) (the API returns these unchanged; the Agent tab groups each rule step with the actions that cite it into one plain-English line, and keeps the raw call under Details).

## Rule IDs

| prefix | table | meaning |
|---|---|---|
| T0-T6 | `rules/triage.json` | triage (T0 = default when nothing else matches) |
| P1-P6 | `rules/provisional.json` | provisional case from a single non-human alarm |
| E1-E5 | `rules/escalation.json` | escalation (unit declined, no answer, no free unit, golden hour, hospital silent) |
| H1-H5 | `rules/hospital_needs.json` | what the hospital must have for this injury |
| M1 | `src/engine/runner.py` | merge rule |

Tables are GoRules ZEN JDM files. Hit policy: triage `collect` (severity = highest matched; assets = max per type),
provisional `first`, escalation and needs `collect`. The default row T0 is the top-level `"defaults"` key (ZEN ignores it;
the fallback evaluator reads it).

## Data files

| file | schema | notes |
|---|---|---|
| `data/corridor.json` | `docs/schemas/corridor.schema.json` | two carriageways every 100 m, interchanges, sites (toll plazas etc) |
| `data/units.json` | `units.schema.json` | NHAI units; all positions ASSUMED. `state_108_backup`: 4 ASSUMED state 108 ambulances (`backup_108: true`, `activation_delay_min`), callable only by a T3 mass casualty |
| `data/hospitals.json` | `hospitals.schema.json` | real OSM names and locations, ASSUMED capabilities; **proposed** `general_surgery`, `casualty` |
| `data/scenarios.json` | `scenarios.schema.json` | S1-S4, SIMULATED INPUT, scripted by minute |
| `data/crash_zones.json` | (not yet supplied) | **proposed**: `[{"chainage_km": 52.0, "carriageway": "pune_bound", "weight": 3.0}]`. If present, `compare_policies` samples crashes from it; otherwise uniform. |

## Scenario ops

Steps are `{t, event}` (post an event t minutes after injection), `{on: "unit_on_scene", unit_type, delay, payload}`
(a crew update when a unit arrives) or `{t, op: {...}}` with `decline_unit` or `contact_result`.
