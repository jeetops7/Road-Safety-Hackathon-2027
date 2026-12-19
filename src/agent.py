"""
Report parser (the ONLY place an LLM is allowed).

An LLM may turn a messy free-text crash report (English, Hinglish, Marathi transliteration) into the structured
``call_ticket`` fields. It never decides anything: the parsed fields are shown to the operator for confirmation
before an event is posted, and the decision engine (``src/engine``) never imports this module.

Kept from LogiFlow Sentinel (our own earlier project): the LangGraph wiring and the pluggable chat model
(Claude / Ollama / offline). Offline mode does no parsing: the operator fills the structured form.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Dict, List, Optional, TypedDict

from dotenv import load_dotenv
from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph

from .rag import ROOT

load_dotenv(ROOT / ".env")

BACKENDS = ["rules", "claude", "ollama"]  # "rules" = Offline: structured form only
CRASH_TYPES = ["head_on", "rear_end", "side", "rollover", "pedestrian", "run_off", "unknown"]
TRI_FIELDS = ["trapped", "fire", "unresponsive", "all_walking", "major_bleeding", "burns", "fracture_suspected", "conscious"]
FIELDS = ["crash_type", "vehicles", "casualties_reported"] + TRI_FIELDS

SYSTEM_PROMPT = f"""You extract structured fields from a highway crash report written by a caller or operator.
The text may be English, Hindi, Hinglish or Marathi in Latin letters. Return ONLY one JSON object with exactly these keys:
crash_type: one of {CRASH_TYPES}
vehicles: list of strings from [car, truck, bus, two_wheeler, auto, tempo, tanker, pedestrian], or "unknown"
casualties_reported: integer number of hurt/injured people, or "unknown"
{', '.join(TRI_FIELDS)}: each "yes", "no" or "unknown"

THE ONE RULE: any field the text does not EXPLICITLY state is "unknown".
- Do not infer. A crash does not mean someone is conscious, walking, bleeding, trapped or burnt.
- "conscious" is yes/no only if the text says the person is awake/talking or not responding. "all_walking" is yes only if the text says everyone is walking/out and fine.
- vehicles: name only vehicles the text mentions; if none, "unknown".
- casualties_reported: a number only if the text gives a count of hurt people ("two injured", "one man trapped" = 1, "nobody hurt" = 0); otherwise "unknown".
- crash_type: only if the text describes how the vehicles hit (head-on, from behind, overturned, left the road, hit a pedestrian); otherwise "unknown".
When in doubt, "unknown". No prose, no markdown, JSON only."""


class ParseState(TypedDict):
    text: str
    raw: str
    fields: Dict[str, Any]


def default_backend() -> str:
    """Demo default is Offline (structured form). In results/parser_eval.md no language model run so far beats the
    propose-nothing baseline (llama3.2: 50% vs 69% field accuracy), so a model is used only when asked for with LLM_BACKEND."""
    forced = os.getenv("LLM_BACKEND")
    return forced if forced in BACKENDS else "rules"


def _make_llm(backend: str):
    if backend == "claude":
        from langchain_anthropic import ChatAnthropic
        return ChatAnthropic(model=os.getenv("ANTHROPIC_MODEL", "claude-sonnet-5-5"), temperature=0, max_tokens=500)
    if backend == "ollama":
        from langchain_ollama import ChatOllama
        return ChatOllama(model=os.getenv("OLLAMA_MODEL", "llama3.1"), temperature=0)
    return None


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    return " ".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text").strip()


def clean_fields(obj: Dict[str, Any]) -> Dict[str, Any]:
    """Validate whatever the model returned; anything invalid becomes unknown. Never raises."""
    out: Dict[str, Any] = {}
    ct = str(obj.get("crash_type", "unknown")).lower().replace("-", "_").replace(" ", "_")
    out["crash_type"] = ct if ct in CRASH_TYPES else "unknown"
    v = obj.get("vehicles", "unknown")
    out["vehicles"] = ([str(x).lower() for x in v][:6] or "unknown") if isinstance(v, list) else "unknown"
    try:
        out["casualties_reported"] = max(0, int(obj.get("casualties_reported")))
    except (TypeError, ValueError):
        out["casualties_reported"] = "unknown"  # not stated (or not a number): never guess 0
    for k in TRI_FIELDS:
        val = str(obj.get(k, "unknown")).lower()
        out[k] = val if val in ("yes", "no", "unknown") else "unknown"
    return out


def build_graph(backend: str):
    llm = _make_llm(backend)

    def parse(state: ParseState) -> Dict[str, Any]:
        msg = llm.invoke([SystemMessage(SYSTEM_PROMPT), HumanMessage(state["text"])])
        raw = _text(msg.content)
        m = re.search(r"\{.*\}", raw, re.S)
        try:
            fields = clean_fields(json.loads(m.group(0))) if m else clean_fields({})
        except json.JSONDecodeError:
            fields = clean_fields({})
        return {"raw": raw, "fields": fields}

    g = StateGraph(ParseState)
    g.add_node("parse", parse)
    g.add_edge(START, "parse")
    g.add_edge("parse", END)
    return g.compile()


class ReportParser:
    def __init__(self, backend: Optional[str] = None) -> None:
        self.backend = backend or default_backend()

    def parse(self, text: str) -> Dict[str, Any]:
        """Returns {'backend', 'fields', 'shown_to_operator': True, 'note'}. Fields are PROPOSALS for the operator to confirm."""
        if self.backend == "rules" or not text.strip():
            return {"backend": "rules", "fields": {}, "shown_to_operator": True,
                    "note": "Offline mode: free text is not parsed. Fill in the structured form."}
        try:
            out = build_graph(self.backend).invoke({"text": text, "raw": "", "fields": {}})
            return {"backend": self.backend, "fields": out["fields"], "shown_to_operator": True,
                    "note": "Parsed by a language model. Check every field before dispatch."}
        except Exception as exc:  # noqa: BLE001  missing key, model not running...
            return {"backend": self.backend, "fields": {}, "shown_to_operator": True,
                    "note": f"Parser unavailable ({type(exc).__name__}); fill in the structured form."}
