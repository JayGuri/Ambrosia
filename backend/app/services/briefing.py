"""Plain-language briefings built from an analysis's own numbers. Deterministic: every figure is traceable."""

from __future__ import annotations

import datetime
from typing import Any

BROWSER_WEATHER = "The weather for this run was supplied by the browser of the person who ran it; the server checked "\
                  "that the values are possible, not that they are true."


def _b(headline: str, bullets: list[str], caveats: list[str]) -> dict[str, Any]:
    return {"source": "rules", "headline": headline, "bullets": [b for b in bullets if b], "caveats": caveats}


PLURAL = {"police": "police stations"}


def _d(iso: str) -> str:
    """The one date format briefings use: 'Sat 26 Dec 2026'."""
    return datetime.date.fromisoformat(iso[:10]).strftime("%a %d %b %Y")


def _span(start: str, end: str) -> str:
    s, e = datetime.date.fromisoformat(start), datetime.date.fromisoformat(end)
    return f"{s:%d %b}{f' {s:%Y}' if s.year != e.year else ''} – {e:%d %b %Y}"


def _usual(p: float) -> str:
    """Where a value sits among days that were not followed by a flood, in words a resident can use."""
    return ("far below" if p < 10 else "below" if p < 35 else "about" if p <= 65 else "above" if p <= 90
            else "far above") + " what is usual on days without floods"


def signal(p: float) -> str:
    """The forecast score as a 0-100 signal; never a percentage, which reads as a chance."""
    return f"{round(100 * p)}/100"


def _names(items: list[dict], n: int = 4) -> str:
    """First n names as a sentence end; names that already end in a period ("Pvt. Ltd.") don't get a second one."""
    more = len(items) - n
    return ", ".join(f["name"] for f in items[:n]).rstrip(".") + (f" and {more} more." if more > 0 else ".")


def where(place: dict) -> str:
    """"in X" when the analysis was clipped to the place's outline, "around X" when only its bounding box was used."""
    return f"{'in' if place.get('boundary') else 'around'} {place['name']}"


def detection(place: str, stats: dict, severity: str, confidence: dict, depth: dict, patches: list[dict],
              comparison: dict | None) -> dict[str, Any]:
    name = place.split(",")[0]
    if severity == "none":
        head = f"No significant new flooding detected {name}."
    else:
        head = (f"{stats['flood_km2']:,.1f} km² of newly flooded land {name}, "
                f"{stats['flood_pct']:.1f}% of the land the radar could see. Severity: {severity}.")
    bullets = []
    if patches:
        p = patches[0]
        bullets.append(f"The largest flooded patch covers {p['area_km2']:,.1f} km², centred at "
                       f"{p['lat']:.3f}, {p['lon']:.3f}.")
        if len(patches) > 1:
            bullets.append(f"{len(patches)} separate flooded patches are listed, largest first.")
    if severity != "none":
        bullets.append(f"Flooded ground went {depth['mean_db_drop']:.1f} dB darker on radar on average ({depth['category']} "
                       "drop). A stronger drop usually means open, standing water; it is not a depth in metres.")
    if stats["permanent_water_km2"] > 0:
        bullets.append(f"{stats['permanent_water_km2']:,.1f} km² of rivers and lakes that are normally wet were "
                       "excluded from the count.")
    if comparison:
        sign = "more" if comparison["change_pct"] >= 0 else "less"
        bullets.append(f"That is {abs(comparison['change_pct']):.0f}% {sign} flooding than your previous detection "
                       f"of this area ({comparison['previous_flood_km2']:,.1f} km²).")
    bullets.append(f"Confidence: {confidence['level']}. {confidence['reasons'][0]}")
    caveats = ["Treat the area as a minimum. Checked against hand-drawn maps of 10 floods, about 4 in 5 pixels marked as "
               "flood were right, but only about 2 in 5 newly flooded pixels were found: radar misses shallow water and "
               "water under plants or between buildings.",
               f"Resolution is about {stats['resolution_m']:.0f} m, so features smaller than a few pixels are not mapped.",
               "The result depends on the periods chosen: water that has started to recede, or a reference period that "
               "was already wet, lowers it. Compare runs that use the same periods."]
    return _b(head, bullets, caveats)


def risk(place: str, unit_label: str, districts: list[dict], caveats: list[str],
         rain_window: dict | None = None) -> dict[str, Any]:
    name = place.split(",")[0]
    if not districts:
        return _b(f"No {unit_label}s could be scored {name}.", [], caveats)
    top = districts[0]
    head = f"{top['name']} is the highest-risk {unit_label} {name}: score {top['score']:.0f} of 100 ({top['level']})."
    counts: dict[str, int] = {}
    for d in districts:
        counts[d["level"]] = counts.get(d["level"], 0) + 1
    order = ["severe", "high", "moderate", "low", "none"]
    bullets = [", ".join(f"{counts[lv]} {lv}" for lv in order if lv in counts) + f" across {len(districts)} {unit_label}s."]
    if top["drivers"]:
        bullets.append(f"{top['name']}: " + "; ".join(top["drivers"][:3]) + ".")
    if len(districts) > 1:
        nxt = ", ".join(f"{d['name']} ({d['score']:.0f})" for d in districts[1:4])
        bullets.append(f"Next highest: {nxt}.")
    if rain_window:
        span = _span(rain_window["start"], rain_window["end"])
        if top.get("rain_points"):
            bullets.append(f"Forecast rain for {span} adds {top['rain_points']} of {top['name']}'s {top['score']} points; "
                           f"the other {top['structural']} come from terrain, flood history, people and hospitals.")
        else:
            bullets.append(f"Little rain is forecast for {span}, so these scores are almost entirely terrain, flood "
                           "history, people and hospitals. A wet spell would raise them.")
        wettest = max(districts, key=lambda d: d["rain_72h_mm"] or 0)
        if wettest["rain_72h_mm"]:
            bullets.append(f"Most rain forecast for {span}: {wettest['name']} with {wettest['rain_72h_mm']:.0f} mm.")
    return _b(head, bullets, caveats + [
        "Scores rank flood risk within this area from terrain, flood history, forecast rain, people and hospitals. "
        "They are not a chance of flooding, and \"low\" means lowest here, not safe."])


def lifeline(place: str, summary: dict, facilities: list[dict], types: list[str],
             extra_caveats: list[str] | None = None, scenario_km: float | None = None,
             reopen: list[dict] | None = None) -> dict[str, Any]:
    name = place.split(",")[0]
    total, cut, lim = summary["total"], summary["cut_off"], summary["limited"]
    found = {t: v["total"] for t, v in (summary.get("by_type") or {}).items()}
    types = sorted(found, key=found.get, reverse=True) or types  # name what is there, most common first
    kinds = (", " if len(types) > 2 else " and ").join(PLURAL.get(t, t.replace("_", " ") + "s") for t in types[:2])
    kinds += " and more" if len(types) > 2 else ""
    if not cut and not lim:
        head = f"All {total} {kinds} {name} stay reachable by road from the hub."
    else:
        parts = ([f"{cut} of {total} {kinds} {name} {'is' if cut == 1 else 'are'} cut off"] if cut else
                 [f"No {kinds} {name} are cut off"])
        if lim:
            parts.append(f"{lim} {'needs' if lim == 1 else 'need'} a detour of at least 20%")
        head = " and ".join(parts) + "."
    area = "flood area"
    if scenario_km is not None:  # a drawn circle: say it is a what-if, in the headline itself
        area = "circle"
        head = head.replace(f" {name}", "", 1)  # the place is named once, in the scenario clause
        head = f"Scenario: if a {scenario_km:.1f} km circle {name} were flooded, " + head[0].lower() + head[1:]
        head = head.replace(" are cut off", " would be cut off").replace(" is cut off", " would be cut off") \
            .replace(" stay reachable", " would stay reachable").replace(" need a detour", " would need a detour") \
            .replace(" needs a detour", " would need a detour")
    bullets = [f"{summary['roads_blocked_km']:,.1f} km of road run through the {area} and are treated as closed."]
    by = summary.get("by_type") or {}
    noun = lambda t, n: t.replace("_", " ") if n == 1 else PLURAL.get(t, t.replace("_", " ") + "s")  # noqa: E731
    hit = [f"{v['cut_off']} of {v['total']} {noun(t, v['total'])}" for t, v in by.items() if v["cut_off"]]
    if len(by) > 1 and hit:
        bullets.append("Cut off by type: " + ", ".join(hit) + ".")
    flooded = [f for f in facilities if f["flooded"]]
    if flooded:
        bullets.append(f"{len(flooded)} {'facility stands' if len(flooded) == 1 else 'facilities stand'} inside the {area}: "
                       + _names(flooded))
    stranded = [f for f in facilities if f["status"] == "cut_off" and not f["flooded"]]
    if stranded:
        bullets.append(f"{len(stranded)} more {'is' if len(stranded) == 1 else 'are'} on dry ground but every road to "
                       f"{'it' if len(stranded) == 1 else 'them'} crosses water: "
                       + _names(stranded))
    if reopen:
        first, back = reopen[0], reopen[0]["reconnects"]
        bullets.append(f"Reopen first: {first['flooded_m']:,} m of flooded road on {' and '.join(first['roads'][:2])}. "
                       f"That alone reconnects {_names(back)}")
    worst = max((f for f in facilities if f["status"] == "limited"), key=lambda f: f["detour_factor"] or 0, default=None)
    if worst:
        bullets.append(f"Longest detour: {worst['name']}, {worst['crisis_m'] / 1000:.1f} km instead of "
                       f"{worst['baseline_m'] / 1000:.1f} km ({worst['detour_factor']:.1f}×).")
    return _b(head, bullets, [
        ("Any road inside the what-if circle is treated as closed." if scenario_km is not None else
         "Any road that touches the flood area is treated as closed. Shallow water that vehicles can drive through "
         "is not distinguished."),
        "Facility locations and roads come from OpenStreetMap and may be incomplete.", *(extra_caveats or [])])


def forecast(place: str, result: dict) -> dict[str, Any]:
    name = place.split(",")[0]
    peak, days = result["peak"], result["days"]
    day = _d(peak["date"])
    if peak["level"] in ("none", "low"):
        head = f"No strong flood signal around {name} in the next 7 days (highest {signal(peak['probability'])} on {day})."
    else:
        head = f"{peak['level'].capitalize()} flood signal around {name}, highest on {day} at {signal(peak['probability'])}."
    wettest = max(days, key=lambda d: d["precip_72h_mm"])
    bullets = [f"Wettest 3-day spell: {wettest['precip_72h_mm']:.0f} mm by {_d(wettest['date'])}."
               if wettest["precip_72h_mm"] >= 1 else "No meaningful rain is forecast in the next 7 days."]
    # A few model effects run against intuition ("far above usual ... lowers the signal"). They stay in the report's
    # full driver table; the short briefing lists the ones that explain the headline.
    plain = [d for d in result["drivers"]
             if not (d["percentile"] > 65 and d["direction"] == "down" or d["percentile"] < 35 and d["direction"] == "up")]
    for drv in plain[:3]:
        verb = "raises" if drv["direction"] == "up" else "lowers"
        bullets.append(f"{drv['label']}: {drv['value']:g} {drv['unit']}, {_usual(drv['percentile'])}. This {verb} the signal.")
    river = result["river"]
    if river["has_river"]:
        top = max((d for d in days if d["discharge_ratio"] is not None), key=lambda d: d["discharge_ratio"], default=None)
        if top:
            bullets.append(f"River flow peaks at {top['discharge_ratio']:.1f}× its recent median on {_d(top['date'])}.")
    else:
        bullets.append("No modelled river here, so the outlook relies on rain and soil moisture only.")
    return _b(head, bullets, [
        "The flood signal (0 to 100) measures how closely conditions match the start of past reported floods. "
        "It is not the chance that a flood will happen.",
        "Built on ECMWF forecasts: uncertainty grows after day 3."])
