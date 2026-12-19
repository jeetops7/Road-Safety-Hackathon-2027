# STATUS (updated 2026-12-19; submissions close 2026-12-20 23:59 IST)

Branch `jeet/engine`, pushed to https://github.com/jeetops7/Road-Safety-Hackathon-2027 (main still holds the untouched LogiFlow Sentinel history; no PR opened or merged). Release ZIP: `scripts\package.ps1` → `dist\Road-Safety-Hackathon-2027.zip` (built from HEAD, tracked files only, not committed).

## Headline numbers (all SIMULATED, ASSUMED inputs)

- **Avoided transfer:** each avoided transfer saves the first hospital's handling time plus about 8 min of driving: median per-crash saving **28 / 48 / 68 min** at 20 / 40 / 60 min handling, where the nearest hospital cannot treat (E3 `unstable_only` or `off`, 500 crashes, nearest-lacks 0.5).
- **E3 mode at 40 min handling** (185 crashes whose nearest hospital cannot treat):

  | E3 mode | median saving | p90 | faster / equal / slower |
  |---|---|---|---|
  | `drafted` | 0 | +59 | 43 / 52 / 4 % |
  | **`unstable_only`** (default, pending clinician review) | +48 | +59 | 79 / 17 / 4 % |
  | `off` | +48 | +60 | 98 / 0 / 2 % |
- **Cost:** crashes whose nearest hospital *can* treat lose 3 / 8 / 13 min at p10 (`drafted` / `unstable_only` / `off`), because the 2 ambulances are busy longer.
- **Coverage:** 20 % of the corridor within 10 min of an ambulance, 32 % with one more at km 6.63. A capable hospital is within 60 min for 74 % either way.
- **Mass casualty (S2, 20 casualties):** 18 / 17 / 16 still on scene at 60 / 90 / 150 min without the 108 back-up, 17 / 13 / 8 with it.
- **Speed:** decide() is about 1 ms (fallback or memoised ZEN) and 14–19 ms median (p99 up to 48 ms) for worst-case native ZEN on a busy laptop.
- **Parser:** llama3.2 scores 50 % vs 69 % for proposing nothing, so Offline is the default.
- **Tests:** 64 pass.

## Done

- **Engine:** 4 GoRules ZEN decision tables (`rules/`), a pure deterministic `decide()`, and a pure-Python fallback with identical outputs.
  - Merge M1, hospital ranking, E2 reserve.
  - E3 mode switch, default `unstable_only`; every trace records the mode.
  - Definitive crash-to-care.
  - Multi-trip transport, shared walking-wounded transport, and the 108 back-up (T3 only).
- **Data:** real OSM corridor and hospitals (capabilities ASSUMED), units, S1–S4, DIGIPIN. All four data files validate against `docs/schemas/` (now a test).
- **App:**
  - Globe UI with SIMULATED INPUT always visible.
  - Intake, case table, hospital board, report parser switch (Offline / Claude / Ollama; it never touches the engine; shown only with `?dev=1`, the demo default is Offline).
  - UI for recording: slim header (clock, one "Simulated data" tag, page links), a left column with compact stats and a collapsible Layers card (per-symbol show/hide with counts, Open/Closed cases, coverage), the right panel and dock in reserved regions that cannot overlap, hover-only map labels except units busy on a case, and an Agent tab with one plain-English line per decision (rule chip by family, sim clock, raw tool call under Details).
  - UI pass 3: one set of design tokens (`web/tokens.css`) and vendored Inter on every page; an About page; header search (offline place index from Natural Earth + OSM + corridor data, `km 34`, `CASE-001`, optional Nominatim fallback); place labels by zoom level (countries → states → cities → towns, villages and corridor landmarks); sharper imagery at corridor zoom (tile level 11 instead of 9). Fixed: Reset (and a page load) now restore the E3 default `unstable_only` (the live switch is process-wide and Reset never restored it); the app flies from the globe to the corridor over 2 s.
  - **This pass:**
    - an E3 mode switch in the dock, live;
    - a **Results page** (`results.html`, `/api/results`) with every number next to its assumption;
    - a **coverage overlay** (≤ 10 / 10–20 / > 20 min) plus the best-next-unit marker;
    - a **▶ Demo** button / `?demo=1`: S1 → S3 → S4 from a reset, 1 sim-min per 1.5 s. It is deterministic, tested by playing it twice through the API, and S2 stays in the menu.
  - **Fixed in this pass:** path widths. This globe.gl build draws them in pixels, so the corridor, routes and coverage were effectively invisible before.
- **Results scripts:** compare_policies (paired metrics, 3 E3 modes, full sweep, cost group), coverage, stress, latency, interchange audit, mci_report, parser eval. All re-run on 2026-12-19 under the new default; only latency moved (noise).
- **Fresh-clone check (2026-12-19):**
  - Cloned `jeet/engine` into a new temp folder outside OneDrive and followed only README §4: `py -3.11` venv, pip install, pytest (48 pass).
  - Booted the server; `/api/state`, `/`, `results.html` and `/api/results` all answered.
  - Stopped the server by PID and deleted the folder.
  - No README step needed fixing.
- **Packaging:** `scripts/package.ps1` (git archive HEAD). Checked: the ZIP unpacks and contains README, src, web, rules, data, results and tests, with no .venv or .env.

## Still assumed

- Every hospital capability, bed count, PM RAHAT flag and unit site; all speeds and delays.
- The 4 state 108 ambulances, their sites and their 10 min activation delay; walking wounded per trip (4).
- The "unstable" share per injury type in the comparison, and the `unstable_only` rule itself (pending clinician review).
- Crash placement (uniform) and the collision mix (not MoRTH 2025). Decision-table cells are not clinically reviewed. Full list: `docs/assumptions.md`.
- No real SMS, traffic control, 108/112 or hospital integration.

## Known failures

- A carriageway that is stated but wrong is not detected.
- With 2 ambulances, going direct costs other crashes up to 8–13 min at p10.
- S2 still leaves 8 of 20 on scene at 150 min even with 6 ambulances.
- The language-model parser is worse than proposing nothing; Claude is not evaluated (no key).
- Chainage may differ by several km from the official km markers beyond the ghat (OSM Missing Link alignment).
- The interchange list is unverified.
- The transfer leg is projected, not animated.
- The demo needs internet for satellite tiles. Without it the globe falls back to the bundled texture.
- Browsers may cache `results.html` / `app.js`: hard-refresh (Ctrl+F5) after pulling.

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

## Failures, fallbacks and honest numbers (third pass, kept for history)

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
- A fresh `git clone` boot was tested on 2026-12-19 (see Done).

## What Vinayak must supply

1. Real hospital capability tags, bed feeds and PM RAHAT list (replace `data/hospitals.json`; `scripts/build_hospitals.py` seeds the assumed ones).
2. `data/crash_zones.json` (format in `docs/formats.md`) and the MoRTH 2025 collision mix.
3. Real NHAI/108 unit base locations, and the state 108 activation delay and availability.
4. A clinician decision on the E3 mode (`drafted` / `unstable_only` / `off`), and a clinician pass over the decision-table cells and a real source for each row (`scripts/build_rules.py` holds the sources; rerun it after edits).
5. Original sources for the knowledge base (`data/knowledge_base.txt`, 39 rules; several are "as summarised in the brief").
6. Confirm the proposed extra fields in `docs/formats.md` (`all_walking`, `major_bleeding`, `burns`, `fracture_suspected`, `conscious`, `ambulance_requested`, `cashless_requested`, `speed_kmh`, `voice_on_line`, `nothing_found`, hospital `general_surgery` and `casualty`).
