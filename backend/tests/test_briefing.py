"""Briefing wording rules from review round 1: scenarios read as what-ifs, numbers agree across views."""

from app.services import briefing, risk


def _fac(name, t, status, flooded=False):
    return {"name": name, "type": t, "status": status, "flooded": flooded, "detour_factor": None,
            "crisis_m": None, "baseline_m": 1000}


SUMMARY = {"total": 3, "cut_off": 2, "limited": 0, "accessible": 1, "roads_blocked_km": 4.2,
           "by_type": {"hospital": {"total": 1, "cut_off": 1, "limited": 0},
                       "school": {"total": 2, "cut_off": 1, "limited": 0}}}
FACS = [_fac("A", "hospital", "cut_off", True), _fac("B", "school", "cut_off"), _fac("C", "school", "accessible")]


def test_circle_lifeline_reads_as_a_scenario():
    b = briefing.lifeline("around Vashi", SUMMARY, FACS, ["hospital", "school"], scenario_km=1.1)
    assert b["headline"].startswith("Scenario: if a 1.1 km circle around Vashi were flooded, ")
    assert b["headline"].count("Vashi") == 1 and "would be cut off" in b["headline"] and " are cut off" not in b["headline"]
    assert any("inside the circle" in x for x in b["bullets"])
    assert "Cut off by type: 1 of 1 hospital, 1 of 2 schools." in b["bullets"]


def test_detection_lifeline_is_not_a_scenario():
    b = briefing.lifeline("in Vashi", SUMMARY, FACS, ["hospital", "school"])
    assert not b["headline"].startswith("Scenario") and "are cut off" in b["headline"]


def test_risk_scores_add_up_and_round_once():
    m = {"low_lying_pct": 30, "water_recurrence_pct": 4, "population": 200_000, "area_km2": 300,
         "built_pct": 8, "pop_low_share": 0.35}
    s = risk.score(m, 90, 2)
    assert isinstance(s["score"], int) and s["structural"] + s["rain_points"] == s["score"]
    assert s["level"] == risk.level_for(s["score"])
    d = {"id": "1", "name": "Shirol", **s, "rain_72h_mm": 90}
    b = briefing.risk("in Kolhapur", "subdistrict", [d], [], {"start": "2026-12-22", "end": "2026-12-24"})
    assert f"score {s['score']} of 100" in b["headline"]
    assert any(f"adds {s['rain_points']} of Shirol's {s['score']} points" in x and "22 Dec – 24 Dec 2026" in x
               for x in b["bullets"])
    assert any("not safe" in c for c in b["caveats"])


def test_forecast_briefing_leaves_out_drivers_that_contradict_themselves():
    drv = {"label": "Wettest day in last 7", "value": 56.5, "unit": "mm"}
    out = {"peak": {"date": "2026-12-24", "probability": 0.47, "level": "moderate"},
           "days": [{"date": "2026-12-24", "precip_72h_mm": 120.0, "discharge_ratio": None}],
           "drivers": [{**drv, "percentile": 98, "direction": "down"}, {**drv, "label": "Rain, last 3 days", "percentile": 97, "direction": "up"}],
           "river": {"has_river": False}}
    text = " ".join(briefing.forecast("Makassar", out)["bullets"])
    assert "Rain, last 3 days" in text and "raises" in text
    assert "Wettest day in last 7" not in text and "lowers" not in text
