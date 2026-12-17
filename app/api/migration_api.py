from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import get_current_actor, write_audit
from app.core.settings import get_settings
from app.images.service import bulk_import_images, match_images_to_skus
from app.migration.quicksell import import_quicksell_catalogue

router = APIRouter(prefix="/migration", tags=["migration"])


@router.post("/quicksell")
async def migrate_quicksell(
    file: UploadFile = File(...),
    dry_run: bool = Form(default=True),
    db: Session = Depends(get_db),
    actor: str = Depends(get_current_actor),
):
    settings = get_settings()
    if not settings.enable_quicksell_migration:
        raise HTTPException(
            status_code=403,
            detail="QuickSell migration disabled for this instance",
        )

    upload_dir = Path(settings.image_root).parent / "uploads"
    upload_dir.mkdir(parents=True, exist_ok=True)
    dest = upload_dir / (file.filename or "quicksell.xlsx")
    content = await file.read()
    dest.write_bytes(content)

    try:
        report = import_quicksell_catalogue(db, dest, dry_run=dry_run)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    write_audit(
        db,
        actor=actor,
        action="migration.quicksell",
        entity_type="products",
        after={
            "dry_run": report.dry_run,
            "created": report.created,
            "updated": report.updated,
            "valid_skus": report.valid_skus,
        },
    )
    if not dry_run:
        db.commit()
    else:
        db.rollback()

    return {
        "dry_run": report.dry_run,
        "total_rows": report.total_rows,
        "valid_skus": report.valid_skus,
        "created": report.created,
        "updated": report.updated,
        "skipped_duplicates": report.skipped_duplicates,
        "invalid_skus": report.invalid_skus[:50],
        "duplicate_skus": report.duplicate_skus[:50],
        "missing_images": report.missing_images[:100],
        "matched_images": report.matched_images,
        "field_map_used": report.field_map_used,
    }


@router.post("/images/match")
def images_match(
    dry_run: bool = True,
    db: Session = Depends(get_db),
    actor: str = Depends(get_current_actor),
):
    settings = get_settings()
    if dry_run or not settings.enable_bulk_image_import:
        report = match_images_to_skus(db)
    else:
        report = bulk_import_images(db, dry_run=False)
        write_audit(db, actor=actor, action="migration.images", entity_type="product_images")
        db.commit()
    return {
        "matched": len(report.matched),
        "missing_for_skus": report.missing_for_skus[:100],
        "orphan_files": report.orphan_files[:100],
        "duplicates": report.duplicates[:50],
        "sample_matched": report.matched[:20],
    }
