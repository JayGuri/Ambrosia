"""Background execution of analyses with state persisted in the database.

ponytail: an in-process thread pool. Correct for one API process at modest volume;
to scale out, replace `submit` with a queue (e.g. RQ/Celery) — runners stay unchanged.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import delete, select, update

from app.config import get_settings
from app.db import session_scope
from app.errors import AnalysisError
from app.models import Analysis, AnalysisFile, utcnow

log = logging.getLogger(__name__)


@dataclass
class JobOutput:
    result: dict[str, Any]
    headline: str
    level: str | None
    files: dict[str, tuple[bytes, str]] = field(default_factory=dict)  # name -> (data, content_type)


# Soft cap on one analysis. Threads can't be killed, so it is enforced at the next stage report; every network
# call inside a runner has its own timeout, so a run can't block for long between reports.
MAX_RUNTIME_S = 15 * 60


@dataclass
class JobContext:
    analysis_id: str
    user_id: str
    started: float = field(default_factory=time.monotonic)

    def report(self, stage: str, progress: float) -> None:
        if time.monotonic() - self.started > MAX_RUNTIME_S:
            raise AnalysisError("timeout", "This analysis took too long, usually because a data provider is slow. "
                                           "Please try again later.")
        with session_scope() as db:
            db.execute(update(Analysis).where(Analysis.id == self.analysis_id)
                       .values(stage=stage[:120], progress=max(0.0, min(1.0, progress))))


Runner = Callable[[JobContext, dict[str, Any]], JobOutput]
RUNNERS: dict[str, Runner] = {}


def register(kind: str) -> Callable[[Runner], Runner]:
    def deco(fn: Runner) -> Runner:
        RUNNERS[kind] = fn
        return fn
    return deco


_pool: ThreadPoolExecutor | None = None


def _get_pool() -> ThreadPoolExecutor:
    global _pool
    if _pool is None:
        _pool = ThreadPoolExecutor(max_workers=get_settings().job_workers, thread_name_prefix="job")
    return _pool


def submit(analysis_id: str) -> None:
    if get_settings().env == "test":
        execute(analysis_id)  # deterministic in tests
    else:
        _get_pool().submit(execute, analysis_id)


def _fail(analysis_id: str, code: str, message: str) -> None:
    with session_scope() as db:
        db.execute(update(Analysis).where(Analysis.id == analysis_id).values(
            status="failed", error_code=code, error_message=message, finished_at=utcnow(), stage=None))


def execute(analysis_id: str) -> None:
    with session_scope() as db:
        a = db.get(Analysis, analysis_id)
        if a is None or a.status != "queued":
            return
        a.status, a.started_at, a.stage, a.progress = "running", utcnow(), "Starting", 0.02
        kind, params, ctx = a.kind, dict(a.params), JobContext(a.id, a.user_id)

    runner = RUNNERS.get(kind)
    try:
        if runner is None:
            raise AnalysisError("unsupported", f"No runner for analysis kind '{kind}'.")
        out = runner(ctx, params)
    except AnalysisError as exc:
        log.info("analysis %s failed: %s %s", analysis_id, exc.code, exc.message)
        _fail(analysis_id, exc.code, exc.message)
        return
    except Exception:  # noqa: BLE001 — a job must never die silently
        log.exception("analysis %s crashed", analysis_id)
        _fail(analysis_id, "internal", "The analysis failed unexpectedly. It has been logged; please try again.")
        return

    with session_scope() as db:
        a = db.get(Analysis, analysis_id)
        if a is None:  # deleted while running
            return
        # Replace, not append: a re-run analysis (resumed after a restart) must not collide with earlier files.
        db.execute(delete(AnalysisFile).where(AnalysisFile.analysis_id == analysis_id))
        for name, (data, ctype) in out.files.items():
            db.add(AnalysisFile(analysis_id=analysis_id, name=name, content_type=ctype, data=data, size=len(data)))
        a.status, a.result, a.headline, a.level = "succeeded", out.result, out.headline[:200], out.level
        a.progress, a.stage, a.finished_at = 1.0, None, utcnow()


def recover_interrupted() -> None:
    """On startup: jobs that were mid-flight died with the old process."""
    with session_scope() as db:
        db.execute(update(Analysis).where(Analysis.status == "running").values(
            status="failed", error_code="interrupted", finished_at=utcnow(),
            error_message="The server restarted while this analysis was running. Please run it again."))
        queued = db.scalars(select(Analysis.id).where(Analysis.status == "queued")).all()
    for aid in queued:
        submit(aid)


def shutdown() -> None:
    if _pool is not None:
        _pool.shutdown(wait=False, cancel_futures=True)
