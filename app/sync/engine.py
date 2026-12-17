"""Backwards-compatible wrapper around the staged catalogue pipeline.

Prefer `app.catalogue.pipeline.pull_from_tally` / `publish_to_woocommerce`.
This keeps the original one-shot "Tally to WooCommerce" entry point working
for the API and scheduled jobs.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.catalogue.pipeline import publish_to_woocommerce, pull_from_tally
from app.models import SyncRun
from app.tally.client import TallyConnector
from app.woocommerce.client import WooCommerceClient


def run_tally_to_wc_sync(
    db: Session,
    *,
    mode: str = "manual",
    dry_run: bool = False,
    incremental: bool = False,
    tally: Optional[TallyConnector] = None,
    woo: Optional[WooCommerceClient] = None,
    category_id_by_group: Optional[dict[str, int]] = None,
) -> SyncRun:
    """Stage 1 then stage 3. Only staff-approved items are published."""
    _ = incremental, category_id_by_group  # pull is always hash-incremental now

    pull = pull_from_tally(db, tally=tally, dry_run=dry_run, mode=mode)
    run = db.get(SyncRun, pull.run_id) if pull.run_id else None

    if not pull.ok:
        return run or _placeholder_failed(db, pull.message)

    publish = publish_to_woocommerce(db, woo=woo, dry_run=dry_run)
    if run is not None:
        run.message = f"{pull.message} · publish: {publish.message}"
        run.created_count += publish.counts.get("created", 0)
        run.updated_count += publish.counts.get("updated", 0)
        run.failed_count += publish.counts.get("failed", 0)
        db.flush()
    return run or _placeholder_failed(db, publish.message)


def _placeholder_failed(db: Session, message: str) -> SyncRun:
    run = SyncRun(
        direction="tally_to_wc",
        mode="manual",
        status="failed",
        message=message,
        finished_at=datetime.now(timezone.utc),
    )
    db.add(run)
    db.flush()
    return run
