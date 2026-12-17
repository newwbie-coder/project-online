from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from sqlalchemy import and_
from sqlalchemy.orm import Session

from app.models import Job


def enqueue_job(
    db: Session,
    job_type: str,
    payload: Optional[dict[str, Any]] = None,
    *,
    run_after: Optional[datetime] = None,
    max_attempts: int = 5,
) -> Job:
    job = Job(
        job_type=job_type,
        payload=payload or {},
        status="pending",
        run_after=run_after or datetime.now(timezone.utc),
        max_attempts=max_attempts,
    )
    db.add(job)
    db.flush()
    return job


def claim_next_job(db: Session) -> Optional[Job]:
    now = datetime.now(timezone.utc)
    base = (
        db.query(Job)
        .filter(
            and_(
                Job.status == "pending",
                Job.run_after <= now,
                Job.attempts < Job.max_attempts,
            )
        )
        .order_by(Job.run_after.asc(), Job.id.asc())
    )
    try:
        job = base.with_for_update(skip_locked=True).first()
    except Exception:  # noqa: BLE001 — SQLite / dialects without SKIP LOCKED
        job = base.first()
    if job is None:
        return None
    job.status = "running"
    job.locked_at = now
    job.attempts += 1
    db.flush()
    return job


def complete_job(db: Session, job: Job) -> None:
    job.status = "succeeded"
    job.last_error = None
    db.flush()


def fail_job(db: Session, job: Job, error: str, *, retry: bool = True) -> None:
    job.last_error = error
    if retry and job.attempts < job.max_attempts:
        job.status = "pending"
        job.run_after = datetime.now(timezone.utc) + timedelta(minutes=min(30, 2**job.attempts))
    else:
        job.status = "failed"
    db.flush()
