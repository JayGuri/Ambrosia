"""/api/analyses — create, poll, list, delete analyses and download their files."""

from __future__ import annotations

import copy
import secrets
import threading
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Body, Depends, Query, Response
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from app import (
    jobs,
    runners,  # noqa: F401 — registers analysis runners
)
from app.db import get_db
from app.errors import AnalysisError, ApiError
from app.models import Analysis, AnalysisFile, User, utcnow
from app.schemas import AnalysisIn, title_for
from app.security import claim_quota, current_user, daily_limit, effective_plan, precheck_limiter, refund_quota

router = APIRouter(prefix="/analyses", tags=["analyses"])
_create_lock = threading.Lock()  # makes the active-count check, quota claim and insert one step
MAX_ACTIVE = 3  # per user; bounds what one account can hold in the shared queue


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() + "Z" if dt else None


def summary(a: Analysis) -> dict:
    return {"id": a.id, "kind": a.kind, "status": a.status, "title": a.title,
            "place": {"name": a.place_name, "lat": a.lat, "lon": a.lon, "bbox": a.bbox},
            "headline": a.headline, "level": a.level, "created_at": _iso(a.created_at), "finished_at": _iso(a.finished_at)}


def detail(a: Analysis, owner: bool = True) -> dict:
    d = {**summary(a), "params": a.params, "stage": a.stage, "progress": a.progress, "result": a.result,
         "started_at": _iso(a.started_at),
         "error": {"code": a.error_code, "message": a.error_message} if a.status == "failed" else None}
    if owner:
        d["share_token"] = a.share_token
    return d


def owned(db: Session, user: User, analysis_id: str) -> Analysis:
    a = db.get(Analysis, analysis_id)
    if a is None or a.user_id != user.id:
        raise ApiError(404, "not_found", "Analysis not found.")
    return a


@router.post("", status_code=202)
def create(req: Annotated[AnalysisIn, Body()], user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    from app.services.forecast import predict  # here, not at import: keeps pandas/joblib off the startup path

    if req.kind == "forecast" and not predict.MODEL_PATH.exists():
        # Known before queuing: refuse without creating a doomed job or spending the user's quota.
        raise ApiError(503, "model_unavailable", "The flood forecast model has not been trained on this server yet.")
    if req.kind == "detection":
        # Cheap refusals first, so the (free) upstream pre-check only runs for a request that could be queued.
        if user.usage_day == utcnow().date() and user.usage_count >= daily_limit(user):
            raise ApiError(429, "quota_exceeded", f"You've used all {daily_limit(user)} analyses on the {user.plan} plan "
                                                  "today. Upgrade or try again tomorrow.")
        if wait := precheck_limiter.acquire(user.id):
            raise ApiError(429, "rate_limited", f"Too many detection attempts. Try again in {wait // 60 + 1} minutes.")
        from app.services.sar.run import precheck
        db.commit()  # end the read transaction: no pooled connection held across the network calls
        try:
            precheck(req.params.model_dump(mode="json"))
        except AnalysisError as e:
            raise ApiError(422, e.code, e.message) from e
    # ponytail: in-process lock (one API process per deployment); a row lock on the user if this ever scales out.
    with _create_lock:
        active = db.scalar(select(func.count()).select_from(Analysis).where(
            Analysis.user_id == user.id, Analysis.status.in_(("queued", "running"))))
        if active >= MAX_ACTIVE:
            raise ApiError(429, "too_many_active", f"You already have {active} analyses in progress. "
                           "Wait for one to finish or cancel it.")
        limit = daily_limit(user)
        if not claim_quota(db, user):
            raise ApiError(429, "quota_exceeded",
                           f"You've used all {limit} analyses on the {user.plan} plan today. Upgrade or try again tomorrow.")
        p = req.params
        if req.kind == "forecast":
            lat, lon, bbox = p.place.lat, p.place.lon, None
        else:
            (lat, lon), bbox = p.place.center, p.place.bbox
        a = Analysis(user_id=user.id, kind=req.kind, title=title_for(req.kind, p),
                     place_name=p.place.name, lat=lat, lon=lon, bbox=bbox, params=p.model_dump(mode="json"),
                     stage="Queued")
        db.add(a)
        db.commit()
    jobs.submit(a.id, plan=effective_plan(user))
    db.refresh(a)
    return {"analysis": detail(a)}


@router.get("")
def list_analyses(
    kind: Literal["detection", "forecast", "risk", "lifeline"] | None = None,
    status: Literal["queued", "running", "succeeded", "failed", "cancelled"] | None = None,
    limit: int = Query(20, ge=1, le=50),
    before: datetime | None = None,
    q: str | None = Query(None, max_length=100),
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict:
    sel = select(Analysis).where(Analysis.user_id == user.id)
    if kind:
        sel = sel.where(Analysis.kind == kind)
    if status:
        sel = sel.where(Analysis.status == status)
    if q and q.strip():
        term = q.strip()
        sel = sel.where(or_(Analysis.title.icontains(term, autoescape=True),
                            Analysis.place_name.icontains(term, autoescape=True)))
    if before:
        if before.tzinfo:
            before = before.astimezone(UTC).replace(tzinfo=None)
        sel = sel.where(Analysis.created_at < before)
    rows = db.scalars(sel.order_by(Analysis.created_at.desc()).limit(limit + 1)).all()
    items = rows[:limit]
    return {"items": [summary(a) for a in items],
            "next_before": _iso(items[-1].created_at) if len(rows) > limit else None}


@router.get("/{analysis_id}")
def get_one(analysis_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    return {"analysis": detail(owned(db, user, analysis_id))}


@router.post("/{analysis_id}/cancel")
def cancel(analysis_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    """Stop an analysis. A queued one never ran, so its quota slot comes back; a running one stops at its next stage."""
    a = owned(db, user, analysis_id)

    def to_cancelled(status: str) -> bool:
        return db.execute(update(Analysis).where(Analysis.id == a.id, Analysis.status == status).values(
            status="cancelled", finished_at=utcnow(), stage=None)).rowcount == 1

    if to_cancelled("queued"):
        refund_quota(db, user.id, a.created_at.date())
    elif not to_cancelled("running"):
        raise ApiError(409, "conflict", "This analysis has already finished.")
    db.commit()
    db.refresh(a)
    return {"analysis": detail(a)}


@router.delete("/{analysis_id}", status_code=204)
def delete(analysis_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> Response:
    db.delete(owned(db, user, analysis_id))
    db.commit()
    return Response(status_code=204)


@router.post("/{analysis_id}/share")
def share(analysis_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> dict:
    """Turn on a read-only link. Idempotent: the same link until it is revoked."""
    a = owned(db, user, analysis_id)
    if a.status != "succeeded":
        raise ApiError(409, "conflict", "Only finished analyses can be shared.")
    if not a.share_token:
        a.share_token = secrets.token_urlsafe(24)
        db.commit()
    return {"share_token": a.share_token}


@router.delete("/{analysis_id}/share", status_code=204)
def unshare(analysis_id: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> Response:
    owned(db, user, analysis_id).share_token = None
    db.commit()
    return Response(status_code=204)


def _file(db: Session, analysis_id: str, name: str, cache: str) -> Response:
    f = db.scalar(select(AnalysisFile).where(AnalysisFile.analysis_id == analysis_id, AnalysisFile.name == name))
    if f is None:
        raise ApiError(404, "not_found", "File not found.")
    return Response(f.data, media_type=f.content_type,
                    headers={"Cache-Control": cache, "Content-Disposition": f'inline; filename="{name}"'})


shared_router = APIRouter(prefix="/shared", tags=["shared"])


def _shared(db: Session, token: str) -> Analysis:
    a = db.scalar(select(Analysis).where(Analysis.share_token == token)) if 20 <= len(token) <= 43 else None
    if a is None:
        raise ApiError(404, "not_found", "This link is not valid. It may have been turned off by its owner.")
    return a


def public_detail(a: Analysis) -> dict:
    """What a link reader sees: this analysis only. References to the owner's other analyses (the earlier detection
    a run was compared with, the detection a lifeline or risk run used) are removed with any text built from them."""
    d = copy.deepcopy(detail(a, owner=False))
    r, p = d.get("result") or {}, d.get("params") or {}
    if r.get("comparison"):
        r["comparison"] = None
        if r.get("briefing"):
            r["briefing"]["bullets"] = [b for b in r["briefing"]["bullets"] if "your previous detection" not in b]
    if isinstance(r.get("flood_source"), dict):
        r["flood_source"].pop("analysis_id", None)
    if isinstance(p.get("flood"), dict):
        p["flood"].pop("analysis_id", None)
    return d


@shared_router.get("/{token}")
def shared_get(token: str, db: Session = Depends(get_db)) -> dict:
    return {"analysis": public_detail(_shared(db, token))}


@shared_router.get("/{token}/files/{name}")
def shared_file(token: str, name: str, db: Session = Depends(get_db)) -> Response:
    # no-store: a revoked link must stop working at once, not after a cache lifetime
    return _file(db, _shared(db, token).id, name, "no-store")


@router.get("/{analysis_id}/files/{name}")
def get_file(analysis_id: str, name: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> Response:
    owned(db, user, analysis_id)
    return _file(db, analysis_id, name, "private, max-age=86400")

