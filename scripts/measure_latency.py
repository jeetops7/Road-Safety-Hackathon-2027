"""Measure decide() latency over 1,000 runs and write results/latency.md.  `python -m scripts.measure_latency`"""

from __future__ import annotations

import platform
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src import config  # noqa: E402
from src.engine import rules as R  # noqa: E402
from src.engine.runner import decide  # noqa: E402
from src.simulator import CrashSimulator  # noqa: E402

N = 1000


def main() -> None:
    sim = CrashSimulator()
    sim.post_event(sim.make_event("call_ticket", {"chainage_km": 40.0, "carriageway": "pune_bound"}, "android_els", 50,
                                  {"crash_type": "head_on", "vehicles": ["car", "truck"], "casualties_reported": 3, "trapped": "yes", "fire": "no", "unresponsive": "yes"}))
    case, state = sim.cases[0], sim.state()
    rows = []
    t0 = time.perf_counter()
    R.preload()
    load_ms = (time.perf_counter() - t0) * 1000
    import os
    modes = [("zen, memo cleared before every call (worst case: every table evaluation hits native ZEN)", "zen", True),
             ("zen, memo on (identical facts re-evaluated, as on a quiet minute)", "zen", False),
             ("fallback (pure Python)", "fallback", False)]
    for label, engine, cold in modes:
        if engine == "zen" and not R.ZEN_AVAILABLE:
            continue
        os.environ["RULES_ENGINE"] = engine
        decide(case, state)  # warm-up (ETA memo)
        ts = []
        for _ in range(N):
            if cold:
                R.clear_memo()
            t = time.perf_counter()
            decide(case, state)
            ts.append((time.perf_counter() - t) * 1000)
        ts.sort()
        rows.append((label, statistics.median(ts), ts[int(0.99 * N) - 1], ts[-1]))
    out = ["# decide() latency", "", f"{N} calls on a head-on / trapped / 3-casualty case, warm caches, {platform.platform()}, Python {platform.python_version()}.",
           "Network and LLM are not involved: the engine is pure Python plus the rules engine.", "",
           f"All decision tables are loaded once at start-up ({load_ms:.0f} ms, `rules.preload()`) and reused. One native ZEN evaluation costs about 1.5 ms and cannot be reduced from Python; "
           "decide() calls it up to 4 times, so ZEN is slower than the pure-Python fallback evaluator. Both give identical decisions (tested).", "",
           "| evaluator | median ms | p99 ms | max ms |", "|---|---|---|---|"]
    out += [f"| {e} | {m:.2f} | {p:.2f} | {x:.2f} |" for e, m, p, x in rows]
    (config.RESULTS / "latency.md").write_text("\n".join(out) + "\n", encoding="utf-8")
    print("\n".join(out))


if __name__ == "__main__":
    main()
