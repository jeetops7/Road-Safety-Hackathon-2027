# Expressway Crash Command

Road Safety Hackathon 2027 (IIT Madras), theme "Emergency Care that Saves Crash Victims". Team: Jeet Munshi, Vinayak Rastogi.

A proof of concept for the Mumbai-Pune Expressway. It merges every alarm about a crash into one case, triages it with a
decision table, and sends the patient to the **nearest hospital that can treat the injury**, not just the nearest hospital.
Every decision cites its rule ID (T0-T6, P1-P6, E1-E5, H1-H5, M1). **The decisions are made by decision tables, not by an LLM.**

> **Everything you see is a SIMULATION.** Alarms, unit positions and hospital capabilities are SIMULATED INPUT or ASSUMED
> (the UI says so). Hospital names and the road geometry are real OpenStreetMap data; hospital capabilities are not.
> The tables have not been reviewed by a clinician. This is a demonstration, not a dispatch system.

## 1. What problem this solves

A crash is reported by several sources (a 1033 call, a phone crash alert, a bus panic button, a 112 app) at different
times and with different accuracy. Dispatch has to decide, within minutes, how bad it is, which units to send, and which
hospital can actually treat the injury. The wrong first hospital means a second transfer and a lost golden hour.

## 2. What it does

- **Merge (M1):** reports on the same carriageway within 2 km and 15 min with no contradicting facts become one case.
- **Provisional cases (P1-P6):** a machine alarm with no human report is held, called back, dispatched or stood down by rule.
- **Triage (T0-T6):** a collect-style table; severity is the highest matched rule. Unmatched input is Critical until confirmed (T0).
- **Hospital choice (H1-H5):** the table says what the hospital needs; the engine picks the nearest hospital that has it, inside a 5-minute band prefers PM RAHAT then free ICU beds, treats capability older than 12 h as unknown, and flags E3 when crash-to-care would exceed 60 min.
- **Escalation (E1-E5):** unit does not accept, scene ETA over 10 min, golden hour at risk, hospital silent, nothing on scene after 15 min.
- **Traceable:** the Agent tab shows every step with its rule ID; the case table shows a timeline.
- **Tools with guardrails:** dispatch, volunteers, hospital pre-alert, corridor request, caller message, operator escalation, release. Unknown units, busy units, closed cases and incapable or stale hospitals are refused. Corridor requests and caller messages are only logged (no real SMS or traffic control).

## 3. Results (honest)

All from simulation with ASSUMED speeds, unit sites and capabilities. See `results/`. "Crash-to-care" always means **definitive care**:
arrival at a hospital that can treat the injury, including the 40 min handling delay and the second leg whenever a patient is stabilised
somewhere else first. The clock never stops at the first hospital.

**How we compare.** Each simulated crash is run under both policies (same crash, same ambulances). The main metric is the **paired per-crash difference, baseline minus ours**: its median and 90th percentile, and the share of crashes where ours is faster / equal (within 0.5 min) / slower. The difference of the two medians is shown only as a secondary line. It can mislead: across all crashes it says "+23 min" while the median crash changes by 0.

**Headline: crashes whose nearest hospital cannot treat the injury** (`results/compare_policies.md`, 500 simulated crashes, 2 ambulances, uniform placement, nearest-lacks share 0.5, handling delay 40 min; 185 crashes in this group). This is the only group where the policies differ by design. The result depends on the **E3 mode**, a config switch (`E3_MODE`):

| E3 mode | median per-crash saving | 90th pct saving | ours faster / equal / slower | ours needs a 2nd transfer | within 60 min, baseline / ours |
|---|---|---|---|---|---|
| `drafted` (stabilise at nearest whenever capable care is > 60 min away) | **0 min** | 59 min | 43 % / 52 % / 4 % | 58 % | 0 % / 42 % |
| `unstable_only` (ASSUMED, pending clinician review: stabilise first only if unresponsive AND (major bleeding OR trapped)) | **48 min** | 59 min | 79 % / 17 % / 4 % | 21 % | 0 % / 43 % |
| `off` (always go direct; E3 only flags air if available) | **48 min** | 60 min | 98 % / 0 % / 2 % | 0 % | 0 % / 43 % |

Across the full sweep (nearest-lacks 0.3 / 0.5 / 0.7 / 0.677, handling delay 20 / 40 / 60 min) the pattern holds. `drafted` gives a median saving of 0 in every cell. `unstable_only` and `off` give about the handling delay plus 8 min (28 / 48 / 68 min). The "unstable" share in the comparison is itself ASSUMED (per injury type, see the report). The demo default stays `drafted` until a clinician decides.
**Caution:** this model only counts minutes. It gives no value to stabilising a patient who may not survive a long drive, which is the clinical reason for E3. So `off` looks best here by construction.

**All crashes** (same setting): the median per-crash difference is 0 in every mode. Ours is faster for 17 % (`drafted`), 31 % (`unstable_only`) and 38 % (`off`) of crashes, and slower for 15 %, 20 % and 21 %. The "slower" crashes are mostly ones whose nearest hospital *can* treat. Both policies send them to the same hospital, but the longer direct trips of other crashes keep our ambulances busy, so they wait more. Their 10th-percentile loss is 3 min (`drafted`), 8 min (`unstable_only`) and 13 min (`off`). That is a real cost of going direct with only 2 ambulances.

**Coverage** (`results/coverage.png`): with the 2 assumed ambulances only about 20 % of the corridor is within 10 min of one. A third at the best toll site lifts that to about 32 %. A capable hospital is within 60 min of the crash for about 74 % of the corridor either way.

**Failure cases** (`results/stress.md`):
- **Night:** 55 vs 48 min for the same crash.
- **Position known only to +/-500 m:** changes nothing.
- **Carriageway:** an unstated carriageway is handled (both sides computed, plan on the worse, flag `carriageway_unconfirmed`). A stated but *wrong* one is not detected, and can turn a 3 min ETA into 43 min.
- **Two crashes at once:** the E2 reserve keeps one ambulance free. The second crash's first ambulance arrives after 36 min instead of 68.

**Mass casualty** (`results/mci.md`, S2 bus rollover, 20 casualties, 8 walking wounded). T3 may call 4 ASSUMED state 108 ambulances (Panvel, Khopoli, Lonavala, Talegaon, +10 min assumed activation). Walking wounded may share one transport (ASSUMED up to 4).

| 108 back-up | walking wounded share | on scene at 60 min | 90 min | 150 min | last patient leaves |
|---|---|---|---|---|---|
| no | no | 18 | 17 | 16 | +694 min |
| no | yes | 18 | 17 | 16 | +483 min |
| yes | no | 17 | 13 | 8 | +250 min |
| yes | yes | 17 | 13 | 8 | +178 min |

Even with 6 ambulances, 8 people are still on scene at 150 min. Each round trip to the T3 hospital is about an hour. Sharing a transport only shortens the tail, because walking wounded go after stretcher patients.

**Interchanges** (`results/interchange_audit.md`): turning points are OSM junctions. The largest gap is 23 km. We had no NHAI list to check them against.

**Speed** (`results/latency.md`, re-measured this pass on a loaded laptop):
- pure-Python evaluator: decide() median 0.9 ms;
- ZEN with memo: 0.7 ms;
- ZEN worst case (every table evaluated natively): 16 ms median, 31 ms p99.

Earlier runs on a quiet machine were about 2x faster. Tables are loaded once. No network.

**Parser** (`results/parser_eval.md`): the prompt now says any field not explicitly stated is `unknown`, and `unknown` is scored correct exactly when the field is not in the report. Results:
- Offline (proposes nothing): 69 % field accuracy.
- Ollama `llama3.2` (the default `llama3.1` was not downloaded): **50 %, worse than proposing nothing.** It is better on crash type, vehicles and casualty count, but it still answers "no" for most unstated yes/no fields.
- Claude: not run (no API key).

**So the demo default is now Offline (the structured form).** A model is used only if you set `LLM_BACKEND`.

**Tests:** `python -m pytest -q` (40 tests). They cover:
- every rule fires, and unmatched input goes to T0
- a property test on rule conflicts
- merge, provisional transitions and hospital ranking
- E3 in all three modes, and the E2 reserve with two crashes
- the 108 back-up (T3 only) and the walking-wounded shared transport
- unknown carriageway, guardrails, ETA and DIGIPIN vectors
- no case closes with a patient left on scene
- byte-identical reruns of all four scenarios

## 4. How it works

```
events (SIMULATED) -> engine.decide(case, state, event) -> actions + trace (rule IDs)
                                  |                                |
                  rules/*.json (GoRules ZEN) <--- same JSON --- pure-Python fallback
                                  v
        Toolbox (guardrails, audit log) -> minute-by-minute simulator -> FastAPI -> globe.gl UI
```

`decide()` is pure and deterministic: no clock, randomness, network or LLM. Time is the simulator minute. Chainage is
km from the Kalamboli end; the two carriageways share one axis and a vehicle can change carriageway only at an
interchange. An optional report parser (Offline / Claude / Ollama) turns free text into proposed form fields that the
operator confirms; it never touches the engine. Formats: `docs/formats.md`, schemas: `docs/schemas/`.

## 5. How to run

Requirements: Python 3.11+, a browser, internet on first run (satellite tiles; the embedding model download; a first
OpenStreetMap fetch only if you rebuild the data). No API key is needed.

```powershell
git clone https://github.com/jeetops7/Road-Safety-Hackathon-2027.git ; cd Road-Safety-Hackathon-2027
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m src.server
```

Open http://localhost:8501. Pick a scenario (S1 night head-on, S2 bus rollover, S3 phone-crash hit-and-run, S4 false alarm), press **Inject**, then **Advance 1 min** or **Auto**. Use **Intake** to post your own alarm, **Case table** for timelines, **Hospital board** (`hospital.html`) for the pre-alert view, and **Coverage** for the map layer after running the coverage script.

```powershell
python -m pytest -q                        # tests
python -m scripts.run_scenario S1          # play a scenario headlessly and print the trace
python -m scripts.compare_policies         # nearest vs nearest-capable (writes results/)
python -m scripts.coverage                 # coverage map and the best site for one more ambulance
python -m scripts.stress                   # failure cases
python -m scripts.measure_latency          # decide() latency
python -m src.evaluate                     # report-parser evaluation
python -m scripts.build_rules              # regenerate rules/*.json from the readable source
python -m scripts.build_corridor           # rebuild data/corridor.json (cached Overpass; --refresh to refetch)
python -m scripts.build_hospitals          # rebuild hospitals and units
```

Switch the rules engine with `RULES_ENGINE=fallback` (default is ZEN when installed). Optional parser backends: copy `.env.example` to `.env` and set `ANTHROPIC_API_KEY`, or run Ollama and set `LLM_BACKEND=ollama`. The default is Offline (structured form), because no model we ran beats proposing nothing (`results/parser_eval.md`). Switch E3 with `E3_MODE=drafted|unstable_only|off` (default `drafted`), and the 108 back-up with `STATE_108_BACKUP=0|1` (default on, T3 only).

Troubleshooting: port 8501 busy, stop the other process; the first start builds the knowledge-base index (falls back to TF-IDF if the embedding model cannot download); no globe tiles means no internet.

## 6. Team plan and what is stubbed

See `STATUS.md` for what is done, what is assumed, what Vinayak must supply and a suggested commit list.

## 7. Known limitations

- Corridor is 85.0 km: the OSM expressway between its two termini, partly on the Missing Link alignment; not the 94 km usually quoted. Chainage is not the official km marker.
- All hospital capabilities, bed counts, unit sites and speeds are assumed; two hospitals are deliberately stale.
- Only 2 NHAI ambulances, so coverage is poor and E2/E5 fire often.
- Decision tables are not clinically reviewed.
- Crash placement is uniform; the MoRTH 2025 collision mix is not entered.
- The engine does not detect a carriageway that is stated but wrong (an unstated one is handled).
- E3 as drafted makes definitive care later in every E3 crash in our model. `unstable_only` (assumed) and `off` are switchable alternatives; choosing one is a clinical decision. The model counts minutes only.
- Chainage after about km 36 may be up to about 9 km below the official km markers (OSM Missing Link alignment; unverified); see `docs/assumptions.md`.
- One stretcher patient per ambulance trip (walking wounded may share, assumed up to 4). The 4 state 108 back-up ambulances, their sites and their 10 min activation delay are assumed. S2 still leaves 8 of 20 on scene at 150 min.
- No real SMS, traffic control, 108/112 or hospital integration; those calls are logged only.
- The offline parser does nothing. Claude was not evaluated (no key). Ollama `llama3.2` scored below the propose-nothing baseline, so the demo default is Offline.
- Road data came from Overpass directly (the service OSMnx queries); the OSMnx library itself is not used.

## 8. Credits and sources

- **LogiFlow Sentinel**, the team's own earlier project (FastAPI + globe.gl + LangGraph + FAISS): https://github.com/jeetops7/RAG_Project_LogiflowSentinel (shell and RAG module reused; logistics logic removed).
- OpenStreetMap contributors (ODbL) via the Overpass API; OSRM public server (fallback routing); Esri World Imagery tiles; the earth textures bundled with Sentinel (check their licences before redistributing).
- GoRules ZEN decision engine (`zen-engine`); globe.gl / three.js; FastAPI, Pydantic, LangGraph, LangChain, FAISS, fastembed, SimPy, NetworkX, Shapely, NumPy, Matplotlib, Hypothesis, pytest.
- DIGIPIN: India Post specification and reference implementation.
- Protocol basis: NHAI incident-management circulars and the NHAI ambulance norm (PIB); MoRTH road accident report 2025; CDC Field Triage Guidelines 2021; START triage; PM RAHAT scheme; Good Samaritan rules; Android Emergency Location Service; AIS-140. Several of these are used as summarised in the hackathon brief and should be checked against the originals.
- 0.677 referral share: as cited in the hackathon brief (JEHP 2021, Puducherry); not independently checked; shown as a reference point only.
