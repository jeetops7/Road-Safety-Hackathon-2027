"""
Optional online fallback for the header search: a small proxy to OpenStreetMap Nominatim.

The search works fully offline from ``data/places.json``; the UI calls ``/api/geocode`` only when the local index has
few matches. Nominatim's usage policy is followed: the app identifies itself in the User-Agent (no personal details),
at most one request per second across the whole server, and every answer is cached in ``data/cache/geocode.json``
so a repeated query never goes to the network. Set ``GEOCODE_ONLINE=0`` to turn the proxy off.
Any network failure returns an empty list with ``offline: true``; it never raises.
"""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable, Dict, List

from . import config

URL = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "ExpresswayCrashCommand/1.0 (IITM Road Safety Hackathon proof of concept)"
CACHE_FILE = config.DATA / "cache" / "geocode.json"
MIN_INTERVAL_S = 1.0
TYPES = {"country": "country", "state": "state", "city": "city", "town": "town", "village": "village", "hamlet": "village"}

_lock = threading.Lock()
_last = [0.0]
_cache: Dict[str, Any] = {}
_loaded = [False]


def _fetch(url: str) -> List[Dict[str, Any]]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept-Language": "en"})
    with urllib.request.urlopen(req, timeout=6) as r:
        return json.load(r)


fetch: Callable[[str], List[Dict[str, Any]]] = _fetch   # replaced in tests


def _load() -> None:
    if not _loaded[0]:
        _loaded[0] = True
        try:
            _cache.update(json.loads(CACHE_FILE.read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass


def _save() -> None:
    try:
        CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        CACHE_FILE.write_text(json.dumps(_cache, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def _place(r: Dict[str, Any]) -> Dict[str, Any]:
    kind = TYPES.get(r.get("addresstype") or r.get("type") or "", "landmark")
    parts = [p.strip() for p in str(r.get("display_name", "")).split(",")]
    return {"name": r.get("name") or parts[0], "type": kind, "lat": round(float(r["lat"]), 5), "lon": round(float(r["lon"]), 5),
            "rank": 5, "ctx": ", ".join(parts[1:4]), "source": "nominatim"}


def geocode(q: str, limit: int = 6) -> Dict[str, Any]:
    q = " ".join(q.split())[:120]
    if len(q) < 2:
        return {"query": q, "results": [], "cached": False, "offline": False}
    key = q.lower()
    with _lock:
        _load()
        if key in _cache:
            return {"query": q, "results": _cache[key], "cached": True, "offline": False}
        if os.environ.get("GEOCODE_ONLINE", "1") == "0":
            return {"query": q, "results": [], "cached": False, "offline": True}
        wait = MIN_INTERVAL_S - (time.monotonic() - _last[0])
        if wait > 0:
            time.sleep(wait)                      # held under the lock: one request per second server-wide
        _last[0] = time.monotonic()
        url = URL + "?" + urllib.parse.urlencode({"q": q, "format": "jsonv2", "limit": limit})
        try:
            raw = fetch(url)
        except Exception:  # noqa: BLE001 - offline, DNS failure, timeout, HTTP error: all mean "no online answer"
            return {"query": q, "results": [], "cached": False, "offline": True}
        results = [_place(r) for r in raw if "lat" in r and "lon" in r]
        _cache[key] = results
        _save()
        return {"query": q, "results": results, "cached": False, "offline": False}
