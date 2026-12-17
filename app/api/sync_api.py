from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.catalogue.pipeline import pipeline_status, publish_to_woocommerce, pull_from_tally
from app.core.db import get_db
from app.core.security import get_current_actor, write_audit
from app.jobs.queue import enqueue_job
from app.models import SyncRun, SyncRunItem

router = APIRouter(prefix="/sync", tags=["sync"])


class PullRequest(BaseModel):
    dry_run: bool = False
    async_job: bool = False


class PublishRequest(BaseModel):
    dry_run: bool = False
    product_ids: list[int] | None = None
    limit: int = 200


@router.get("/status")
def status(db: Session = Depends(get_db), _: str = Depends(get_current_actor)):
    s = pipeline_status(db)
    return {
        "total": s["total"],
        "needs_photo": s["needs_photo"],
        "ready": s["ready"],
        "published": s["published"],
        "failed": s["failed"],
        "enquiries": s["enquiries"],
    }


@router.post("/pull")
def pull(
    body: PullRequest,
    db: Session = Depends(get_db),
    actor: str = Depends(get_current_actor),
):
    """Stage 1 — Tally into the local catalogue. Never writes to the website."""
    if body.async_job:
        job = enqueue_job(db, "tally_to_wc_sync", {"mode": "manual", "dry_run": body.dry_run})
        db.commit()
        return {"queued": True, "job_id": job.id}
    result = pull_from_tally(db, dry_run=body.dry_run, mode="manual")
    write_audit(db, actor=actor, action="sync.pull", entity_type="sync_runs",
                entity_id=str(result.run_id), after=result.counts)
    db.commit()
    return {"ok": result.ok, "run_id": result.run_id, "message": result.message, **result.counts}


@router.post("/publish")
def publish(
    body: PublishRequest,
    db: Session = Depends(get_db),
    actor: str = Depends(get_current_actor),
):
    """Stage 3 — push staff-approved items to WooCommerce."""
    result = publish_to_woocommerce(
        db, dry_run=body.dry_run, product_ids=body.product_ids, limit=body.limit
    )
    write_audit(db, actor=actor, action="sync.publish", entity_type="sync_runs",
                entity_id=str(result.run_id), after=result.counts)
    db.commit()
    return {"ok": result.ok, "run_id": result.run_id, "message": result.message, **result.counts}


@router.get("/runs")
def list_runs(
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    _: str = Depends(get_current_actor),
):
    rows = db.query(SyncRun).order_by(SyncRun.id.desc()).limit(limit).all()
    return [
        {
            "id": r.id,
            "direction": r.direction,
            "mode": r.mode,
            "status": r.status,
            "dry_run": r.dry_run,
            "total": r.total,
            "created": r.created_count,
            "updated": r.updated_count,
            "skipped": r.skipped_count,
            "failed": r.failed_count,
            "started_at": r.started_at,
            "finished_at": r.finished_at,
            "message": r.message,
        }
        for r in rows
    ]


@router.get("/runs/{run_id}")
def get_run(run_id: int, db: Session = Depends(get_db), _: str = Depends(get_current_actor)):
    run = db.get(SyncRun, run_id)
    if run is None:
        return {"error": "not found"}
    items = (
        db.query(SyncRunItem)
        .filter(SyncRunItem.run_id == run_id)
        .order_by(SyncRunItem.id.asc())
        .limit(500)
        .all()
    )
    return {
        "run": {
            "id": run.id,
            "direction": run.direction,
            "status": run.status,
            "mode": run.mode,
            "dry_run": run.dry_run,
            "message": run.message,
            "totals": {
                "total": run.total,
                "created": run.created_count,
                "updated": run.updated_count,
                "skipped": run.skipped_count,
                "failed": run.failed_count,
            },
        },
        "items": [
            {"sku": i.sku, "action": i.action, "success": i.success, "error": i.error}
            for i in items
        ],
    }
