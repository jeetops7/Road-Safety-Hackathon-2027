# decide() latency

1000 calls on a head-on / trapped / 3-casualty case, warm caches, Windows-10-10.0.26300-SP0, Python 3.11.7.
Network and LLM are not involved: the engine is pure Python plus the rules engine.

All decision tables are loaded once at start-up (2 ms, `rules.preload()`) and reused. One native ZEN evaluation costs about 1.5 ms and cannot be reduced from Python; decide() calls it up to 4 times, so ZEN is slower than the pure-Python fallback evaluator. Both give identical decisions (tested).

| evaluator | median ms | p99 ms | max ms |
|---|---|---|---|
| zen, memo cleared before every call (worst case: every table evaluation hits native ZEN) | 14.29 | 47.52 | 105.51 |
| zen, memo on (identical facts re-evaluated, as on a quiet minute) | 0.70 | 1.28 | 5.71 |
| fallback (pure Python) | 0.91 | 1.64 | 3.29 |
