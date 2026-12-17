from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone

from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.core.settings import get_settings
from app.jobs.queue import claim_next_job, complete_job, enqueue_job, fail_job
from app.models import Job
from app.orders.service import post_order_voucher
from app.sync.engine import run_tally_to_wc_sync


def process_job(db: Session, job: Job) -> None:
    payload = job.payload or {}
    if job.job_type == "tally_to_wc_sync":
        run_tally_to_wc_sync(
            db,
            mode=payload.get("mode", "scheduled"),
            dry_run=bool(payload.get("dry_run", False)),
            incremental=bool(payload.get("incremental", True)),
        )
        complete_job(db, job)
        return
    if job.job_type == "post_order_voucher":
        order_id = int(payload["order_id"])
        post_order_voucher(db, order_id)
        complete_job(db, job)
        return
    if job.job_type == "schedule_tick":
        # Ensure a periodic sync job exists
        enqueue_job(
            db,
            "tally_to_wc_sync",
            {"mode": "scheduled", "incremental": True, "dry_run": False},
        )
        complete_job(db, job)
        # Re-schedule next tick
        settings = get_settings()
        enqueue_job(
            db,
            "schedule_tick",
            {},
            run_after=datetime.now(timezone.utc)
            + timedelta(minutes=max(1, settings.sync_schedule_minutes)),
        )
        return
    raise ValueError(f"Unknown job type: {job.job_type}")


def run_worker_once(db: Session | None = None) -> bool:
    own = db is None
    session = db or SessionLocal()
    try:
        job = claim_next_job(session)
        if job is None:
            if own:
                session.commit()
            return False
        try:
            process_job(session, job)
            if own:
                session.commit()
            return True
        except Exception as exc:  # noqa: BLE001
            fail_job(session, job, str(exc), retry=True)
            if own:
                session.commit()
            return True
    finally:
        if own:
            session.close()


def run_worker_loop() -> None:
    settings = get_settings()
    # Seed schedule if empty
    with SessionLocal() as db:
        existing = (
            db.query(Job)
            .filter(Job.job_type == "schedule_tick", Job.status.in_(["pending", "running"]))
            .first()
        )
        if existing is None:
            enqueue_job(db, "schedule_tick", {})
            db.commit()

    while True:
        worked = run_worker_once()
        if not worked:
            time.sleep(max(1, settings.job_poll_seconds))
