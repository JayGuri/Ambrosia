"""Background execution of analyses with state persisted in the database.

ponytail: an in-process thread pool. Correct for one API process at modest volume;
to scale out, replace `submit` with a queue (e.g. RQ/Celery) — runners stay unchanged.
"""

from __future__ import annotations

import contextlib
import ctypes
import gc
import heapq
import itertools
import logging
import sys
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import delete, select, update

from app.config import get_settings
from app.db import session_scope
from app.errors import AnalysisError
from app.models import Analysis, AnalysisFile, User, utcnow
from app.security import REFUND_CAP, effective_plan, refund_capped  # noqa: F401  (REFUND_CAP re-exported)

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
            moved = db.execute(update(Analysis).where(Analysis.id == self.analysis_id, Analysis.status == "running")
                               .values(stage=stage[:120], progress=max(0.0, min(1.0, progress)))).rowcount
        if not moved:  # cancelled (or deleted) by its owner: stop at this stage boundary
            raise Cancelled()


# Failures the user did not cause give back their quota slot; bad inputs (no scenes, no roads, hub in the water) do not.
# Refund only failures nobody can trigger on purpose: a provider outage, a server restart, a missing runner.
# Timeouts and unexpected errors can follow from the input (a huge or odd area), so they still count.
REFUNDED = {"upstream_unavailable", "interrupted", "unsupported"}


def _refund(db, a: Analysis) -> None:
    refund_capped(db, a.user_id, a.created_at.date())


class Cancelled(AnalysisError):
    def __init__(self) -> None:
        super().__init__("cancelled", "Cancelled.")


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


# Paid plans' analyses start first when workers are busy (the Analyst plan's "priority processing queue"); FIFO within
# a plan. Each submit adds one heap entry and one pool task, and each task runs whichever queued analysis ranks first.
PRIORITY = {"enterprise": 0, "pro": 1, "free": 2}
_queue: list[tuple[int, int, str]] = []
_queue_lock = threading.Lock()
_seq = itertools.count()


def submit(analysis_id: str, plan: str = "free") -> None:
    if get_settings().env == "test":
        execute(analysis_id)  # deterministic in tests
        return
    with _queue_lock:
        heapq.heappush(_queue, (PRIORITY.get(plan, PRIORITY["free"]), next(_seq), analysis_id))
    _get_pool().submit(_run_next)


def _run_next() -> None:
    with _queue_lock:
        _, _, analysis_id = heapq.heappop(_queue)
    try:
        execute(analysis_id)
    finally:
        _give_back_memory()


def _give_back_memory() -> None:
    """Return freed memory to the system. glibc keeps it, and on a 512 MB host the next big city then doesn't fit."""
    gc.collect()
    if sys.platform == "linux":
        with contextlib.suppress(OSError, AttributeError):  # musl has no malloc_trim
            ctypes.CDLL(None).malloc_trim(0)


def _fail(analysis_id: str, code: str, message: str) -> None:
    with session_scope() as db:
        failed = db.execute(update(Analysis).where(Analysis.id == analysis_id, Analysis.status == "running").values(
            status="failed", error_code=code, error_message=message, finished_at=utcnow(), stage=None)).rowcount
        if failed and code in REFUNDED:
            _refund(db, db.get(Analysis, analysis_id))


def execute(analysis_id: str) -> None:
    with session_scope() as db:  # claim it atomically: a cancel may land between the read and the write
        if not db.execute(update(Analysis).where(Analysis.id == analysis_id, Analysis.status == "queued").values(
                status="running", started_at=utcnow(), stage="Starting", progress=0.02)).rowcount:
            return
        a = db.get(Analysis, analysis_id)
        kind, params, ctx = a.kind, dict(a.params), JobContext(a.id, a.user_id)

    runner = RUNNERS.get(kind)
    try:
        if runner is None:
            raise AnalysisError("unsupported", f"No runner for analysis kind '{kind}'.")
        out = runner(ctx, params)
    except Cancelled:
        return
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
        if a is None or a.status != "running":  # deleted or cancelled while running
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
        for a in db.scalars(select(Analysis).where(Analysis.status == "running")):
            a.status, a.error_code, a.finished_at, a.stage = "failed", "interrupted", utcnow(), None
            a.error_message = "The server restarted while this analysis was running. Please run it again."
            db.flush()
            _refund(db, a)
        queued = [(aid, effective_plan(u)) for aid, u in db.execute(
            select(Analysis.id, User).join(User, User.id == Analysis.user_id).where(Analysis.status == "queued")
            .order_by(Analysis.created_at))]
    for aid, plan in queued:
        submit(aid, plan=plan)


def shutdown() -> None:
    if _pool is not None:
        _pool.shutdown(wait=False, cancel_futures=True)
