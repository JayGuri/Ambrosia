"""Plain-language briefings built from an analysis's own numbers. Deterministic: every figure is traceable."""

from __future__ import annotations

from typing import Any


def _b(headline: str, bullets: list[str], caveats: list[str]) -> dict[str, Any]:
    return {"source": "rules", "headline": headline, "bullets": [b for b in bullets if b], "caveats": caveats}


def detection(place: str, stats: dict, severity: str, confidence: dict, depth: dict, patches: list[dict],
              comparison: dict | None) -> dict[str, Any]:
    name = place.split(",")[0]
    if severity == "none":
        head = f"No significant new flooding detected around {name}."
    else:
        head = (f"{stats['flood_km2']:,.1f} km² of newly flooded land around {name} "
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
