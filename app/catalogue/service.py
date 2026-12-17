"""Stage 2 helpers: staff photo upload and product content edits."""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import BinaryIO, Optional

from sqlalchemy.orm import Session

from app.core.settings import get_settings
from app.identity.sku import normalize_sku
from app.models import Product, ProductImage
from app.woocommerce.media import create_media_client

ALLOWED_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


@dataclass
class PhotoResult:
    saved_path: str
    uploaded: bool
    media_id: Optional[int] = None
    media_url: Optional[str] = None
    note: str = ""


def _safe_name(sku: str, suffix: str) -> str:
    base = _SAFE.sub("-", sku).strip("-") or "item"
    return f"{base}{suffix.lower()}"


def save_photo(
    db: Session,
    product: Product,
    *,
    filename: str,
    stream: BinaryIO,
    upload_to_site: bool = True,
) -> PhotoResult:
    """Save a staff-uploaded photo locally, then push it to WordPress media if possible."""
    settings = get_settings()
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise ValueError(f"Unsupported image type '{suffix}'. Use JPG, PNG, WEBP or GIF.")

    root = Path(settings.image_root)
    root.mkdir(parents=True, exist_ok=True)
    dest = root / _safe_name(product.sku, suffix)
    with dest.open("wb") as fh:
        shutil.copyfileobj(stream, fh)

    product.primary_image_path = str(dest)
    product.image_status = "local"
    sku_norm = normalize_sku(product.sku)
    existing = (
        db.query(ProductImage)
        .filter(ProductImage.sku_normalized == sku_norm, ProductImage.local_path == str(dest))
        .one_or_none()
    )
    if existing is None:
        db.add(
            ProductImage(
                product_id=product.id,
                sku=product.sku,
                sku_normalized=sku_norm,
                local_path=str(dest),
                match_status="uploaded",
            )
        )

    result = PhotoResult(saved_path=str(dest), uploaded=False)

    if upload_to_site and settings.wp_media_configured:
        try:
            media = create_media_client().upload(dest, title=product.name)
            product.wc_image_id = media.media_id
            product.wc_image_url = media.source_url
            product.image_status = "on_site"
            result.uploaded = True
            result.media_id = media.media_id
            result.media_url = media.source_url
        except Exception as exc:  # noqa: BLE001 — local copy is still saved
            result.note = f"Saved locally. Website upload failed: {exc}"
    elif upload_to_site:
        result.note = "Saved locally. Add WP_USERNAME and WP_APP_PASSWORD to push photos to the site."

    if product.publish_state == "draft" and product.primary_image_path:
        product.publish_state = "draft"
    db.flush()
    return result


def update_product_content(
    db: Session,
    product: Product,
    *,
    description: Optional[str] = None,
    category_name: Optional[str] = None,
    tags: Optional[str] = None,
    wc_category_id: Optional[int] = None,
    listed: Optional[bool] = None,
    mark_ready: Optional[bool] = None,
) -> Product:
    from app.catalogue.taxonomies import format_tags

    if description is not None:
        product.description = description.strip() or None
        product.description_source = "staff"
    if category_name is not None:
        product.category_name = category_name.strip() or None
    if tags is not None:
        product.tags = format_tags([tags]) or None
    if wc_category_id is not None:
        product.wc_category_id = wc_category_id or None
    if listed is not None:
        product.listed = listed
        if not listed:
            product.publish_state = "draft"
    if mark_ready is not None:
        if mark_ready:
            product.listed = True
            if product.publish_state not in {"published"}:
                product.publish_state = "ready"
        else:
            product.publish_state = "draft"
    product.updated_at = datetime.now(timezone.utc)
    db.flush()
    return product
