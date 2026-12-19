# Report parser evaluation

30 hand-written reports (English, Hinglish, Marathi). Field-level accuracy over 11 fields; unstated fields must come back `unknown` (no guessing). SIMULATED text.

| backend | status | all fields correct | field accuracy |
|---|---|---|---|
| rules (Offline) | run | 7% | 69% |
| ollama (llama3.2:latest) | run | 3% | 50% |
| claude | NOT RUN: no ANTHROPIC_API_KEY | n/a | n/a |

**rules (Offline) per field:** crash_type 47%, vehicles 20%, casualties_reported 23%, trapped 77%, fire 77%, unresponsive 77%, all_walking 87%, major_bleeding 87%, burns 93%, fracture_suspected 90%, conscious 83%

**ollama (llama3.2:latest) per field:** crash_type 63%, vehicles 60%, casualties_reported 77%, trapped 30%, fire 50%, unresponsive 53%, all_walking 37%, major_bleeding 60%, burns 37%, fracture_suspected 60%, conscious 27%

**ollama vs the propose-nothing baseline:** field accuracy 50% vs 69% (-19%); all-fields-correct 3% vs 7%. Better on: crash_type, vehicles, casualties_reported. Worse on: trapped, fire, unresponsive, all_walking, major_bleeding, burns, fracture_suspected, conscious. It does NOT beat the baseline.

Offline (`rules`) proposes nothing, so its score is simply the share of fields whose correct answer is `unknown`/empty; it is a floor, not a parser. Scoring: `unknown` (or an empty list) is correct exactly when the field is not stated in the report. The decision engine never depends on this parser.

Run note (2026-12-18): prompt changed so any field not explicitly stated must be `unknown`. Command: `OLLAMA_MODEL=llama3.2:latest python -m src.evaluate --backend rules,ollama`, local Ollama server, CPU only. A spot check of 8 reports showed the model still answers `no` for most unstated yes/no fields (for example `burns: no` 5 of 8, `all_walking: no` 5 of 8). The previous prompt scored 68 %. The stricter prompt scored 50 %: it helped crash type, vehicles and casualty count, and hurt the yes/no fields. Because no model run beats proposing nothing, the demo default is now Offline (structured form); set `LLM_BACKEND` to use a model. This file was restored from the run's printed output after an offline-only re-run overwrote it.
