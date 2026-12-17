from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.instance_config import all_settings, ensure_defaults, set_setting
from app.core.security import get_current_actor, write_audit
from app.core.settings import get_settings
from app.identity.sku import normalize_sku
from app.models import CategoryMap

router = APIRouter(prefix="/settings", tags=["settings"])


class SettingUpdate(BaseModel):
    value: Any


class CategoryMapIn(BaseModel):
    tally_group: str
    wc_category_id: int
    wc_category_name: str | None = None


@router.get("")
def get_settings_view(
    db: Session = Depends(get_db),
    _: str = Depends(get_current_actor),
):
    env = get_settings()
    ensure_defaults(db)
    return {
        "instance_id": env.instance_id,
        "business_name": env.business_name,
        "feature_flags": {
            "quicksell_migration": env.enable_quicksell_migration,
            "bulk_image_import": env.enable_bulk_image_import,
            "confirmation_mode": env.confirmation_mode,
        },
        "settings": all_settings(db),
    }


@router.put("/{key}")
def update_setting(
    key: str,
    body: SettingUpdate,
    request: Request,
    db: Session = Depends(get_db),
    actor: str = Depends(get_current_actor),
):
    ensure_defaults(db)
    before = all_settings(db).get(key)
    set_setting(db, key, body.value)
    write_audit(
        db,
        actor=actor,
        action="settings.update",
        entity_type="instance_settings",
        entity_id=key,
        before=before,
        after=body.value,
        ip=request.client.host if request.client else None,
    )
    db.commit()
    return {"key": key, "value": body.value}


@router.get("/category-maps")
def list_category_maps(
    db: Session = Depends(get_db),
    _: str = Depends(get_current_actor),
):
    rows = db.query(CategoryMap).order_by(CategoryMap.tally_group).all()
    return [
        {
            "id": r.id,
            "tally_group": r.tally_group,
            "wc_category_id": r.wc_category_id,
            "wc_category_name": r.wc_category_name,
        }
        for r in rows
    ]


@router.post("/category-maps")
def upsert_category_map(
    body: CategoryMapIn,
    request: Request,
    db: Session = Depends(get_db),
    actor: str = Depends(get_current_actor),
):
    norm = normalize_sku(body.tally_group)
    row = db.query(CategoryMap).filter(CategoryMap.tally_group_normalized == norm).one_or_none()
    before = None
    if row is None:
        row = CategoryMap(
            tally_group=body.tally_group,
            tally_group_normalized=norm,
            wc_category_id=body.wc_category_id,
            wc_category_name=body.wc_category_name,
        )
        db.add(row)
    else:
        before = {
            "tally_group": row.tally_group,
            "wc_category_id": row.wc_category_id,
            "wc_category_name": row.wc_category_name,
        }
        row.tally_group = body.tally_group
        row.wc_category_id = body.wc_category_id
        row.wc_category_name = body.wc_category_name
    write_audit(
        db,
        actor=actor,
        action="category_map.upsert",
        entity_type="category_maps",
        entity_id=norm,
        before=before,
        after=body.model_dump(),
        ip=request.client.host if request.client else None,
    )
    db.commit()
    return {"id": row.id, "tally_group": row.tally_group, "wc_category_id": row.wc_category_id}
