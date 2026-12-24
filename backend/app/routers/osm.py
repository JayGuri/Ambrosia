"""/api/osm — OpenStreetMap data that the visitor's browser downloads for its own analysis.

The public Overpass servers ration requests per internet address, and free hosts share one address between many sites:
a download that takes a browser a second or two can take the server minutes. So the browser asks which queries an
analysis needs, runs them itself and hands over the replies. They are kept for that user only, and an analysis that
finds nothing here downloads the data itself.
"""

from __future__ import annotations

import zlib
from typing import Annotated

from fastapi import APIRouter, Body, Depends, Path, Response

from app.errors import ApiError
from app.models import User
from app.schemas import AnalysisIn
from app.security import current_user, osm_upload_limiter
from app.services import osm

router = APIRouter(prefix="/osm", tags=["osm"])
MAX_GZIP = 8 << 20
MAX_JSON = 80 << 20  # all of Greater Mumbai is 27 MB


@router.post("/queries")
def queries(req: Annotated[AnalysisIn, Body()], _: User = Depends(current_user)) -> dict:
    """The Overpass queries this analysis will need, except those the server has already answered."""
    from app.services import lifeline, risk  # here, not at import: the scientific stack stays off the startup path

    p = req.params
    if req.kind == "lifeline":
        need = [lifeline.network_query(p.place.bbox), lifeline.facilities_query(p.place.bbox, p.facility_types)]
    elif req.kind == "risk":
        need = [osm.points_query(p.place.bbox, risk.HOSPITALS)]
    else:
        need = []
    return {"queries": [{"key": osm.query_key(q), "query": q} for q in need if not osm.cached_file(osm.query_key(q)).exists()]}


@router.put("/{key}", status_code=204)
def upload(key: Annotated[str, Path(pattern=r"^[0-9a-f]{40}$")], body: Annotated[bytes, Body(media_type="application/gzip")],
           user: User = Depends(current_user)) -> Response:
    """One gzipped Overpass reply. Its content is checked when the analysis reads it."""
    if wait := osm_upload_limiter.acquire(user.id):
        raise ApiError(429, "rate_limited", f"Too many map uploads. Try again in {wait // 60 + 1} minutes.")
    path = osm.visitor_file(user.id, key)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    unzip, size = zlib.decompressobj(31), 0
    try:
        with part.open("wb") as out:
            data = body
            while data and not unzip.eof:
                block = unzip.decompress(data, 1 << 20)  # in pieces: a small file can unpack to gigabytes
                size += len(block)
                if size > MAX_JSON:
                    raise ApiError(413, "payload_too_large", "This map download is too large.")
                out.write(block)
                data = unzip.unconsumed_tail
        if not unzip.eof:
            raise zlib.error("incomplete")
        part.replace(path)
        osm.prune_visitor_files()
    except zlib.error:
        raise ApiError(422, "validation_error", "The map download is not valid gzip data.") from None
    finally:
        part.unlink(missing_ok=True)
    return Response(status_code=204)
