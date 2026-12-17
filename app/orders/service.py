from __future__ import annotations

import hashlib
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.core.instance_config import get_setting
from app.core.settings import get_settings
from app.models import Customer, Order, OrderVoucher
from app.orders.confirmation import ConfirmationGate, get_confirmation_gate
from app.tally.client import TallyConnector, create_tally_connector
from app.tally.requests import today_yyyymmdd
from app.tally.types import TallyLedgerEntry, TallyOk, TallyVoucherInput, TallyVoucherLine
from app.woocommerce.client import WooCommerceClient, create_woocommerce_client


def _idempotency_key(instance_id: str, wc_order_id: int, revision: str = "1") -> str:
    raw = f"{instance_id}:{wc_order_id}:{revision}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def ingest_woocommerce_order(db: Session, payload: dict[str, Any]) -> Order:
    """Store a WooCommerce order/enquiry. Never posts a Tally voucher."""
    wc_order_id = int(payload["id"])
    existing = db.query(Order).filter(Order.wc_order_id == wc_order_id).one_or_none()
    if existing:
        existing.payload = payload
        existing.wc_order_number = str(payload.get("number") or existing.wc_order_number)
        db.flush()
        return existing

    customer = _upsert_customer(db, payload)
    order = Order(
        wc_order_id=wc_order_id,
        wc_order_number=str(payload.get("number") or wc_order_id),
        status="enquiry",
        customer_id=customer.id if customer else None,
        payload=payload,
    )
    db.add(order)
    db.flush()
    return order


def _upsert_customer(db: Session, payload: dict[str, Any]) -> Optional[Customer]:
    billing = payload.get("billing") or {}
    wc_customer_id = payload.get("customer_id") or None
    email = billing.get("email") or payload.get("email")
    phone = billing.get("phone")
    name = " ".join(
        p for p in [billing.get("first_name"), billing.get("last_name")] if p
    ).strip() or None

    customer = None
    if wc_customer_id:
        customer = db.query(Customer).filter(Customer.wc_customer_id == int(wc_customer_id)).one_or_none()
    if customer is None and email:
        customer = db.query(Customer).filter(Customer.email == email).one_or_none()
    if customer is None:
        customer = Customer()
        db.add(customer)

    if wc_customer_id:
        customer.wc_customer_id = int(wc_customer_id)
    customer.email = email
    customer.phone = phone
    customer.name = name
    customer.raw = billing
    if not customer.tally_ledger_name and name:
        customer.mapping_status = "suggested"
    db.flush()
    return customer


def confirm_order(
    db: Session,
    order_id: int,
    *,
    actor: str,
    tally_ledger_name: Optional[str] = None,
    gate: Optional[ConfirmationGate] = None,
) -> Order:
    gate = gate or get_confirmation_gate()
    order = db.get(Order, order_id)
    if order is None:
        raise ValueError("Order not found")
    if order.status == "voucher_posted":
        return order
    if order.status == "cancelled":
        raise ValueError("Cannot confirm a cancelled order")

    if gate.requires_staff_action() or True:
        # v1 always records staff confirmation metadata
        order.status = "staff_confirmed"
        order.confirmed_by = actor
        order.confirmed_at = datetime.now(timezone.utc)

    if tally_ledger_name and order.customer_id:
        customer = db.get(Customer, order.customer_id)
        if customer:
            customer.tally_ledger_name = tally_ledger_name
            customer.mapping_status = "mapped"

    db.flush()
    return order


def post_order_voucher(
    db: Session,
    order_id: int,
    *,
    tally: Optional[TallyConnector] = None,
    woo: Optional[WooCommerceClient] = None,
    gate: Optional[ConfirmationGate] = None,
    update_wc_status: bool = True,
) -> OrderVoucher:
    """Create a Tally sales voucher only when the confirmation gate allows it."""
    gate = gate or get_confirmation_gate()
    settings = get_settings()
    order = db.get(Order, order_id)
    if order is None:
        raise ValueError("Order not found")

    if not gate.may_create_voucher(order):
        raise PermissionError(
            "Order is not confirmed. Staff must confirm before a Tally sales voucher is created."
        )

    # Never voucher unconfirmed enquiries under staff mode
    if gate.mode == "staff" and order.status == "enquiry":
        raise PermissionError("Unconfirmed enquiry cannot create a Tally sales voucher.")

    key = _idempotency_key(settings.instance_id, order.wc_order_id)
    existing = db.query(OrderVoucher).filter(OrderVoucher.idempotency_key == key).one_or_none()
    if existing and existing.post_status == "posted":
        return existing

    voucher_row = existing or OrderVoucher(
        order_id=order.id,
        idempotency_key=key,
        post_status="pending",
    )
    if existing is None:
        db.add(voucher_row)
        db.flush()

    order.status = "voucher_pending"
    voucher_row.attempts += 1

    customer = db.get(Customer, order.customer_id) if order.customer_id else None
    party = (customer.tally_ledger_name if customer else None) or (customer.name if customer else None)
    if not party:
        voucher_row.post_status = "failed"
        voucher_row.last_error = "Customer has no Tally ledger mapping"
        order.status = "failed"
        order.failure_reason = voucher_row.last_error
        db.flush()
        raise ValueError(voucher_row.last_error)

    lines = _voucher_lines_from_payload(order.payload)
    if not lines:
        voucher_row.post_status = "failed"
        voucher_row.last_error = "Order has no inventory lines"
        order.status = "failed"
        order.failure_reason = voucher_row.last_error
        db.flush()
        raise ValueError(voucher_row.last_error)

    sales_voucher_type = get_setting(db, "sales_voucher_type", settings.default_sales_voucher_type)
    sales_ledger = get_setting(db, "sales_ledger", settings.default_sales_ledger)
    total = sum(l.amount for l in lines)

    voucher = TallyVoucherInput(
        voucher_type=sales_voucher_type,
        date=today_yyyymmdd(),
        party_ledger_name=party,
        reference=f"WC-{order.wc_order_number or order.wc_order_id}",
        narration=f"Website order {order.wc_order_number} ({settings.instance_id})",
        lines=lines,
        ledger_entries=[
            TallyLedgerEntry(ledger_name=party, amount=-total),
            TallyLedgerEntry(ledger_name=sales_ledger, amount=total),
        ],
    )

    tally = tally or create_tally_connector()
    result = tally.import_sales_voucher(voucher)
    if not result.ok:
        voucher_row.post_status = "failed"
        voucher_row.last_error = getattr(result, "error", "Tally import failed")
        voucher_row.raw_response = voucher_row.last_error
        order.status = "failed"
        order.failure_reason = voucher_row.last_error
        db.flush()
        raise RuntimeError(voucher_row.last_error)

    assert isinstance(result, TallyOk)
    voucher_row.post_status = "posted"
    voucher_row.tally_voucher_id = result.data.last_voucher_id
    voucher_row.raw_response = str(result.data)
    voucher_row.last_error = None
    order.status = "voucher_posted"
    order.failure_reason = None
    db.flush()

    if update_wc_status:
        try:
            woo = woo or create_woocommerce_client()
            woo.update_order(
                order.wc_order_id,
                {
                    "status": "completed",
                    "meta_data": [
                        {"key": "_tally_voucher_id", "value": voucher_row.tally_voucher_id or ""},
                        {"key": "_tally_instance_id", "value": settings.instance_id},
                    ],
                },
            )
        except Exception as exc:  # noqa: BLE001 — voucher already posted; log via failure_reason soft
            order.failure_reason = f"Voucher posted; WooCommerce status update failed: {exc}"
            db.flush()

    return voucher_row


def _voucher_lines_from_payload(payload: dict[str, Any]) -> list[TallyVoucherLine]:
    lines: list[TallyVoucherLine] = []
    for item in payload.get("line_items") or []:
        sku = (item.get("sku") or item.get("name") or "").strip()
        if not sku:
            continue
        qty = float(item.get("quantity") or 0)
        if qty <= 0:
            continue
        total = float(item.get("total") or 0)
        rate = float(item.get("price") or (total / qty if qty else 0))
        amount = total if total else rate * qty
        lines.append(
            TallyVoucherLine(
                stock_item_name=sku,
                quantity=qty,
                rate=rate,
                amount=amount,
                unit="pcs",
            )
        )
    return lines
