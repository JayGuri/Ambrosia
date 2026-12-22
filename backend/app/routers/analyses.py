"""/api/analyses — create, poll, list, delete analyses and download their files."""

from __future__ import annotations

import threading
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Body, Depends, Query, Response
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app import (
    jobs,
    runners,  # noqa: F401 — registers analysis runners
)
from app.db import get_db
from app.errors import AnalysisError, ApiError
from app.models import Analysis, AnalysisFile, User, utcnow
from app.schemas import AnalysisIn, title_for
from app.security import claim_quota, current_user, daily_limit, effective_plan, refund_quota

router = APIRouter(prefix="/analyses", tags=["analyses"])
_create_lock = threading.Lock()  # makes the active-count check, quota claim and insert one step
MAX_ACTIVE = 3  # per user; bounds what one account can hold in the shared queue


def _iso(dt: datetime | None) -> str | None:
    return dt.isoformat() + "Z" if dt else None


def summary(a: Analysis) -> dict:
    return {"id": a.id, "kind": a.kind, "status": a.status, "title": a.title,
            "place": {"name": a.place_name, "lat": a.lat, "lon": a.lon, "bbox": a.bbox},
            "headline": a.headline, "level": a.level, "created_at": _iso(a.created_at), "finished_at": _iso(a.finished_at)}


def detail(a: Analysis) -> dict:
    return {**summary(a), "params": a.params, "stage": a.stage, "progress": a.progress, "result": a.result,
            "started_at": _iso(a.started_at),
            "error": {"code": a.error_code, "message": a.error_message} if a.status == "failed" else None}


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
        from app.services.sar.run import precheck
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
    user: User = Depends(current_user),
    db: Session = Depends(get_db),
) -> dict:
    q = select(Analysis).where(Analysis.user_id == user.id)
    if kind:
        q = q.where(Analysis.kind == kind)
    if status:
        q = q.where(Analysis.status == status)
    if before:
        if before.tzinfo:
            before = before.astimezone(UTC).replace(tzinfo=None)
        q = q.where(Analysis.created_at < before)
    rows = db.scalars(q.order_by(Analysis.created_at.desc()).limit(limit + 1)).all()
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


@router.get("/{analysis_id}/files/{name}")
def get_file(analysis_id: str, name: str, user: User = Depends(current_user), db: Session = Depends(get_db)) -> Response:
    owned(db, user, analysis_id)
    f = db.scalar(select(AnalysisFile).where(AnalysisFile.analysis_id == analysis_id, AnalysisFile.name == name))
    if f is None:
        raise ApiError(404, "not_found", "File not found.")
    return Response(f.data, media_type=f.content_type,
                    headers={"Cache-Control": "private, max-age=86400", "Content-Disposition": f'inline; filename="{name}"'})
