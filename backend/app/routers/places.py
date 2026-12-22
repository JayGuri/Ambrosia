"""/api/places — geocoding for the workspace search box."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from app.errors import AnalysisError, ApiError
from app.models import User
from app.security import current_user
from app.services import places

router = APIRouter(prefix="/places", tags=["places"])


def _call(fn, *args):
    try:
        return fn(*args)
    except AnalysisError as exc:
        raise ApiError(503, exc.code, exc.message) from None


@router.get("/search")
def search(request: Request, q: str = Query(min_length=2, max_length=200), limit: int = Query(6, ge=1, le=8),
           _: User = Depends(current_user)) -> dict:
    return {"items": _call(places.search, q.strip(), limit, places.language(request.headers.get("accept-language")))}


@router.get("/reverse")
def reverse(request: Request, lat: float = Query(ge=-90, le=90), lon: float = Query(ge=-180, le=180),
            _: User = Depends(current_user)) -> dict:
    place = _call(places.reverse, lat, lon, places.language(request.headers.get("accept-language")))
    if place is None:
        raise ApiError(404, "not_found", "No named place at this location.")
    return {"place": place}
