# STATUS (written 2026-12-18; submissions close 2026-12-20 23:59 IST)

Nothing has been committed or pushed. The commit list at the bottom is for you to run by hand.

## Done

- Rules engine: 4 GoRules ZEN decision tables (`rules/`), pure deterministic `decide()`, a pure-Python fallback evaluator reading the same JSON (outputs checked identical), merge M1, hospital ranking, E3, rule IDs in every trace step.
- Data: corridor (real OSM geometry), 12 real OSM hospitals with ASSUMED capabilities, units, scenarios S1-S4, DIGIPIN (verified against `4T396F42L7` and `39J-49L-L8T4`, no hyphens by default).
- Simulator, guardrailed tools, FastAPI server, globe UI relabelled for the corridor (SIMULATED INPUT shown), intake form, case table with timelines, hospital pre-alert board, coverage layer, report parser switch (Offline / Claude / Ollama, never touches the engine).
- `scripts/compare_policies.py`, `scripts/coverage.py`, plus `stress.py`, `measure_latency.py`, `run_scenario.py`, `check_eta.py`.
- 34 tests pass (`python -m pytest -q`), including determinism of all four scenarios and a Hypothesis rule-conflict test.
- Docs: `README.md`, `docs/formats.md`, `docs/schemas/*.json` (data files validate against them), `docs/assumptions.md`.
- The Sentinel logistics code, data and screenshots were removed (still in git history). The old `.devcontainer` was deleted (it launched a Streamlit file that does not exist).

## Stubbed or assumed

- Every hospital capability, bed count, PM RAHAT flag and unit site; all speeds and delays; crash placement (uniform); collision mix (not the MoRTH 2025 numbers). Full list: `docs/assumptions.md`.
- Decision-table cell values are team assumptions, not clinically reviewed.
- No real SMS, traffic control, 108/112 or hospital integration.

## Second pass (2026-12-18): fixes from the review list

1. **Crash-to-care is now definitive care.** If the first hospital cannot meet the need, the clock runs on: first-hospital arrival + 40 min handling delay + road time to the nearest hospital that can (`engine.hospital.transfer_eta`, shared by the simulator and `compare_policies`). `golden_hour.crash_to_first_hospital` is kept separately. In `compare_policies` this was already measured this way, so its numbers did not change. The live simulator and `stress.md` used to stop the clock at the first hospital; that was the bug.
2. **Comparison decomposition** in `results/compare_policies.md`. At the 0.5 setting, 63 % of crashes have a capable nearest hospital and 37 % do not.
   - In the second group the median saving is **0 min** (90th percentile 59 min; ours faster in 43 %, slower in 4 %).
   - All of ours' remaining 21 % second transfers come from E3 (107 crashes). That is the rule as specified, not a bug.
   - New finding: in all 107 of those crashes, going straight to the capable hospital would have been faster, by a median of 48 min. E3 needs clinical review; it is unchanged.
3. **Headline is now the conditional saving** (README and `compare_policies.md`). The all-crash numbers and "not faster in 83 %" sit next to it.
4. **E2 reserve rule** (`E2_AMBULANCE_RESERVE = 1`). A second ambulance goes out only if one stays free, or for a T3 mass casualty. Otherwise volunteers are alerted and the log says "E2 held: reserve rule".
   - In the two-crash test, the second crash's first ambulance arrived after **68 min before and 36 min after**.
   - New supporting behaviour: an ambulance is sent again while patients remain on scene, and a case no longer closes with a patient left behind. Previously S1's second patient was silently dropped whenever no second ambulance was assigned.
   - Fixed an E1 race in the tick order: an ambulance was "declined" in the same minute it would have accepted.
5. **Interchanges:** audit in `results/interchange_audit.md`.
   - Every OSM junction node is listed with its chainage. The largest gap is 23.0 km (km 7.9-30.9), then 20.9 km (km 37.8-58.7).
   - The data was not changed, because there is no NHAI list to correct it against. Emergency median openings are not modelled.
   - **Unknown carriageway:** the engine computes the ambulance ETA for both sides, plans on the worse one and flags `carriageway_unconfirmed`. It writes a `flag_carriageway` trace step and clears the flag on a crew update. The intake form has a "Not stated" option.
6. **ZEN latency:** tables are loaded once at start-up (`rules.preload()`), and identical facts are memoised. One native ZEN call still costs about 1.5 ms. Re-measured (`results/latency.md`, 1,000 calls): ZEN worst case 7.5 ms median / 10.2 ms p99; ZEN with memo hits 0.30 / 0.65 ms; fallback 0.38 / 0.84 ms. The earlier 19 ms figure could not be reproduced and its cause is unclear (the tables were already cached then too).
7. **Corridor length:** both ends are the OSM termini of the expressway, so the line was not extended.
   - The shorter length is probably the Missing Link alignment, which OSM tags from about km 36 to 50. That explanation is unverified, and about 3 km remain unexplained.
   - Chainage may be several km below the official km markers beyond the ghat. Details in `docs/assumptions.md`.
8. **Parser:** Ollama is installed and reachable. `llama3.1` is not installed and was not downloaded (a multi-GB download needs your go-ahead), so the run used `llama3.2:latest` (3B): 68 % field accuracy, 0 of 30 reports fully right, vs 69 % for proposing nothing. It guesses unstated fields (`conscious` 23 %, `all_walking` 33 %). Claude was not run (no API key). Details in `results/parser_eval.md`.

## Third pass (2026-12-18): E3 modes, paired metrics, mass casualty, parser

1. **E3 is a config switch** (`E3_MODE`, env var or `src/config.py`; default `drafted`).
   - `unstable_only`: ASSUMED rule, pending clinician review. Stabilise first only if unresponsive = yes AND (major bleeding OR trapped).
   - `off`: always go direct; E3 only flags air if available.
   - The engine logs "E3 flagged ... go direct" when it does not stabilise. Three new tests cover the modes.
   - In the comparison, "unstable" is sampled per injury type with ASSUMED probabilities.
   - **Results** (nearest-cannot-treat group, 0.5 / 40 min), median per-crash saving: `drafted` **0 min**, `unstable_only` **48 min**, `off` **48 min**.
   - Ours faster / equal / slower: 43 / 52 / 4 %, 79 / 17 / 4 % and 98 / 0 / 2 %.
   - The full 10-cell sweep for each mode is in `results/compare_policies.md` and a summary table is in the README.
   - The model counts minutes only, so `off` wins by construction. The choice is clinical.
2. **Paired metrics** everywhere: median and p90 (plus p10) of per-crash differences, baseline minus ours, and shares faster / equal / slower (±0.5 min). The difference of medians is a labelled secondary line.
   - Example: all crashes, `drafted`, the difference of medians is +23 min, but the median per-crash difference is 0.
   - New table: crashes whose nearest hospital *can* treat lose up to 3 / 8 / 13 min at p10 (`drafted` / `unstable_only` / `off`). Going direct keeps the 2 ambulances busy longer, so later crashes wait.
3. **Mass casualty:**
   - Added 4 ASSUMED state 108 ambulances (Panvel, Khopoli, Lonavala, Talegaon), modelled at the nearest exit, with a +10 min ASSUMED activation delay. They are T3 only and excluded from the E2 reserve.
   - Walking wounded (proposed crew-update field `walking_wounded`) share a transport, ASSUMED up to 4, after stretcher patients.
   - The old single optional AMB-108 is no longer used by S2; the template stays in `units.json`.
   - S2 (20 casualties, 8 walking), patients on scene at 60 / 90 / 150 min:
     - **18 / 17 / 16 without the 108 back-up;**
     - **17 / 13 / 8 with it.**
   - Last patient leaves after 694 / 483 / 250 / 178 min (no 108 and no sharing / sharing only / 108 only / both). See `results/mci.md` (`python -m scripts.mci_report`).
   - Two new tests.
   - Note: `scripts/mci_report.py` already existed (from an earlier pass) and I overwrote it without reading it first; the new version replaces it.
4. **Parser:**
   - The prompt now says any field not explicitly stated is `unknown`, including vehicles and casualty count, and scoring counts `unknown` as correct exactly when the field is not stated.
   - `llama3.2` scored **50 % vs 69 %** for proposing nothing (it was 68 % with the old prompt). It still answers "no" for unstated yes/no fields.
   - **Not better than the baseline, so the demo default is now Offline (structured form)**; `default_backend()` ignores an API key and uses a model only if `LLM_BACKEND` is set. README says so.
5. Re-ran: pytest (**40 passed**), compare_policies, coverage, stress, measure_latency, audit_interchanges, mci_report and the parser eval.
   - Latency is slower this run (ZEN worst case 16 ms median, 31 ms p99; fallback 0.9 ms), on a busy laptop. The code is unchanged.
   - Fixed a quoting SyntaxError in `scripts/stress.py`.
   - I started a local `ollama serve` (PID 15708) for the eval and stopped it by PID afterwards. No Ollama process is running now. The Ollama desktop app from the previous pass was no longer running when this pass began.

## Failures, fallbacks and honest numbers

- Corridor is 85.0 km (see 7); chainage is not the real km-marker.
- Overpass was used directly (OSMnx is installed but not used). OSRM was not used for the geometry; its route between the same points leaves the expressway.
- Policy comparison: see the third pass. With E3 as drafted, the median per-crash saving is 0 even where the nearest hospital cannot treat; going direct (`unstable_only`/`off`) saves about 48 min there but costs other crashes ambulance time.
- Coverage: about 20 % of the corridor within 10 min of an ambulance; one more ambulance at the best site gives about 32 %.
- Remaining engine weaknesses (`results/stress.md`):
  - A carriageway that is stated but wrong is not detected.
  - E3 as drafted delays definitive care in this model; a clinician must pick the mode.
  - S2 (20 patients): even with the 4 assumed 108 back-up ambulances, 8 are still on scene at 150 min.
  - The report parser (llama3.2) is worse than proposing nothing; Claude is not evaluated.
  - The transfer leg is projected, not animated.
- Esri tiles are sharp at corridor zoom in the in-app browser. The globe was clicked through with S1 only; S2-S4 and the new intake option were checked headlessly and through the API.
- I did not test a fresh `git clone` boot (nothing is committed).

## What Vinayak must supply

1. Real hospital capability tags, bed feeds and PM RAHAT list (replace `data/hospitals.json`; `scripts/build_hospitals.py` seeds the assumed ones).
2. `data/crash_zones.json` (format in `docs/formats.md`) and the MoRTH 2025 collision mix.
3. Real NHAI/108 unit base locations, and the state 108 activation delay and availability.
4. A clinician decision on the E3 mode (`drafted` / `unstable_only` / `off`), and a clinician pass over the decision-table cells and a real source for each row (`scripts/build_rules.py` holds the sources; rerun it after edits).
5. Original sources for the knowledge base (`data/knowledge_base.txt`, 39 rules; several are "as summarised in the brief").
6. Confirm the proposed extra fields in `docs/formats.md` (`all_walking`, `major_bleeding`, `burns`, `fracture_suspected`, `conscious`, `ambulance_requested`, `cashless_requested`, `speed_kmh`, `voice_on_line`, `nothing_found`, hospital `general_surgery` and `casualty`).

## Suggested commits (run by hand, in order)

```powershell
git add .gitignore requirements.txt && git commit -m "Dependencies for rules engine, simulation and tests"
git add src/config.py src/models.py src/digipin.py src/corridor.py scripts/build_corridor.py data/corridor.json data/cache && git commit -m "Corridor model, chainage and ETA, DIGIPIN"
git add scripts/build_hospitals.py scripts/__init__.py data/hospitals.json data/units.json && git commit -m "Hospitals and units (capabilities assumed)"
git add rules scripts/build_rules.py src/engine && git commit -m "Decision tables and rules engine with trace"
git add src/tools.py src/simulator.py src/agent.py src/server.py data/scenarios.json data/knowledge_base.txt scripts/run_scenario.py scripts/check_eta.py && git commit -m "Simulator, guardrailed tools, server, report parser"
git add web && git commit -m "Corridor front end, intake, case table, hospital board"
git add scripts/compare_policies.py scripts/coverage.py scripts/stress.py scripts/measure_latency.py scripts/audit_interchanges.py scripts/mci_report.py results && git commit -m "Policy comparison, coverage, stress cases, latency"
git add tests src/evaluate.py data/parser_eval.json && git commit -m "Tests and parser evaluation"
git add README.md STATUS.md docs && git commit -m "README, assumptions, formats, status"
git add -A && git commit -m "Remove logistics leftovers from LogiFlow Sentinel"
```
