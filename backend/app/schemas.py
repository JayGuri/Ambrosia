"""Request schemas for analyses (ARCHITECTURE.md §4). Validation errors surface as 422 with per-field messages."""

from __future__ import annotations

import itertools
import math
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal

import shapely
from pydantic import BaseModel, Field, field_validator, model_validator
from shapely.geometry import box, mapping, shape

SENTINEL1_START = date(2015, 1, 1)
LIMITS_KM2 = {"detection": 25_000, "risk": 400_000, "lifeline": 3_600}


def bbox_area_km2(b: list[float]) -> float:
    w, s, e, n = b
    return abs(e - w) * 111.32 * abs(n - s) * 111.32 * math.cos(math.radians((s + n) / 2))


class BBoxPlace(BaseModel):
    name: str = Field(min_length=1, max_length=300)
    bbox: list[float] = Field(min_length=4, max_length=4)
    osm_type: str | None = None
    osm_id: int | None = None
    country: str | None = Field(default=None, pattern=r"^[A-Z]{2}$")  # ISO 3166-1, spares a lookup
    boundary: dict[str, Any] | None = None  # GeoJSON (Multi)Polygon; analyses are clipped to it when present

    @field_validator("boundary")
    @classmethod
    def _boundary(cls, g: dict[str, Any] | None) -> dict[str, Any] | None:
        if g is None:
            return None
        if g.get("type") not in ("Polygon", "MultiPolygon"):
            return None  # a point or line place has no area to clip to; the bbox is used
        try:
            geom = shape(g)
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            raise ValueError("Boundary is not valid GeoJSON.") from exc
        if shapely.get_num_coordinates(geom) > 5000:
            raise ValueError("Boundary is too detailed (more than 5,000 points).")
        # Reject rather than repair: buffer(0)/make_valid have unbounded cost and can multiply vertices. Outlines
        # from /places are simplified with topology preserved, so a valid client never hits this.
        if not geom.is_valid:
            raise ValueError("Boundary polygon is self-intersecting or otherwise invalid.")
        if geom.is_empty:
            raise ValueError("Boundary has no area.")
        return mapping(geom)

    @model_validator(mode="after")
    def _boundary_in_bbox(self) -> BBoxPlace:
        if self.boundary is not None and not shape(self.boundary).intersects(box(*self.bbox)):
            raise ValueError("Boundary does not overlap the bounding box.")
        return self

    def area_geom(self):
        """The analysed area: the boundary clipped to the bbox, or the bbox itself."""
        b = box(*self.bbox)
        return shape(self.boundary).intersection(b) if self.boundary else b

    @field_validator("bbox")
    @classmethod
    def _valid(cls, b: list[float]) -> list[float]:
        w, s, e, n = b
        if not (-180 <= w < e <= 180 and -90 <= s < n <= 90):
            raise ValueError("Bounding box must be [west, south, east, north] with west < east and south < north.")
        if bbox_area_km2(b) < 1:
            raise ValueError("Area is too small — pick a town, district or region.")
        return [round(v, 6) for v in b]

    @property
    def center(self) -> tuple[float, float]:
        w, s, e, n = self.bbox
        return (s + n) / 2, (w + e) / 2


class LatLon(BaseModel):
    lat: float = Field(ge=-85, le=85)
    lon: float = Field(ge=-180, le=180)


class PointPlace(BaseModel):
    name: str = Field(min_length=1, max_length=300)
    lat: float = Field(ge=-85, le=85)
    lon: float = Field(ge=-180, le=180)


class Window(BaseModel):
    start: date
    end: date

    @model_validator(mode="after")
    def _order(self) -> Window:
        days = (self.end - self.start).days + 1
        if days < 6 or days > 60:
            raise ValueError("Each date window must span 6–60 days.")
        return self


def _limit(kind: str, place: BBoxPlace) -> None:
    area = bbox_area_km2(place.bbox)
    if area > LIMITS_KM2[kind]:
        raise ValueError(f"Area is {area:,.0f} km²; {kind} supports up to {LIMITS_KM2[kind]:,} km². "
                         "Choose a smaller region (a district rather than a state).")


class DetectionParams(BaseModel):
    place: BBoxPlace
    pre: Window
    post: Window

    @model_validator(mode="after")
    def _rules(self) -> DetectionParams:
        _limit("detection", self.place)
        if self.pre.end >= self.post.start:
            raise ValueError("The 'before' window must end before the 'after' window starts.")
        if self.pre.start < SENTINEL1_START:
            raise ValueError("Sentinel-1 data starts in 2015 — choose later dates.")
        if self.post.end > date.today() + timedelta(days=1):
            raise ValueError("The 'after' window cannot be in the future.")
        return self


class WeatherDay(BaseModel):
    date: date
    precip_mm: float | None = Field(None, ge=0, le=2000)
    sm1: float | None = Field(None, ge=0, le=1)
    sm2: float | None = Field(None, ge=0, le=1)
    discharge: float | None = Field(None, ge=0, le=500_000)


class PointWeather(BaseModel):
    """Weather the visitor's browser fetched from Open-Meteo. Untrusted: it is bounded here and labelled in the report."""

    days: list[WeatherDay] = Field(min_length=35, max_length=45)
    elevation_m: float = Field(ge=-500, le=9000)

    @model_validator(mode="after")
    def _daily_and_current(self) -> PointWeather:
        d = [x.date for x in self.days]
        if any(b - a != timedelta(days=1) for a, b in itertools.pairwise(d)):
            raise ValueError("Weather days must be consecutive.")
        if not timedelta(days=5) <= d[-1] - datetime.now(UTC).date() <= timedelta(days=8):
            raise ValueError("Weather must cover the coming week.")
        return self


class RainPoint(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    mm: float = Field(ge=0, le=3000)


class ForecastParams(BaseModel):
    place: PointPlace
    weather: PointWeather | None = None


class RiskParams(BaseModel):
    place: BBoxPlace
    rain: list[RainPoint] | None = Field(None, min_length=1, max_length=64)  # 3-day totals from the browser

    @model_validator(mode="after")
    def _rules(self) -> RiskParams:
        _limit("risk", self.place)
        w, s, e, n = self.place.bbox
        if any(not (w <= p.lon <= e and s <= p.lat <= n) for p in self.rain or []):
            raise ValueError("Rain points must lie inside the area.")
        return self


class FloodFromDetection(BaseModel):
    source: Literal["detection"]
    analysis_id: str = Field(min_length=36, max_length=36)


class FloodCircle(BaseModel):
    source: Literal["circle"]
    lat: float = Field(ge=-85, le=85)
    lon: float = Field(ge=-180, le=180)
    radius_m: float = Field(ge=100, le=20_000)


FacilityType = Literal["hospital", "clinic", "school", "fire_station", "police", "shelter"]


class LifelineParams(BaseModel):
    place: BBoxPlace
    flood: Annotated[FloodFromDetection | FloodCircle, Field(discriminator="source")]
    hub: LatLon | None = None
    facility_types: list[FacilityType] = Field(default_factory=lambda: ["hospital", "clinic"], min_length=1)

    @model_validator(mode="after")
    def _rules(self) -> LifelineParams:
        _limit("lifeline", self.place)
        self.facility_types = sorted(set(self.facility_types))
        return self


class DetectionIn(BaseModel):
    kind: Literal["detection"]
    params: DetectionParams


class ForecastIn(BaseModel):
    kind: Literal["forecast"]
    params: ForecastParams


class RiskIn(BaseModel):
    kind: Literal["risk"]
    params: RiskParams


class LifelineIn(BaseModel):
    kind: Literal["lifeline"]
    params: LifelineParams


AnalysisIn = Annotated[DetectionIn | ForecastIn | RiskIn | LifelineIn, Field(discriminator="kind")]

KIND_TITLES = {"detection": "Flood detection", "forecast": "7-day flood forecast",
               "risk": "District risk", "lifeline": "Lifeline access"}


def title_for(kind: str, p: BaseModel) -> str:
    """Archive titles that tell runs apart: the checked period for detections, the radius for circle scenarios."""
    name = p.place.name.split(",")[0]
    if kind == "detection":
        s, e = p.post.start, p.post.end
        return f"Flood detection · {name} · {s:%d %b}{f' {s:%Y}' if s.year != e.year else ''} – {e:%d %b %Y}"[:200]
    if kind == "lifeline" and p.flood.source == "circle":
        return f"Lifeline scenario · {name} · {p.flood.radius_m / 1000:.1f} km circle"[:200]
    return f"{KIND_TITLES[kind]} · {name}"[:200]
