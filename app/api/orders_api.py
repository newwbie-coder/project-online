from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.security import get_current_actor, write_audit
from app.jobs.queue import enqueue_job
from app.models import Order, OrderVoucher
from app.orders.service import confirm_order, post_order_voucher

router = APIRouter(prefix="/orders", tags=["orders"])


class ConfirmBody(BaseModel):
    tally_ledger_name: str | None = None
    post_voucher: bool = True
    async_job: bool = False


@router.get("")
def list_orders(
    status: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
    _: str = Depends(get_current_actor),
):
    q = db.query(Order).order_by(Order.id.desc())
    if status:
        q = q.filter(Order.status == status)
    rows = q.limit(limit).all()
    return [
        {
            "id": o.id,
            "wc_order_id": o.wc_order_id,
            "wc_order_number": o.wc_order_number,
            "status": o.status,
            "confirmed_by": o.confirmed_by,
            "confirmed_at": o.confirmed_at,
            "failure_reason": o.failure_reason,
            "created_at": o.created_at,
        }
        for o in rows
    ]


@router.get("/{order_id}")
def get_order(
    order_id: int,
    db: Session = Depends(get_db),
    _: str = Depends(get_current_actor),
):
    order = db.get(Order, order_id)
    if order is None:
        raise HTTPException(status_code=404, detail="Order not found")
    vouchers = db.query(OrderVoucher).filter(OrderVoucher.order_id == order.id).all()
    return {
        "id": order.id,
        "wc_order_id": order.wc_order_id,
        "status": order.status,
        "payload": order.payload,
        "confirmed_by": order.confirmed_by,
        "confirmed_at": order.confirmed_at,
        "vouchers": [
            {
                "id": v.id,
                "idempotency_key": v.idempotency_key,
                "post_status": v.post_status,
                "tally_voucher_id": v.tally_voucher_id,
                "attempts": v.attempts,
                "last_error": v.last_error,
            }
            for v in vouchers
        ],
    }


@router.post("/{order_id}/confirm")
def confirm(
    order_id: int,
    body: ConfirmBody,
    request: Request,
    db: Session = Depends(get_db),
    actor: str = Depends(get_current_actor),
):
    try:
        order = confirm_order(
            db,
            order_id,
            actor=actor,
            tally_ledger_name=body.tally_ledger_name,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    write_audit(
        db,
        actor=actor,
        action="order.confirm",
        entity_type="orders",
        entity_id=str(order.id),
        after={"status": order.status},
        ip=request.client.host if request.client else None,
    )

    voucher_info = None
    if body.post_voucher:
        if body.async_job:
            job = enqueue_job(db, "post_order_voucher", {"order_id": order.id})
            voucher_info = {"queued": True, "job_id": job.id}
        else:
            try:
                voucher = post_order_voucher(db, order.id)
                voucher_info = {
                    "queued": False,
                    "post_status": voucher.post_status,
                    "tally_voucher_id": voucher.tally_voucher_id,
                    "idempotency_key": voucher.idempotency_key,
                }
            except (PermissionError, ValueError, RuntimeError) as exc:
                db.commit()
                raise HTTPException(status_code=400, detail=str(exc)) from exc

    db.commit()
    return {
        "order_id": order.id,
        "status": order.status,
        "confirmed_by": order.confirmed_by,
        "voucher": voucher_info,
    }
