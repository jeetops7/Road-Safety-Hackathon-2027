"""
Evaluation of the optional report parser (field-level accuracy on 30 messy reports).

    python -m src.evaluate                 # every backend that is available here
    python -m src.evaluate --backend claude

The parser only proposes fields for the operator to confirm; it never touches the rules engine.
Offline ("rules") returns no fields by design (structured form only), so its score is the do-nothing
baseline. Backends that need a key or a local model are reported as NOT RUN when unavailable.
Writes results/parser_eval.md.
"""

from __future__ import annotations

import argparse
import json
import os
import urllib.request

from . import config
from .agent import FIELDS, ReportParser

CASES = config.DATA / "parser_eval.json"
DEFAULTS = {"crash_type": "unknown", "vehicles": "unknown", "casualties_reported": "unknown"}  # not stated = "unknown"


def expected_for(exp: dict) -> dict:
    return {k: exp.get(k, DEFAULTS.get(k, "unknown")) for k in FIELDS}


def norm(v):
    """'unknown', None and an empty list all mean 'not stated'."""
    return "unknown" if v in (None, [], "", "unknown") else v


def score(got: dict, exp: dict) -> dict:
    ok = {}
    for k in FIELDS:
        g, e = norm(got.get(k, "unknown")), norm(exp[k])
        ok[k] = (sorted(g) == sorted(e)) if isinstance(g, list) and isinstance(e, list) else g == e
    return ok


def available(backend: str) -> tuple[bool, str]:
    if backend == "rules":
        return True, ""
    if backend == "claude":
        return (bool(os.environ.get("ANTHROPIC_API_KEY")), "ANTHROPIC_API_KEY not set")
    try:
        urllib.request.urlopen("http://localhost:11434/api/tags", timeout=2)
        return True, ""
    except Exception:  # noqa: BLE001
        return False, "no Ollama server on localhost:11434"


def run(backend: str) -> dict:
    cases = json.loads(CASES.read_text(encoding="utf-8"))["cases"]
    per_field = {k: 0 for k in FIELDS}
    exact = 0
    for c in cases:
        got = ReportParser(backend).parse(c["text"])["fields"]
        ok = score(got, expected_for(c["expected"]))
        for k, v in ok.items():
            per_field[k] += v
        exact += all(ok.values())
    n = len(cases)
    return {"backend": backend, "n": n, "exact": exact / n, "field_accuracy": sum(per_field.values()) / (n * len(FIELDS)),
            "per_field": {k: v / n for k, v in per_field.items()}}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--backend")
    args = ap.parse_args()
    lines = ["# Report parser evaluation", "", "30 hand-written reports (English, Hinglish, Marathi). Field-level accuracy over "
             f"{len(FIELDS)} fields; unstated fields must come back `unknown` (no guessing). SIMULATED text.", "",
             "| backend | status | all fields correct | field accuracy |", "|---|---|---|---|"]
    detail = []
    results = {}
    for b in (args.backend.split(",") if args.backend else ["rules", "claude", "ollama"]):
        ok, why = available(b)
        if not ok:
            lines.append(f"| {b} | NOT RUN: {why} | n/a | n/a |")
            continue
        r = run(b)
        results[b] = r
        label = {"ollama": f"ollama ({os.getenv('OLLAMA_MODEL', 'llama3.1')})", "claude": f"claude ({os.getenv('ANTHROPIC_MODEL', 'claude-sonnet-5-5')})"}.get(b, "rules (Offline)")
        lines.append(f"| {label} | run | {r['exact']:.0%} | {r['field_accuracy']:.0%} |")
        detail.append(f"\n**{label} per field:** " + ", ".join(f"{k} {v:.0%}" for k, v in r["per_field"].items()))
    lines += detail
    if "rules" in results:
        base = results["rules"]
        for b, r in results.items():
            if b == "rules":
                continue
            d = r["field_accuracy"] - base["field_accuracy"]
            better = [k for k in FIELDS if r["per_field"][k] > base["per_field"][k] + 1e-9]
            worse = [k for k in FIELDS if r["per_field"][k] < base["per_field"][k] - 1e-9]
            lines += ["", f"**{b} vs the propose-nothing baseline:** field accuracy {r['field_accuracy']:.0%} vs {base['field_accuracy']:.0%} ({d:+.0%}); "
                      f"all-fields-correct {r['exact']:.0%} vs {base['exact']:.0%}. Better on: {', '.join(better) or 'none'}. Worse on: {', '.join(worse) or 'none'}. "
                      + ("It BEATS the baseline." if d > 0 else "It does NOT beat the baseline.")]
    lines += ["", "Offline (`rules`) proposes nothing, so its score is simply the share of fields whose correct answer is `unknown`/empty; "
              "it is a floor, not a parser. Scoring: `unknown` (or an empty list) is correct exactly when the field is not stated in the report. The decision engine never depends on this parser."]
    text = "\n".join(lines) + "\n"
    (config.RESULTS / "parser_eval.md").write_text(text, encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
