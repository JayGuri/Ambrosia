"""Place search ranks areas people analyse above buildings and roads that share the name."""

from app.services import places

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
