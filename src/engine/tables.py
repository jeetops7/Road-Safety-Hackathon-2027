"""
Fallback decision-table evaluator (~100 lines).

Reads the SAME ``rules/*.json`` (GoRules JDM) and supports only the ``first`` and ``collect``
hit policies and the cell forms the tables use: empty (wildcard), "string", number, true/false,
> >= < <= comparisons, and comma-separated alternatives (OR). It exists so the engine still works
if ``zen-engine`` is missing or misbehaves, and so tests can prove both paths agree.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Tuple

_CMP = re.compile(r"^(>=|<=|>|<|==|=)\s*(-?\d+(?:\.\d+)?)$")


def _split(cell: str) -> List[str]:
    parts, cur, quoted = [], "", False
    for ch in cell:
        if ch == '"':
            quoted = not quoted
        if ch == "," and not quoted:
            parts.append(cur.strip())
            cur = ""
        else:
            cur += ch
    parts.append(cur.strip())
    return [p for p in parts if p]


def _literal(tok: str) -> Any:
    tok = tok.strip()
    if tok.startswith('"') and tok.endswith('"'):
        return tok[1:-1]
    if tok in ("true", "false"):
        return tok == "true"
    try:
        return float(tok) if "." in tok else int(tok)
    except ValueError as exc:
        raise ValueError(f"unsupported expression in fallback evaluator: {tok!r}") from exc


def _test(alt: str, value: Any) -> bool:
    m = _CMP.match(alt)
    if m:
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            return False
        n = float(m.group(2))
        return {">=": value >= n, "<=": value <= n, ">": value > n, "<": value < n, "==": value == n, "=": value == n}[m.group(1)]
    return value == _literal(alt)


def _cell_matches(cell: str, value: Any) -> bool:
    cell = (cell or "").strip()
    if cell in ("", "-"):
        return True
    if value is None:
        return False
    return any(_test(a, value) for a in _split(cell))


class FallbackTable:
    def __init__(self, path: Path) -> None:
        doc = json.loads(path.read_text(encoding="utf-8"))
        node = next(n for n in doc["nodes"] if n["type"] == "decisionTableNode")
        c = node["content"]
        if c["hitPolicy"] not in ("first", "collect"):
            raise ValueError(f"hit policy {c['hitPolicy']!r} not supported by the fallback evaluator")
        self.policy = c["hitPolicy"]
        self.inputs: List[Tuple[str, str]] = [(i["id"], i["field"]) for i in c["inputs"]]
        self.outputs: List[Tuple[str, str]] = [(o["id"], o["field"]) for o in c["outputs"]]
        self.rules = c["rules"]
        self.defaults = doc.get("defaults")

    def evaluate(self, facts: Dict[str, Any]) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for r in self.rules:
            if all(_cell_matches(r.get(cid, ""), facts.get(field)) for cid, field in self.inputs):
                row = {field: _literal(r[oid]) for oid, field in self.outputs if str(r.get(oid, "")).strip()}
                out.append(row)
                if self.policy == "first":
                    break
        return out
