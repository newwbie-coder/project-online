"""Day-to-day helpers for shop staff: filters, hiding, bulk tags, photo matching, health checks."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import BinaryIO, Optional

from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.catalogue.service import ALLOWED_SUFFIXES, save_photo
from app.catalogue.taxonomies import format_tags, parse_tags
from app.identity.sku import clean_display_name, normalize_sku
from app.models import Order, Product, ProductCatalogue, SyncRun
from app.woocommerce.client import create_woocommerce_client

HIDDEN = "hidden"

FLAGS: list[tuple[str, str]] = [
    ("", "Any item"),
    ("no_price", "No price"),
    ("out_of_stock", "Out of stock"),
    ("no_description", "No description"),
    ("no_tags", "No tags"),
    ("no_catalogue", "In no catalogue"),
    ("stale", "Changed since last publish"),
    ("ready_no_photo", "Ready but no photo"),
]

SORTS: list[tuple[str, str]] = [
    ("sku", "Name A to Z"),
    ("newest", "Recently changed"),
    ("stock_low", "Stock, lowest first"),
    ("stock_high", "Stock, highest first"),
    ("price_low", "Price, lowest first"),
    ("price_high", "Price, highest first"),
]

FLAG_KEYS = {key for key, _ in FLAGS if key}
SORT_KEYS = {key for key, _ in SORTS}


def apply_flag(query, flag: str):
    if flag == "no_price":
        return query.filter(or_(Product.price.is_(None), Product.price <= 0))
    if flag == "out_of_stock":
        return query.filter(Product.qty <= 0)
    if flag == "no_description":
        return query.filter(or_(Product.description.is_(None), Product.description == ""))
    if flag == "no_tags":
        return query.filter(or_(Product.tags.is_(None), Product.tags == ""))
    if flag == "no_catalogue":
        return query.filter(~Product.catalogue_links.any())
    if flag == "stale":
        return query.filter(Product.publish_state == "ready", Product.wc_product_id.isnot(None))
    if flag == "ready_no_photo":
        return query.filter(Product.publish_state == "ready", Product.primary_image_path.is_(None))
    return query


def apply_sort(query, sort: str):
    if sort == "newest":
        return query.order_by(Product.updated_at.desc(), Product.sku.asc())
    if sort == "stock_low":
        return query.order_by(Product.qty.asc(), Product.sku.asc())
    if sort == "stock_high":
        return query.order_by(Product.qty.desc(), Product.sku.asc())
    if sort == "price_low":
        return query.order_by(Product.price.is_(None), Product.price.asc(), Product.sku.asc())
    if sort == "price_high":
        return query.order_by(Product.price.is_(None), Product.price.desc(), Product.sku.asc())
    return query.order_by(Product.sku.asc())


# ----------------------------------------------------------- hide / show


@dataclass
class HideResult:
    hidden: int = 0
    failed: list[str] = field(default_factory=list)


def hide_products(db: Session, product_ids: list[int]) -> HideResult:
    """Take items off the website without deleting them. They stay in the shop desk."""
    result = HideResult()
    products = db.query(Product).filter(Product.id.in_(product_ids)).all() if product_ids else []
    woo = None
    for product in products:
        if product.wc_product_id:
            try:
                woo = woo or create_woocommerce_client()
                woo.update_product(product.wc_product_id, {"status": "draft"})
            except Exception as exc:  # noqa: BLE001
                result.failed.append(f"{product.sku}: {exc}")
                continue
        product.listed = False
        product.publish_state = HIDDEN
        product.publish_error = None
        result.hidden += 1
    db.flush()
    return result


def show_products(db: Session, product_ids: list[int]) -> int:
    """Put hidden items back in the publish queue. The next publish makes them live again."""
    count = 0
    for product in db.query(Product).filter(Product.id.in_(product_ids)).all() if product_ids else []:
        if product.publish_state == HIDDEN:
            product.listed = True
            product.publish_state = "ready"
            count += 1
    db.flush()
    return count


# ------------------------------------------------------------ bulk tags


def _mark_stale(product: Product) -> None:
    if product.publish_state == "published":
        product.publish_state = "ready"


def change_tags(db: Session, product_ids: list[int], *, add: str = "", remove: str = "") -> int:
    to_add = parse_tags(add)
    to_remove = {t.lower() for t in parse_tags(remove)}
    changed = 0
    for product in db.query(Product).filter(Product.id.in_(product_ids)).all() if product_ids else []:
        current = parse_tags(product.tags)
        updated = [t for t in current if t.lower() not in to_remove]
        have = {t.lower() for t in updated}
        for tag in to_add:
            if tag.lower() not in have:
                updated.append(tag)
                have.add(tag.lower())
        new_value = format_tags(updated) or None
        if new_value != (product.tags or None):
            product.tags = new_value
            _mark_stale(product)
            changed += 1
    db.flush()
    return changed


def remove_from_catalogue(db: Session, catalogue_id: int, product_ids: list[int]) -> int:
    if not product_ids:
        return 0
    rows = (
        db.query(ProductCatalogue)
        .filter(ProductCatalogue.catalogue_id == catalogue_id, ProductCatalogue.product_id.in_(product_ids))
        .all()
    )
    for row in rows:
        db.delete(row)
    db.flush()
    return len(rows)


# --------------------------------------------------------- name cleanup


def dirty_name_count(db: Session) -> int:
    count = 0
    for (name,) in db.query(Product.name).all():
        if name != clean_display_name(name):
            count += 1
    return count


def clean_names(db: Session) -> int:
    """Trim stray quotes and double spaces from customer-facing names. SKUs are never touched."""
    count = 0
    for product in db.query(Product).all():
        cleaned = clean_display_name(product.name) or product.name
        if cleaned != product.name:
            product.name = cleaned
            _mark_stale(product)
            count += 1
    db.flush()
    return count


# ---------------------------------------------------------- bulk photos


@dataclass
class PhotoReport:
    saved: list[str] = field(default_factory=list)
    not_found: list[str] = field(default_factory=list)
    ambiguous: list[str] = field(default_factory=list)
    bad_type: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    site_failed: int = 0


_COPY_SUFFIX = re.compile(r"\s*(\(\d+\)|-\s*copy)$", re.IGNORECASE)


def _stem_keys(filename: str) -> list[str]:
    stem = Path(filename).stem
    stem = _COPY_SUFFIX.sub("", stem).strip()
    variants = [stem, stem.replace("_", " "), stem.replace("-", " "), stem.replace("_", " ").replace("-", " ")]
    seen: list[str] = []
    for item in variants:
        key = normalize_sku(item)
        if key and key not in seen:
            seen.append(key)
    return seen


def match_photos(
    db: Session,
    files: list[tuple[str, BinaryIO]],
    *,
    limit: int = 60,
) -> PhotoReport:
    """Attach photos to products using the file name as the SKU (32PCS.jpg -> item 32PCS)."""
    report = PhotoReport()
    exact: dict[str, list[Product]] = {}
    cleaned: dict[str, list[Product]] = {}
    for product in db.query(Product).filter(Product.active.is_(True)).all():
        exact.setdefault(normalize_sku(product.sku), []).append(product)
        cleaned.setdefault(normalize_sku(clean_display_name(product.sku)), []).append(product)

    for index, (filename, stream) in enumerate(files):
        if index >= limit:
            report.skipped.append(filename)
            continue
        if Path(filename).suffix.lower() not in ALLOWED_SUFFIXES:
            report.bad_type.append(filename)
            continue
        matches: list[Product] = []
        for key in _stem_keys(filename):
            matches = exact.get(key) or cleaned.get(key) or []
            if matches:
                break
        if not matches:
            report.not_found.append(filename)
            continue
        if len(matches) > 1:
            report.ambiguous.append(f"{filename} ({len(matches)} items share this name)")
            continue
        product = matches[0]
        try:
            result = save_photo(db, product, filename=filename, stream=stream)
            if product.publish_state == "published":
                product.publish_state = "ready"
            db.commit()
            report.saved.append(f"{filename} -> {product.sku}")
            if not result.uploaded:
                report.site_failed += 1
        except Exception as exc:  # noqa: BLE001
            db.rollback()
            report.errors.append(f"{filename}: {exc}")
    return report


# ------------------------------------------------------------- health


@dataclass
class Attention:
    level: str  # err | warn | info
    text: str
    href: str = ""
    action: str = ""  # optional post action
    action_label: str = ""


def _count(db: Session, *conditions) -> int:
    return db.query(func.count(Product.id)).filter(*conditions).scalar() or 0


def attention_items(
    db: Session,
    *,
    tally_reachable: bool,
    tally_message: str,
    wc_configured: bool,
    wp_media_configured: bool,
) -> list[Attention]:
    items: list[Attention] = []
    if not tally_reachable:
        items.append(
            Attention("err", f"Tally is not reachable. Prices and stock cannot refresh. {tally_message}".strip())
        )
    if not wc_configured:
        items.append(Attention("err", "The website is not connected, so nothing can be published."))
    elif not wp_media_configured:
        items.append(Attention("warn", "Photos will save here but not upload to the website (WordPress login missing)."))

    last_pull = (
        db.query(SyncRun)
        .filter(SyncRun.direction == "tally_to_local", SyncRun.status == "completed")
        .order_by(SyncRun.id.desc())
        .first()
    )
    if last_pull is None or last_pull.finished_at is None:
        items.append(Attention("warn", "Tally has not been pulled yet.", action="/ops/pipeline/pull", action_label="Pull now"))
    else:
        finished = last_pull.finished_at
        if finished.tzinfo is None:
            finished = finished.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) - finished > timedelta(hours=24):
            when = finished.astimezone().strftime("%d %b, %I:%M %p")
            items.append(
                Attention(
                    "warn",
                    f"Prices and stock were last refreshed on {when}.",
                    action="/ops/pipeline/pull",
                    action_label="Pull now",
                )
            )

    failed = _count(db, Product.publish_state == "failed")
    if failed:
        items.append(Attention("err", f"{failed} item(s) failed to publish.", "/ops/catalogue?view=failed"))

    ready_no_photo = _count(db, Product.publish_state == "ready", Product.primary_image_path.is_(None))
    if ready_no_photo:
        items.append(
            Attention(
                "warn",
                f"{ready_no_photo} item(s) are marked ready but have no photo.",
                "/ops/catalogue?view=all&flag=ready_no_photo",
            )
        )

    live_no_price = _count(db, Product.publish_state == "published", or_(Product.price.is_(None), Product.price <= 0))
    if live_no_price:
        items.append(
            Attention(
                "warn",
                f"{live_no_price} live item(s) have no price, so customers cannot add them to the cart.",
                "/ops/catalogue?view=published&flag=no_price",
            )
        )

    live_out = _count(db, Product.publish_state == "published", Product.qty <= 0)
    if live_out:
        items.append(
            Attention(
                "info",
                f"{live_out} live item(s) are out of stock. You can hide them from the website.",
                "/ops/catalogue?view=published&flag=out_of_stock",
            )
        )

    stale = _count(db, Product.publish_state == "ready", Product.wc_product_id.isnot(None))
    waiting_new = _count(db, Product.publish_state == "ready", Product.wc_product_id.is_(None))
    if stale or waiting_new:
        parts = []
        if waiting_new:
            parts.append(f"{waiting_new} new")
        if stale:
            parts.append(f"{stale} changed")
        items.append(
            Attention(
                "info",
                f"Waiting to publish: {', '.join(parts)}.",
                "/ops/catalogue?view=ready",
                action="/ops/pipeline/publish",
                action_label="Publish now",
            )
        )

    dirty = dirty_name_count(db)
    if dirty:
        items.append(
            Attention(
                "info",
                f"{dirty} name(s) still have stray quotes or extra spaces.",
                action="/ops/pipeline/clean-names",
                action_label="Clean names",
            )
        )

    enquiries = db.query(func.count(Order.id)).filter(Order.status == "enquiry").scalar() or 0
    if enquiries:
        items.append(Attention("info", f"{enquiries} enquiry(ies) waiting for you.", "/ops/orders"))
    return items


def hidden_count(db: Session) -> int:
    return _count(db, Product.publish_state == HIDDEN)


def optional_int(value: Optional[str]) -> Optional[int]:
    return int(value) if value and str(value).isdigit() else None
