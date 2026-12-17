from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

from sqlalchemy.orm import Session

from app.core.settings import get_settings
from app.identity.sku import normalize_sku
from app.models import Product, ProductImage

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}


@dataclass
class ImageMatchReport:
    matched: list[dict] = field(default_factory=list)
    missing_for_skus: list[str] = field(default_factory=list)
    orphan_files: list[str] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)


def iter_image_files(root: str | Path) -> Iterable[Path]:
    root_path = Path(root)
    if not root_path.exists():
        return []
    files: list[Path] = []
    for dirpath, _, filenames in os.walk(root_path):
        for name in filenames:
            p = Path(dirpath) / name
            if p.suffix.lower() in IMAGE_EXTENSIONS:
                files.append(p)
    return files


def match_images_to_skus(
    db: Session,
    *,
    image_root: Optional[str] = None,
    skus: Optional[list[str]] = None,
) -> ImageMatchReport:
    """Exact basename (without extension) ↔ SKU after normalize_sku. No fuzzy."""
    settings = get_settings()
    root = image_root or settings.image_root
    report = ImageMatchReport()

    if skus is None:
        skus = [p.sku for p in db.query(Product).filter(Product.active.is_(True)).all()]

    sku_by_norm = {normalize_sku(s): s for s in skus if normalize_sku(s)}
    seen_files: dict[str, str] = {}

    for path in iter_image_files(root):
        stem_norm = normalize_sku(path.stem)
        if not stem_norm:
            continue
        if stem_norm in seen_files:
            report.duplicates.append(str(path))
            continue
        seen_files[stem_norm] = str(path)
        if stem_norm in sku_by_norm:
            report.matched.append(
                {
                    "sku": sku_by_norm[stem_norm],
                    "sku_normalized": stem_norm,
                    "path": str(path),
                }
            )
        else:
            report.orphan_files.append(str(path))

    matched_norms = {m["sku_normalized"] for m in report.matched}
    for norm, sku in sku_by_norm.items():
        if norm not in matched_norms:
            report.missing_for_skus.append(sku)

    return report


def bulk_import_images(
    db: Session,
    *,
    image_root: Optional[str] = None,
    dry_run: bool = False,
) -> ImageMatchReport:
    """Register matched local images against products. Does not upload to WC unless called elsewhere."""
    settings = get_settings()
    if not settings.enable_bulk_image_import:
        raise PermissionError("Bulk image import is disabled for this instance.")

    report = match_images_to_skus(db, image_root=image_root)
    if dry_run:
        return report

    for item in report.matched:
        product = (
            db.query(Product)
            .filter(Product.sku_normalized == item["sku_normalized"])
            .one_or_none()
        )
        existing = (
            db.query(ProductImage)
            .filter(
                ProductImage.sku_normalized == item["sku_normalized"],
                ProductImage.local_path == item["path"],
            )
            .one_or_none()
        )
        if existing:
            continue
        row = ProductImage(
            product_id=product.id if product else None,
            sku=item["sku"],
            sku_normalized=item["sku_normalized"],
            local_path=item["path"],
            match_status="matched",
        )
        db.add(row)
        if product:
            product.image_status = "local_matched"
    db.flush()
    return report
