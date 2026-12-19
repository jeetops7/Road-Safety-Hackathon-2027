# Assumptions

Everything below is a team assumption, not a measured or published value, unless a source is named.
Each is marked `# ASSUMED:` in `src/config.py` (or `"assumed": true` in the data files).
"Replace with" says what real input would retire the assumption.

## Timings and speeds (`src/config.py`)

| item | value | used for | why | replace with |
|---|---|---|---|---|
| ambulance speed, expressway day / night | 80 / 70 km/h | every ETA | plausible for an emergency vehicle on a 100 km/h road | NHAI / 108 GPS traces |
| ambulance speed, access roads day / night | 35 / 30 km/h | exit-to-hospital leg | local roads are slower | OSRM or measured times |
| patrol / crane / fire tender speed (day / night) | 90/80, 60/55, 70/60 km/h | unit ETAs | heavier vehicle = slower | fleet data |
| access-road length | straight line x 1.4 | exit-to-hospital distance | typical detour factor | routed distance (OSRM) |
| interchange turn time | 2 min | changing carriageway | leave, turn, rejoin | field timing |
| night | 19:00 to 06:00 | lower speeds | visibility | local sunset/sunrise |
| load time at scene | 6 min | patient stabilised and loaded | ambulance practice | crew logs |
| hospital handover | 5 min | ambulance busy time | triage desk | hospital logs |
| patrol / crane on scene | 30 min | unit busy time | clearing the scene | NHAI logs |
| crew accepts a dispatch after | 1 min | simulator | NHAI requires acceptance in 1 min (E1) | real acceptance times |
| hospital acknowledges a pre-alert after | 2 min | simulator | simulated hospital desk | real desks (they will vary) |
| air ambulance | not available | E3 | none known on this corridor | confirm with state |
| second hospital transfer delay | 40 min (sensitivity 20-60) | `compare_policies` | inter-hospital transfers take time | transfer logs |
| MCI second hospital | only if at most 15 min further | T3 split | do not trade time for spread | clinician guidance |
| patients per ambulance trip | 1 stretcher patient; walking wounded (T6-minor) share up to 4 (`WALKING_WOUNDED_PER_TRIP`, switch `SHARE_WALKING_TRANSPORT`) | simulator; an ambulance shuttles until every reported casualty has left; walking wounded go after stretcher patients, to the nearest casualty department | seated walking wounded can share | crew practice, MCI protocol |
| state 108 back-up ambulances | 4, at Panvel, Khopoli, Lonavala, Talegaon, modelled at the nearest expressway exit (km 6.21, 37.82, 52.73, 74.03), Pune-bound; `STATE_108_BACKUP` | only a T3 mass casualty may call them; not counted for the E2 reserve; not used in `compare_policies` | the state 108 service has ambulances in these towns, but sites, count and availability are not known to us | state 108 fleet and base list |
| 108 activation delay | 10 min extra before a back-up unit rolls | ETA of 108 units | call transfer from NHAI to 108 and crew mobilisation | 108 activation logs |
| walking wounded count | a proposed crew-update field `walking_wounded` (S2: 8 of 20) | shared transport | SIMULATED | triage tags from the crew |
| E2 ambulance reserve | 1 (`E2_AMBULANCE_RESERVE`) | E2 sends a speculative second ambulance only if at least 1 other ambulance stays free; T3 mass casualty exempt | two crashes at once left the second one waiting 68 min for an ambulance (`results/stress.md`) | control-room policy |
| definitive care after a stabilise-and-transfer | first-hospital arrival + 40 min handling delay + road time to the nearest hospital that meets the need | `crash_to_care` in the simulator and `compare_policies` | the transfer leg is projected, not animated | transfer logs |
| unknown carriageway | plan on the side with the worse best-ambulance ETA; flag `carriageway_unconfirmed` until a crew update or a GNSS fix | engine | safe side, never optimistic | operators always asking for the carriageway |

| E3 mode (`E3_MODE`) | `unstable_only` (**default**, ASSUMED rule, **pending clinician review**): stabilise first only if unresponsive = yes AND (major bleeding OR trapped); `drafted`: stabilise at the nearest hospital whenever capable care is more than 60 min from the crash; `off`: always go direct, E3 only flags an air ambulance if one is available | engine (switchable live in the app's dock; every trace records the mode) and `compare_policies` | the drafted rule delays definitive care in every E3 crash in our model; the alternatives show the time cost of each choice | clinician decision |
| "unstable" share in `compare_policies` | probability per injury type: head 0.45, trauma 0.40, burns 0.25, ortho 0.05, minor 0 | `unstable_only` mode in the comparison only (the live engine reads the case facts) | the comparison has no per-patient vitals | case-mix data |

## Rule thresholds

| item | value | source |
|---|---|---|
| tau (near-tie band) | 5 min | ASSUMED; editable in `src/config.py` (`TAU_MIN`) |
| capability older than | 12 h = unknown | the brief |
| golden hour (E3) | 60 min | NHAI: nearest hospital within 1 h |
| E1 accept / E2 scene ETA / E4 ack / E5 no unit | 1 / 10 / 3 / 15 min | NHAI circular figures as given in the brief (E4, E5: ASSUMED) |
| merge M1 | 2 km, 15 min | ASSUMED |
| P2 radius / window | 2 km / 15 min | ASSUMED |
| P3 stopped / P6 unconfirmed | 3 / 10 min | ASSUMED |
| reporter trust flag below | 0.5; source weights call 0.8, crew 0.95, AIS-140 0.6, app SOS 0.5, phone crash 0.4 | ASSUMED (flag only, never blocks a dispatch) |
| several injuries (H2) | 3 or more casualties | ASSUMED |
| every decision-table row | triage T0-T6, P1-P6, E1-E5, H1-H5 | `team assumption, pending clinician review` unless the row names a source (CDC Field Triage Guidelines 2021, START). Not clinically validated. |

## Data

| item | status | replace with |
|---|---|---|
| corridor geometry | real OSM data (Overpass), 85.0 km. Checked (`scripts/audit_interchanges.py`, see below): both ends are the OSM termini of the `Mumbai - Pune Expressway` ways (no expressway way continues past Kalamboli or Kiwale), so the ends are not wrong and the line is not extended | NHAI alignment with real km-marker posts |
| chainage 0 | Kalamboli end of our line, not the real km-marker post | NHAI chainage |
| interchanges | OSM `motorway_junction` nodes within 1.5 km of the line, merged within 0.5 km; a start node is an ASSUMED stand-in. Largest gap 23.0 km (km 7.9-30.9), then 20.9 km (km 37.8-58.7). Audit in `results/interchange_audit.md`. Not corrected: no NHAI list to correct against. Emergency median openings are not modelled | NHAI interchange and median-opening list |
| hospital names and locations | real OSM | |
| hospital capabilities, beds, PM RAHAT flag, last-updated time | ASSUMED (tier A/B/C seeded from the OSM id). Two hospitals are deliberately stale (older than 12 h) to exercise the rule | Vinayak's capability tags / a real hospital feed |
| unit sites | ASSUMED: 2 ambulances (about the NHAI norm of 1 per 50 km), 2 patrols, 1 crane, 1 fire tender, at toll plazas found in OSM | NHAI IMS base locations |
| scenarios S1-S4 | SIMULATED INPUT, scripted | real alarm feeds |
| crash location distribution | UNIFORM along the corridor | `data/crash_zones.json` (format in `docs/formats.md`) |
| collision mix | rear-end 38 %, side 16 %, head-on 14 %, run-off 12 %, rollover 8 %, pedestrian 12 % | MoRTH 2025 (not yet entered) |
| need mix | head 30 %, trauma 35 %, ortho 15 %, burns 5 %, minor 15 % | clinical data |
| hour weights | evening peak 18:00-21:00 x3.5, night x0.6 | crash data by hour |
| share of crashes whose nearest hospital lacks the capability | 0.3 / 0.5 / 0.7 as a sensitivity parameter | measured; 0.677 (JEHP 2021, Puducherry referral share) is shown only as a reference point |

## Not assumed (stated by source)

- DIGIPIN algorithm and test vectors: India Post specification and repository (checked against `4T396F42L7` and `39J-49L-L8T4`).
- PM RAHAT, Good Samaritan and eDAR facts in the knowledge base: as summarised in the hackathon brief; check the originals before relying on them.

## Why the corridor is 85 km and not about 94 km

- Our line follows the OSM ways named `Mumbai - Pune Expressway` from the Kalamboli terminus to the Kiwale terminus. Its geodesic length is 85.1 km (both carriageways).
- From about km 36 to km 50 on our axis the line runs on ways OSM names `Mumbai - Pune Expressway Missing Link`, a newer alignment that bypasses the old Khopoli-Khandala ghat section. The 94 to 94.5 km usually quoted is the older alignment. Missing Link figures we have seen say it shortens the route by about 6 km. We could not verify that from a primary source, so it is an unverified explanation, not a fact.
- That leaves about 3 km unexplained. Possible causes are where the official km 0 sits relative to the OSM terminus, and OSM geometry simplification. Not checked.
- The public OSRM route between the same two points is 95.5 km, but it leaves the expressway (it is 1 to 5 km off our line for most of the way), so it is not evidence for a 94 km expressway.
- Possible effect (unverified): chainages after about km 36 may be up to about 9 km lower than the official km markers. An operator who types an official km marker beyond the ghat would place the crash several km away. **Chainage must be mapped to the real markers before any real use.**

## Report parser

| item | value | why |
|---|---|---|
| prompt | any field not explicitly stated must be `unknown` (including vehicles and casualty count) | an unstated field must never become a guess |
| scoring | `unknown` (or an empty list) is correct exactly when the field is not stated | same rule |
| demo default | Offline (structured form) | `llama3.2` scored 50 % vs 69 % for proposing nothing; Claude not evaluated |

## Rules engine

- ZEN decision tables are loaded once at start-up (`rules.preload()`). One native ZEN evaluation costs about 1.5 ms. Identical facts are memoised, which is safe because a table is a pure function of its facts.
