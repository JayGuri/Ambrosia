"""Plain-language briefings built from an analysis's own numbers. Deterministic: every figure is traceable."""

from __future__ import annotations

import datetime
from typing import Any


def _b(headline: str, bullets: list[str], caveats: list[str]) -> dict[str, Any]:
    return {"source": "rules", "headline": headline, "bullets": [b for b in bullets if b], "caveats": caveats}


PLURAL = {"police": "police stations"}


def _ordinal(p: float) -> str:
    n = round(p)
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _names(items: list[dict], n: int = 4) -> str:
    """First n names as a sentence end; names that already end in a period ("Pvt. Ltd.") don't get a second one."""
    return ", ".join(f["name"] for f in items[:n]).rstrip(".") + ("…" if len(items) > n else ".")


def where(place: dict) -> str:
    """"in X" when the analysis was clipped to the place's outline, "around X" when only its bounding box was used."""
    return f"{'in' if place.get('boundary') else 'around'} {place['name']}"


def detection(place: str, stats: dict, severity: str, confidence: dict, depth: dict, patches: list[dict],
              comparison: dict | None) -> dict[str, Any]:
    name = place.split(",")[0]
    if severity == "none":
        head = f"No significant new flooding detected {name}."
    else:
        head = (f"{stats['flood_km2']:,.1f} km² of newly flooded land {name} "
                f"({stats['flood_pct']:.1f}% of observed land): {severity} flooding.")
    bullets = []
    if patches:
        p = patches[0]
        bullets.append(f"The largest flooded patch covers {p['area_km2']:,.1f} km², centred at "
                       f"{p['lat']:.3f}, {p['lon']:.3f}.")
        if len(patches) > 1:
            bullets.append(f"{len(patches)} separate flooded patches are listed, largest first.")
    if severity != "none":
        bullets.append(f"Flooded pixels darkened by {depth['mean_db_drop']:.1f} dB on average ({depth['category']} "
                       "signal); stronger drops usually mean more open, persistent water.")
    if stats["permanent_water_km2"] > 0:
        bullets.append(f"{stats['permanent_water_km2']:,.1f} km² of rivers and lakes that are normally wet were "
                       "excluded from the count.")
    if comparison:
        sign = "more" if comparison["change_pct"] >= 0 else "less"
        bullets.append(f"That is {abs(comparison['change_pct']):.0f}% {sign} flooding than your previous detection "
                       f"of this area ({comparison['previous_flood_km2']:,.1f} km²).")
    bullets.append(f"Confidence: {confidence['level']}. {confidence['reasons'][0]}")
    caveats = ["Radar sees open water. Flooding under dense forest canopy or between tall buildings can be missed.",
               f"Resolution is about {stats['resolution_m']:.0f} m, so features smaller than a few pixels are not mapped."]
    return _b(head, bullets, caveats)


def risk(place: str, unit_label: str, districts: list[dict], caveats: list[str]) -> dict[str, Any]:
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
    wettest = max(districts, key=lambda d: d["rain_72h_mm"] or 0)
    if wettest["rain_72h_mm"]:
        bullets.append(f"Most rain forecast in the next 72 h: {wettest['name']} with {wettest['rain_72h_mm']:.0f} mm.")
    return _b(head, bullets, caveats + [
        "Scores rank relative flood risk from terrain, water history, forecast rain, people and hospitals. "
        "They are not a probability of flooding."])


def lifeline(place: str, summary: dict, facilities: list[dict], types: list[str],
             extra_caveats: list[str] | None = None) -> dict[str, Any]:
    name = place.split(",")[0]
    total, cut, lim = summary["total"], summary["cut_off"], summary["limited"]
    kinds = " and ".join(PLURAL.get(t, t.replace("_", " ") + "s") for t in types[:2]) + (" and more" if len(types) > 2 else "")
    if not cut and not lim:
        head = f"All {total} {kinds} {name} stay reachable by road from the hub."
    else:
        parts = ([f"{cut} of {total} {kinds} {name} {'is' if cut == 1 else 'are'} cut off"] if cut else
                 [f"No {kinds} {name} are cut off"])
        if lim:
            parts.append(f"{lim} {'needs' if lim == 1 else 'need'} a detour of at least 20%")
        head = " and ".join(parts) + "."
    bullets = [f"{summary['roads_blocked_km']:,.1f} km of road run through the flood area and are treated as closed."]
    flooded = [f for f in facilities if f["flooded"]]
    if flooded:
        bullets.append(f"{len(flooded)} {'facility stands' if len(flooded) == 1 else 'facilities stand'} inside the flood area: "
                       + _names(flooded))
    stranded = [f for f in facilities if f["status"] == "cut_off" and not f["flooded"]]
    if stranded:
        bullets.append(f"{len(stranded)} more {'is' if len(stranded) == 1 else 'are'} on dry ground but every road to "
                       f"{'it' if len(stranded) == 1 else 'them'} crosses water: "
                       + _names(stranded))
    worst = max((f for f in facilities if f["status"] == "limited"), key=lambda f: f["detour_factor"] or 0, default=None)
    if worst:
        bullets.append(f"Longest detour: {worst['name']}, {worst['crisis_m'] / 1000:.1f} km instead of "
                       f"{worst['baseline_m'] / 1000:.1f} km ({worst['detour_factor']:.1f}×).")
    return _b(head, bullets, [
        "Any road that touches the flood area is treated as closed. Shallow water that vehicles can drive through "
        "is not distinguished.",
        "Facility locations and roads come from OpenStreetMap and may be incomplete.", *(extra_caveats or [])])


def forecast(place: str, result: dict) -> dict[str, Any]:
    name = place.split(",")[0]
    peak, days = result["peak"], result["days"]
    day = datetime.date.fromisoformat(peak["date"]).strftime("%a %d %b")
    if peak["level"] in ("none", "low"):
        head = f"No strong flood signal around {name} in the next 7 days (peak {peak['probability']:.0%} on {day})."
    else:
        head = f"{peak['level'].capitalize()} flood signal around {name}, peaking {day} at {peak['probability']:.0%}."
    wettest = max(days, key=lambda d: d["precip_72h_mm"])
    bullets = [f"Wettest 3-day spell: {wettest['precip_72h_mm']:.0f} mm by {wettest['date']}."]
    for drv in result["drivers"][:3]:
        verb = "raises" if drv["direction"] == "up" else "lowers"
        bullets.append(f"{drv['label']} ({drv['value']:g} {drv['unit']}, {_ordinal(drv['percentile'])} percentile of "
                       f"non-flood days) {verb} the signal.")
    river = result["river"]
    if river["has_river"]:
        top = max((d for d in days if d["discharge_ratio"] is not None), key=lambda d: d["discharge_ratio"], default=None)
        if top:
            bullets.append(f"River discharge peaks at {top['discharge_ratio']:.1f}× its recent median on {top['date']}.")
    else:
        bullets.append("No modelled river here, so the outlook relies on rain and soil moisture only.")
    return _b(head, bullets, [
        "The percentage ranks how closely conditions match the start of past reported floods. It is not the "
        "chance that a flood will happen.",
        "Built on ECMWF forecasts: uncertainty grows after day 3."])
