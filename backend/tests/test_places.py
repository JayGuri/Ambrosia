"""Place search ranks areas people analyse above buildings and roads that share the name."""

import httpx
import pytest

from app.services import http, places
from app.services.http import UpstreamError

POLY = {"type": "Polygon", "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 0]]]}


def test_areas_rank_above_buildings_and_roads():
    items = [
        {"name": "Vashi Plaza", "category": "building", "geojson": POLY, "importance": 0.9},
        {"name": "Vashi Road", "category": "highway", "geojson": {"type": "LineString"}, "importance": 0.8},
        {"name": "Vashi Creek", "category": "waterway", "geojson": {"type": "LineString"}, "importance": 0.5},
        {"name": "Vashi", "category": "place", "geojson": {"type": "Point"}, "importance": 0.3},
        {"name": "Vashi village", "category": "place", "geojson": POLY, "importance": 0.1},
        {"name": "Vashi ward", "category": "boundary", "geojson": POLY, "importance": 0.3},
    ]
    assert [i["name"] for i in sorted(items, key=places.rank)] == \
        ["Vashi ward", "Vashi", "Vashi village", "Vashi Creek", "Vashi Plaza", "Vashi Road"]


def test_exact_name_beats_a_namesake_with_equal_importance():
    from app.services.places import rank
    voshi = {"category": "place", "name": "Voshi", "importance": 0.147, "geojson": {"type": "Polygon"}}
    vashi = {"category": "place", "name": "Vashi", "importance": 0.147, "geojson": {"type": "Point"}}
    station = {"category": "railway", "name": "Vashi", "importance": 0.369}
    assert sorted([voshi, station, vashi], key=lambda i: rank(i, "vashi")) == [vashi, voshi, station]


def test_place_kinds_read_as_everyday_words():
    from app.services.places import plain_kind
    assert plain_kind("county") == "district" and plain_kind("state_district") == "district"
    assert plain_kind("suburb") == "neighbourhood" and plain_kind("city") == "city"


def feature(name, key="place", value="city", lon=74.2, lat=16.7, **extra):
    return {"geometry": {"coordinates": [lon, lat]},
            "properties": {"name": name, "osm_key": key, "osm_value": value, "osm_type": "N", "osm_id": 1,
                           "country": "India", "countrycode": "IN", **extra}}


@pytest.fixture
def upstream(monkeypatch, tmp_path):
    """upstream(photon=..., nominatim=...): each a payload, or None for a service that refuses us."""
    def use(photon=None, nominatim=None):
        def get_json(url, *, service, **kw):
            payload = photon if url.startswith(places.PHOTON) else nominatim
            if payload is None:
                raise UpstreamError(service, "HTTP 629")
            return payload
        monkeypatch.setattr(places, "get_json", get_json)
        monkeypatch.setattr(places, "_last_call", 0.0)
    return use


def test_search_puts_areas_first_and_needs_no_nominatim(upstream):
    upstream(photon={"features": [
        feature("Kolhapur Airport", "aeroway", "aerodrome"),
        feature("Kolhapur"),
        feature("Kolhapur District", "boundary", "administrative", type="county", osm_type="R", osm_id=9,
                state="Maharashtra", extent=[73.7, 17.2, 74.7, 15.7])]})
    city, district, airport = places.search("kolhapur")
    assert (city["name"], district["name"], airport["name"]) == ("Kolhapur", "Kolhapur District", "Kolhapur Airport")
    assert district["bbox"] == [73.7, 15.7, 74.7, 17.2]  # Photon's extent is west, north, east, south
    assert (district["kind"], district["osm_type"], district["osm_id"]) == ("district", "relation", 9)
    assert district["display_name"] == "Kolhapur District, Maharashtra, India"
    w, s, e, n = city["bbox"]  # a point still gets an area to analyse
    assert w < city["lon"] < e and s < city["lat"] < n


NOMINATIM_ITEM = {"name": "Vashi", "display_name": "Vashi, India", "lat": "19", "lon": "73", "osm_id": 5, "category": "place",
                  "osm_type": "node", "type": "suburb", "boundingbox": ["18.9", "19.1", "72.9", "73.1"]}


@pytest.mark.parametrize("photon", [None, {"features": []}])
def test_search_falls_back_to_nominatim(upstream, photon):
    upstream(photon=photon, nominatim=[NOMINATIM_ITEM])
    assert [p["name"] for p in places.search("vashi")] == ["Vashi"]


def test_search_reports_an_outage_when_both_refuse(upstream):
    upstream()
    with pytest.raises(UpstreamError):
        places.search("vashi")


def test_lookup_returns_the_real_outline(upstream):
    upstream(nominatim=[{**NOMINATIM_ITEM, "geojson": POLY}])
    assert places.lookup("node", 5)["boundary"]["type"] == "Polygon"


def test_country_and_facilities_survive_nominatim_refusing(upstream):
    upstream(photon={"features": [feature("Inside", lon=0.5, lat=0.5), feature("Outside", lon=5, lat=5)]})
    assert places.country_iso3(16.7, 74.2) == "IND"
    assert [(a["osm_id"], a["tags"]["name"]) for a in places.amenities([0, 0, 1, 1], "hospital")] == [("n1", "Inside")]


@pytest.mark.parametrize(("retry_after", "calls"), [("3600", 1), ("Wed, 21 Oct 2026 07:28:00 GMT", 2)])
def test_a_long_or_dated_retry_after_never_stalls_or_crashes(monkeypatch, retry_after, calls):
    seen, naps = [], []
    monkeypatch.setattr(http._client, "request",
                        lambda *a, **k: seen.append(1) or httpx.Response(429, headers={"Retry-After": retry_after}))
    monkeypatch.setattr(http.time, "sleep", naps.append)
    with pytest.raises(UpstreamError):
        http.request_json("GET", "https://x.test", service="X", retries=1)
    assert len(seen) == calls and all(n <= http.MAX_WAIT_S for n in naps)
