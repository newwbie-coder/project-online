import json
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from sqlalchemy.orm import Session

from app.core.db import get_db
from app.core.settings import get_settings
from app.models import WebhookEvent
from app.orders.service import ingest_woocommerce_order
from app.woocommerce.webhooks import verify_woocommerce_signature

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.post("/woocommerce")
async def woocommerce_webhook(
    request: Request,
    db: Session = Depends(get_db),
    x_wc_webhook_signature: str | None = Header(default=None, alias="X-WC-Webhook-Signature"),
    x_wc_webhook_topic: str | None = Header(default=None, alias="X-WC-Webhook-Topic"),
    x_wc_webhook_delivery_id: str | None = Header(default=None, alias="X-WC-Webhook-Delivery-ID"),
):
    settings = get_settings()
    body = await request.body()

    if settings.wc_webhook_secret:
        if not verify_woocommerce_signature(body, x_wc_webhook_signature, settings.wc_webhook_secret):
            raise HTTPException(status_code=401, detail="Invalid webhook signature")

    delivery_id = x_wc_webhook_delivery_id or f"no-id-{hash(body)}"
    existing = (
        db.query(WebhookEvent)
        .filter(
            WebhookEvent.provider == "woocommerce",
            WebhookEvent.delivery_id == delivery_id,
        )
        .one_or_none()
    )
    if existing and existing.processed_at is not None:
        return {"ok": True, "duplicate": True}

    try:
        payload = json.loads(body.decode("utf-8") or "{}")
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="Invalid JSON body") from exc

    event = existing or WebhookEvent(
        provider="woocommerce",
        delivery_id=delivery_id,
        topic=x_wc_webhook_topic,
        payload=payload,
    )
    if existing is None:
        db.add(event)

    topic = (x_wc_webhook_topic or "").lower()
    if "order" in topic or payload.get("id"):
        # Enquiries / orders — never auto-voucher
        order = ingest_woocommerce_order(db, payload)
        event.processed_at = datetime.now(timezone.utc)
        db.commit()
        return {"ok": True, "order_id": order.id, "status": order.status}

    event.processed_at = datetime.now(timezone.utc)
    db.commit()
    return {"ok": True, "ignored": True, "topic": x_wc_webhook_topic}
