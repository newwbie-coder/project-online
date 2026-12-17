"""The catalogue pipeline, as four explicit stages.

    1. PULL     Tally  -> local catalogue      (names, SKU, price, stock)
    2. ENRICH   staff  -> local catalogue      (photo, description, category)
    3. PUBLISH  local  -> WooCommerce website  (only items staff marked ready)
    4. ORDERS   website -> staff confirm -> Tally sales voucher

Tally owns SKU / name / price / stock.
Staff own photo / description / what goes live.
Nothing is published to the website unless a staff member marked it ready.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.core.instance_config import get_setting, sync_policy
from app.core.settings import get_settings
from app.catalogue.taxonomies import parse_tags
from app.identity.sku import clean_display_name, normalize_sku
from app.models import Order, Product, SyncRun, SyncRunItem
from app.tally.client import TallyConnector, create_tally_connector
from app.tally.types import TallyOk, TallyStockEntry
from app.woocommerce.client import WooCommerceClient, create_woocommerce_client

STAGE_PULL = "pull"
STAGE_ENRICH = "enrich"
STAGE_PUBLISH = "publish"
STAGE_ORDERS = "orders"

PIPELINE_STAGES = [
    {
        "key": STAGE_PULL,
        "number": 1,
        "title": "Pull from Tally",
        "owner": "Automatic",
        "detail": "SKU, name, price and stock come from Tally. Never edited by hand.",
    },
    {
        "key": STAGE_ENRICH,
        "number": 2,
        "title": "Add photo & details",
        "owner": "Staff",
        "detail": "Upload a photo, write a short description, assign catalogues and tags.",
    },
    {
        "key": STAGE_PUBLISH,
        "number": 3,
        "title": "Publish to website",
        "owner": "Staff click",
        "detail": "Only items marked ready are sent to the website (catalogues → categories, tags → tags).",
    },
    {
        "key": STAGE_ORDERS,
        "number": 4,
        "title": "Confirm enquiries",
        "owner": "Staff",
        "detail": "Confirm a website enquiry to create the Tally sales voucher.",
    },
]


@dataclass
class StageResult:
    stage: str
    ok: bool = True
    message: str = ""
    counts: dict[str, int] = field(default_factory=dict)
    run_id: Optional[int] = None


def _product_hash(entry: TallyStockEntry) -> str:
    raw = f"{entry.name}|{entry.qty}|{entry.price}|{entry.parent}|{entry.unit}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:40]


def _filter_by_groups(
    entries: list[TallyStockEntry],
    allowlist: list[str],
    denylist: list[str],
) -> list[TallyStockEntry]:
    allow = {normalize_sku(x) for x in allowlist if x}
    deny = {normalize_sku(x) for x in denylist if x}
    out: list[TallyStockEntry] = []
    for e in entries:
        parent_key = normalize_sku(e.parent or "")
        if deny and parent_key in deny:
            continue
        if allow and parent_key not in allow:
            continue
        out.append(e)
    return out


# ---------------------------------------------------------------- stage 1


def pull_from_tally(
    db: Session,
    *,
    tally: Optional[TallyConnector] = None,
    dry_run: bool = False,
    mode: str = "manual",
) -> StageResult:
    """Stage 1. Refresh the local catalogue from Tally. Never touches the website."""
    tally = tally or create_tally_connector()
    price_level = get_setting(db, "price_level", get_settings().default_price_level)
    allowlist = get_setting(db, "stock_group_allowlist", []) or []
    denylist = get_setting(db, "stock_group_denylist", []) or []

    run = SyncRun(
        direction="tally_to_local",
        mode="dry_run" if dry_run else mode,
        dry_run=dry_run,
        status="running",
    )
    db.add(run)
    db.flush()

    chart = tally.fetch_stock_chart(price_level=price_level)
    if not chart.ok:
        run.status = "failed"
        run.message = getattr(chart, "error", "Could not read Tally")
        run.finished_at = datetime.now(timezone.utc)
        db.flush()
        return StageResult(stage=STAGE_PULL, ok=False, message=run.message, run_id=run.id)

    assert isinstance(chart, TallyOk)
    entries = _filter_by_groups(chart.data, allowlist, denylist)
    run.total = len(entries)

    new_items = 0
    changed = 0
    unchanged = 0

    for entry in entries:
        key = normalize_sku(entry.name)
        if not key:
            continue
        digest = _product_hash(entry)
        product = db.query(Product).filter(Product.sku_normalized == key).one_or_none()

        display_name = clean_display_name(entry.name) or entry.name

        if product is None:
            new_items += 1
            if dry_run:
                continue
            product = Product(sku=entry.name, sku_normalized=key, name=display_name)
            db.add(product)
        elif product.last_tally_hash == digest:
            unchanged += 1
            # Older rows may still carry stray quotes in the customer-facing name.
            if not dry_run and product.name != display_name:
                product.name = display_name
                if product.publish_state == "published":
                    product.publish_state = "ready"
            continue
        else:
            changed += 1
            if dry_run:
                continue

        product.sku = entry.name  # exact Tally name: orders post back with this
        product.name = display_name
        product.tally_parent = entry.parent
        product.unit = entry.unit or product.unit or "pcs"
        product.price = entry.price
        product.qty = float(entry.qty)
        product.last_tally_hash = digest
        product.last_synced_at = datetime.now(timezone.utc)
        product.active = True
        # Changing Tally data makes a published item stale, not unpublished.
        if product.publish_state == "published":
            product.publish_state = "ready"

    priced = sum(1 for e in entries if e.price is not None)
    run.created_count = new_items
    run.updated_count = changed
    run.skipped_count = unchanged
    run.status = "completed"
    run.finished_at = datetime.now(timezone.utc)
    run.message = f"{len(entries)} items from Tally · {priced} with {price_level} price"
    if chart.price_error:
        run.message += f" · price note: {chart.price_error}"
    db.flush()

    return StageResult(
        stage=STAGE_PULL,
        ok=True,
        message=run.message,
        counts={"total": len(entries), "new": new_items, "changed": changed, "unchanged": unchanged},
        run_id=run.id,
    )


# ---------------------------------------------------------------- stage 3


def publish_to_woocommerce(
    db: Session,
    *,
    woo: Optional[WooCommerceClient] = None,
    product_ids: Optional[list[int]] = None,
    limit: int = 200,
    dry_run: bool = False,
) -> StageResult:
    """Stage 3. Push staff-approved items to the website."""
    settings = get_settings()
    woo = woo or create_woocommerce_client()
    configured = bool(getattr(woo, "base_url", "") and getattr(woo, "consumer_key", ""))
    if not configured and not dry_run:
        return StageResult(
            stage=STAGE_PUBLISH,
            ok=False,
            message="WooCommerce is not configured yet. Add WC_BASE_URL and API keys in .env.",
        )

    policy = sync_policy(db)
    query = db.query(Product).filter(Product.listed.is_(True))
    if product_ids:
        query = query.filter(Product.id.in_(product_ids))
    else:
        query = query.filter(Product.publish_state.in_(["ready", "failed"]))
    products = query.limit(limit).all()

    run = SyncRun(
        direction="local_to_wc",
        mode="dry_run" if dry_run else "publish",
        dry_run=dry_run,
        status="running",
        total=len(products),
    )
    db.add(run)
    db.flush()

    tag_cache: dict[str, int] = {}

    for product in products:
        try:
            if not dry_run:
                _ensure_product_catalogues_on_wc(db, woo, product)
            category_ids = [
                link.catalogue.wc_category_id
                for link in product.catalogue_links
                if link.catalogue and link.catalogue.wc_category_id
            ]
            tag_ids = _resolve_tag_ids(woo, product.tags, tag_cache, dry_run=dry_run)
            payload = _wc_payload(product, policy, category_ids=category_ids, tag_ids=tag_ids)
            if dry_run:
                run.skipped_count += 1
                db.add(
                    SyncRunItem(
                        run_id=run.id, sku=product.sku, action="dry_run", success=True,
                        detail={"payload": payload},
                    )
                )
                continue

            if product.wc_product_id:
                woo.update_product(product.wc_product_id, payload)
                run.updated_count += 1
                action = "update"
            else:
                existing = woo.get_product_by_sku(product.sku)
                if existing:
                    product.wc_product_id = int(existing["id"])
                    woo.update_product(product.wc_product_id, payload)
                    run.updated_count += 1
                    action = "adopt_existing"
                else:
                    created = woo.create_product(payload)
                    product.wc_product_id = int(created["id"])
                    run.created_count += 1
                    action = "create"

            product.publish_state = "published"
            product.publish_error = None
            product.last_published_at = datetime.now(timezone.utc)
            # Keep legacy single category id in sync with the first catalogue when present.
            if category_ids:
                product.wc_category_id = category_ids[0]
            db.add(
                SyncRunItem(
                    run_id=run.id, sku=product.sku, action=action, success=True,
                    detail={"wc_product_id": product.wc_product_id, "categories": category_ids, "tags": tag_ids},
                )
            )
        except Exception as exc:  # noqa: BLE001
            product.publish_state = "failed"
            product.publish_error = str(exc)[:500]
            run.failed_count += 1
            db.add(
                SyncRunItem(
                    run_id=run.id, sku=product.sku, action="error", success=False, error=str(exc)
                )
            )

    run.status = "completed"
    run.finished_at = datetime.now(timezone.utc)
    run.message = (
        f"published {run.created_count + run.updated_count}, failed {run.failed_count}"
        f"{' (dry run)' if dry_run else ''}"
    )
    db.flush()
    _ = settings
    return StageResult(
        stage=STAGE_PUBLISH,
        ok=run.failed_count == 0,
        message=run.message,
        counts={
            "selected": len(products),
            "created": run.created_count,
            "updated": run.updated_count,
            "failed": run.failed_count,
        },
        run_id=run.id,
    )


def _ensure_product_catalogues_on_wc(db: Session, woo: WooCommerceClient, product: Product) -> None:
    for link in product.catalogue_links:
        catalogue = link.catalogue
        if catalogue is None or catalogue.wc_category_id:
            continue
        created = woo.ensure_category(catalogue.name, slug=catalogue.slug)
        catalogue.wc_category_id = int(created["id"])
        # Prefer WooCommerce's returned slug if it differs slightly.
        returned_slug = str(created.get("slug") or "").strip()
        if returned_slug and returned_slug != catalogue.slug:
            catalogue.slug = returned_slug
    db.flush()


def _resolve_tag_ids(
    woo: WooCommerceClient,
    raw_tags: Optional[str],
    cache: dict[str, int],
    *,
    dry_run: bool,
) -> list[int]:
    ids: list[int] = []
    for name in parse_tags(raw_tags):
        key = name.lower()
        if key in cache:
            ids.append(cache[key])
            continue
        if dry_run:
            continue
        created = woo.ensure_tag(name)
        tag_id = int(created["id"])
        cache[key] = tag_id
        ids.append(tag_id)
    return ids


def _wc_payload(
    product: Product,
    policy: dict[str, bool],
    *,
    category_ids: Optional[list[int]] = None,
    tag_ids: Optional[list[int]] = None,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "type": "simple",
        "status": "publish",
        "name": product.name,
        "sku": product.sku,
        "catalog_visibility": "visible",
    }
    if product.price is not None and policy.get("overwrite_regular_price", True):
        payload["regular_price"] = f"{product.price:.2f}"
    if policy.get("overwrite_stock_quantity", True):
        payload["manage_stock"] = True
        payload["stock_quantity"] = int(product.qty or 0)
        payload["stock_status"] = "instock" if (product.qty or 0) > 0 else "outofstock"
    if product.description:
        payload["description"] = product.description
        payload["short_description"] = product.description[:200]
    cats = [cid for cid in (category_ids or []) if cid]
    if cats:
        payload["categories"] = [{"id": cid} for cid in cats]
    elif product.wc_category_id:
        payload["categories"] = [{"id": product.wc_category_id}]
    if tag_ids:
        payload["tags"] = [{"id": tid} for tid in tag_ids]
    if product.wc_image_id:
        payload["images"] = [{"id": product.wc_image_id}]
    elif product.wc_image_url:
        payload["images"] = [{"src": product.wc_image_url}]
    return payload


# ---------------------------------------------------------------- overview


def pipeline_status(db: Session) -> dict[str, Any]:
    total = db.query(func.count(Product.id)).scalar() or 0
    with_photo = (
        db.query(func.count(Product.id))
        .filter(Product.primary_image_path.isnot(None))
        .scalar()
        or 0
    )
    ready = db.query(func.count(Product.id)).filter(Product.publish_state == "ready").scalar() or 0
    published = (
        db.query(func.count(Product.id)).filter(Product.publish_state == "published").scalar() or 0
    )
    failed = db.query(func.count(Product.id)).filter(Product.publish_state == "failed").scalar() or 0
    enquiries = db.query(func.count(Order.id)).filter(Order.status == "enquiry").scalar() or 0
    last_pull = (
        db.query(SyncRun)
        .filter(SyncRun.direction == "tally_to_local")
        .order_by(SyncRun.id.desc())
        .first()
    )
    last_publish = (
        db.query(SyncRun)
        .filter(SyncRun.direction == "local_to_wc")
        .order_by(SyncRun.id.desc())
        .first()
    )
    return {
        "total": total,
        "with_photo": with_photo,
        "needs_photo": max(0, total - with_photo),
        "ready": ready,
        "published": published,
        "failed": failed,
        "enquiries": enquiries,
        "last_pull": last_pull,
        "last_publish": last_publish,
    }
