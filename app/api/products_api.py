from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import get_current_actor
from app.models import Product

router = APIRouter(prefix="/products", tags=["products"])


@router.get("")
def list_products(
    q: str | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    _: str = Depends(get_current_actor),
):
    query = db.query(Product).order_by(Product.sku.asc())
    if q:
        like = f"%{q}%"
        query = query.filter(or_(Product.sku.ilike(like), Product.name.ilike(like)))
    rows = query.offset(offset).limit(limit).all()
    return [
        {
            "id": p.id,
            "sku": p.sku,
            "name": p.name,
            "price": p.price,
            "qty": p.qty,
            "wc_product_id": p.wc_product_id,
            "tally_parent": p.tally_parent,
            "image_status": p.image_status,
            "last_synced_at": p.last_synced_at,
            "active": p.active,
        }
        for p in rows
    ]
