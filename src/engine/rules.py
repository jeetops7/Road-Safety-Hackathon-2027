"""
Loads ``rules/*.json`` and evaluates them with GoRules ZEN, or with the fallback evaluator
(``src/engine/tables.py``) when ``zen-engine`` is missing, fails, or ``RULES_ENGINE=fallback`` is set.
Both paths take the same facts and return the same list of output rows.
"""

from __future__ import annotations

import copy
import json
import os
from functools import lru_cache
from typing import Any, Dict, List, Optional

from .. import config
from .tables import FallbackTable

TABLES = ("triage", "provisional", "escalation", "hospital_needs")

try:  # zen-engine is the primary evaluator
    import zen as _zen

    _ENGINE = _zen.ZenEngine()
    ZEN_AVAILABLE = True
except Exception:  # noqa: BLE001  (missing wheel, platform issue...)
    _zen = None
    _ENGINE = None
    ZEN_AVAILABLE = False


@lru_cache(maxsize=None)
def _zen_decision(name: str):
    return _ENGINE.create_decision((config.RULES / f"{name}.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=None)
def _fallback(name: str) -> FallbackTable:
    return FallbackTable(config.RULES / f"{name}.json")


@lru_cache(maxsize=None)
def defaults(name: str) -> Optional[Dict[str, Any]]:
    return json.loads((config.RULES / f"{name}.json").read_text(encoding="utf-8")).get("defaults")


def active_engine() -> str:
    if os.environ.get("RULES_ENGINE", "").lower() == "fallback" or not ZEN_AVAILABLE:
        return "fallback"
    return "zen"


TABLES = ("triage", "provisional", "escalation", "hospital_needs")
_MEMO: Dict[Any, List[Dict[str, Any]]] = {}
_MEMO_MAX = 4096


def preload() -> None:
    """Load every decision table once (ZEN decision objects and fallback tables) so the first request pays no parse cost. Called at start-up."""
    for t in TABLES:
        _fallback(t)
        defaults(t)
        if ZEN_AVAILABLE:
            _zen_decision(t)


def clear_memo() -> None:
    _MEMO.clear()


def evaluate(name: str, facts: Dict[str, Any], engine: Optional[str] = None) -> List[Dict[str, Any]]:
    """Evaluate one decision table. Returns the list of matching rows (collect) or 0/1 rows (first).
    A table is a pure function of its facts, so ZEN results are memoised (one native ZEN call costs about 1.5 ms)."""
    engine = engine or active_engine()
    if engine == "zen":
        key = (name, json.dumps(facts, sort_keys=True, default=str))
        hit = _MEMO.get(key)
        if hit is not None:
            return copy.deepcopy(hit)
        try:
            res = _zen_decision(name).evaluate(facts)["result"]
            rows = res if isinstance(res, list) else ([res] if res else [])
            if len(_MEMO) >= _MEMO_MAX:
                _MEMO.clear()
            _MEMO[key] = copy.deepcopy(rows)
            return rows
        except Exception:  # noqa: BLE001  zen misbehaved: fall through to the fallback evaluator
            pass
    return _fallback(name).evaluate(facts)
