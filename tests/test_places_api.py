"""Place index, geocoder proxy, static pages and the E3 reset (UI support endpoints)."""

from __future__ import annotations

import json
import time

import pytest
from fastapi.testclient import TestClient

from src import config, geocode
from src.server import app

PLACES = config.DATA / "places.json"
TYPES = {"country", "state", "city", "town", "village", "landmark"}


@pytest.fixture(scope="module")
def cl():
    return TestClient(app)


@pytest.fixture()
def geo(tmp_path, monkeypatch):
    """A fresh geocoder: empty cache in a temp file, no real network."""
    monkeypatch.setattr(geocode, "CACHE_FILE", tmp_path / "geocode.json")
    monkeypatch.setattr(geocode, "_cache", {})
    monkeypatch.setattr(geocode, "_loaded", [False])
    monkeypatch.setattr(geocode, "_last", [0.0])
    monkeypatch.delenv("GEOCODE_ONLINE", raising=False)
    calls = []

    def fake(url):
        calls.append(url)
        return [{"name": "Lonavala", "display_name": "Lonavala, Maval, Pune, Maharashtra, India", "lat": "18.75", "lon": "73.40",
                 "addresstype": "town"}]
    monkeypatch.setattr(geocode, "fetch", fake)
    return calls


def test_places_json_loads_with_required_fields():
    doc = json.loads(PLACES.read_text(encoding="utf-8"))
    places = doc["places"]
    assert len(places) > 1000
    for p in places:
        assert p["name"] and p["type"] in TYPES
        assert -90 <= p["lat"] <= 90 and -180 <= p["lon"] <= 180
        assert isinstance(p["rank"], (int, float))
    assert [p["rank"] for p in places] == sorted(p["rank"] for p in places)   # rank order, most important first
    names = {(p["name"], p["type"]) for p in places}
    assert ("India", "country") in names and ("Maharashtra", "state") in names and ("Mumbai", "city") in names
    assert ("Lonavala", "town") in names
    # corridor landmarks come from the project's own data files
    assert any(p["type"] == "landmark" and "Toll Plaza" in p["name"] for p in places)
    assert any(p["type"] == "landmark" and p.get("ctx", "").startswith("Hospital") for p in places)
    assert any(p["type"] == "landmark" and "Ghat" in p["name"] for p in places)
    assert all(0 <= p["km"] <= 86 for p in places if "km" in p)
    assert doc["counts"] == {t: sum(1 for p in places if p["type"] == t) for t in doc["counts"]}


def test_api_places_serves_the_file(cl):
    r = cl.get("/api/places")
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/json")
    assert len(r.json()["places"]) == len(json.loads(PLACES.read_text(encoding="utf-8"))["places"])


def test_geocode_maps_and_caches(cl, geo):
    a = cl.get("/api/geocode", params={"q": "Lonavala"}).json()
    assert a["results"] == [{"name": "Lonavala", "type": "town", "lat": 18.75, "lon": 73.4, "rank": 5, "ctx": "Maval, Pune, Maharashtra",
                             "source": "nominatim"}]
    assert not a["cached"] and not a["offline"]
    assert "q=Lonavala" in geo[0]
    b = cl.get("/api/geocode", params={"q": "  lonavala "}).json()
    assert b["cached"] and b["results"] == a["results"] and len(geo) == 1        # second ask never leaves the server
    assert json.loads(geocode.CACHE_FILE.read_text(encoding="utf-8"))["lonavala"] == a["results"]


def test_geocode_offline_returns_empty_without_raising(cl, geo, monkeypatch):
    def boom(url):
        raise OSError("network unreachable")
    monkeypatch.setattr(geocode, "fetch", boom)
    r = cl.get("/api/geocode", params={"q": "Khandala"})
    assert r.status_code == 200 and r.json() == {"query": "Khandala", "results": [], "cached": False, "offline": True}
    assert "khandala" not in geocode._cache                                    # a failure is not cached


def test_geocode_switch_off_and_short_queries(cl, geo, monkeypatch):
    assert cl.get("/api/geocode", params={"q": "a"}).json()["results"] == []
    monkeypatch.setenv("GEOCODE_ONLINE", "0")
    assert cl.get("/api/geocode", params={"q": "Pune"}).json()["offline"] is True
    assert geo == []


def test_geocode_at_most_one_request_per_second(geo):
    t0 = time.monotonic()
    geocode.geocode("place one")
    geocode.geocode("place two")
    assert len(geo) == 2 and time.monotonic() - t0 >= 0.95


def test_geocode_identifies_the_app_without_personal_details():
    ua = geocode.USER_AGENT
    assert ua.startswith("ExpresswayCrashCommand/") and "@" not in ua


def test_reset_restores_default_e3_mode(cl):
    s = cl.post("/api/settings", json={"e3_mode": "drafted"}).json()["settings"]
    assert s["e3_mode"] == "drafted" and s["e3_mode_default"] == "unstable_only"
    s = cl.post("/api/reset").json()["settings"]
    assert s["e3_mode"] == "unstable_only" == config.E3_MODE_DEFAULT


@pytest.mark.parametrize("page", ["/", "/about.html", "/results.html", "/hospital.html", "/tokens.css", "/app.css",
                                  "/vendor/inter/InterVariable.woff2"])
def test_static_pages_served(cl, page):
    assert cl.get(page).status_code == 200


def test_every_page_links_about_and_uses_tokens(cl):
    for page in ["/", "/about.html", "/results.html", "/hospital.html"]:
        html = cl.get(page).text
        assert 'href="tokens.css"' in html and 'href="about.html"' in html
