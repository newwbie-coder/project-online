from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.settings import get_settings

router = APIRouter(tags=["health"])


@router.get("/health")
def health(db: Session = Depends(get_db)):
    settings = get_settings()
    db_ok = False
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except Exception as exc:  # noqa: BLE001
        return {
            "status": "degraded",
            "instance_id": settings.instance_id,
            "business_name": settings.business_name,
            "database": False,
            "error": str(exc),
        }
    return {
        "status": "ok" if db_ok else "degraded",
        "instance_id": settings.instance_id,
        "business_name": settings.business_name,
        "database": db_ok,
        "confirmation_mode": settings.confirmation_mode,
        "quicksell_migration": settings.enable_quicksell_migration,
    }
