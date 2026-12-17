from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import get_current_actor
from app.models import AuditLog, Job, SyncRun

router = APIRouter(tags=["ops"])


@router.get("/jobs")
def list_jobs(
    status: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    _: str = Depends(get_current_actor),
):
    q = db.query(Job).order_by(Job.id.desc())
    if status:
        q = q.filter(Job.status == status)
    rows = q.limit(limit).all()
    return [
        {
            "id": j.id,
            "job_type": j.job_type,
            "status": j.status,
            "attempts": j.attempts,
            "run_after": j.run_after,
            "last_error": j.last_error,
        }
        for j in rows
    ]


@router.get("/monitoring/summary")
def monitoring_summary(
    db: Session = Depends(get_db),
    _: str = Depends(get_current_actor),
):
    failed_jobs = db.query(Job).filter(Job.status == "failed").count()
    pending_jobs = db.query(Job).filter(Job.status == "pending").count()
    failed_syncs = db.query(SyncRun).filter(SyncRun.status == "failed").count()
    last_sync = db.query(SyncRun).order_by(SyncRun.id.desc()).first()
    recent_audit = db.query(AuditLog).order_by(AuditLog.id.desc()).limit(10).all()
    return {
        "failed_jobs": failed_jobs,
        "pending_jobs": pending_jobs,
        "failed_syncs": failed_syncs,
        "last_sync": None
        if last_sync is None
        else {
            "id": last_sync.id,
            "status": last_sync.status,
            "mode": last_sync.mode,
            "finished_at": last_sync.finished_at,
            "failed_count": last_sync.failed_count,
        },
        "recent_audit": [
            {"actor": a.actor, "action": a.action, "entity_type": a.entity_type, "created_at": a.created_at}
            for a in recent_audit
        ],
    }
