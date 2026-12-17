from __future__ import annotations

import csv
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from openpyxl import load_workbook
from sqlalchemy.orm import Session

from app.core.settings import get_settings
from app.identity.sku import is_blank, normalize_sku
from app.images.service import match_images_to_skus
from app.models import Product


@dataclass
class QuicksellImportReport:
    total_rows: int = 0
    valid_skus: int = 0
    created: int = 0
    updated: int = 0
    skipped_duplicates: int = 0
    invalid_skus: list[str] = field(default_factory=list)
    duplicate_skus: list[str] = field(default_factory=list)
    missing_images: list[str] = field(default_factory=list)
    matched_images: int = 0
    dry_run: bool = False
    field_map_used: dict[str, str] = field(default_factory=dict)


DEFAULT_FIELD_MAP = {
    "sku": "Sku",
    "name": "Product Name",
    "price": "Product Price",
    "qty": "Available quantity",
}


def _read_rows(path: str | Path) -> tuple[list[str], list[dict[str, Any]]]:
    path = Path(path)
    if path.suffix.lower() in {".xlsx", ".xlsm", ".xltx", ".xltm"}:
        wb = load_workbook(path, read_only=True, data_only=True)
        ws = wb.active
        rows_iter = ws.iter_rows(values_only=True)
        header_row = next(rows_iter, None)
        if not header_row:
            return [], []
        headers = [str(h).strip() if h is not None else "" for h in header_row]
        out: list[dict[str, Any]] = []
        for values in rows_iter:
            row = {headers[i]: values[i] if i < len(values) else None for i in range(len(headers))}
            out.append(row)
        wb.close()
        return headers, out

    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        headers = list(reader.fieldnames or [])
        return headers, list(reader)


def _col(headers: list[str], candidates: list[str]) -> Optional[str]:
    lower = {h.strip().lower(): h for h in headers if h}
    for cand in candidates:
        key = cand.strip().lower()
        if key in lower:
            return lower[key]
    return None


def _to_float(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def import_quicksell_catalogue(
    db: Session,
    file_path: str | Path,
    *,
    field_map: Optional[dict[str, str]] = None,
    image_root: Optional[str] = None,
    dry_run: bool = False,
    category_map: Optional[dict[str, str]] = None,
) -> QuicksellImportReport:
    """Excel/CSV QuickSell import — enabled only when ENABLE_QUICKSELL_MIGRATION=true."""
    settings = get_settings()
    if not settings.enable_quicksell_migration:
        raise PermissionError(
            "QuickSell migration is disabled for this instance "
            "(set ENABLE_QUICKSELL_MIGRATION=true only on Bunty Toys)."
        )

    headers, rows = _read_rows(file_path)
    report = QuicksellImportReport(dry_run=dry_run, total_rows=len(rows))

    fmap = dict(DEFAULT_FIELD_MAP)
    if field_map:
        fmap.update(field_map)

    sku_col = fmap.get("sku") if fmap.get("sku") in headers else _col(
        headers, ["Sku", "SKU", "sku", "Product id"]
    )
    name_col = fmap.get("name") if fmap.get("name") in headers else _col(
        headers, ["Product Name", "Name", "name"]
    )
    price_col = fmap.get("price") if fmap.get("price") in headers else _col(
        headers, ["Product Price", "Price", "price"]
    )
    qty_col = fmap.get("qty") if fmap.get("qty") in headers else _col(
        headers, ["Available quantity", "Inventory", "qty", "Quantity"]
    )

    if not sku_col:
        raise ValueError("Could not find SKU column in file")

    report.field_map_used = {
        "sku": str(sku_col),
        "name": str(name_col) if name_col else "",
        "price": str(price_col) if price_col else "",
        "qty": str(qty_col) if qty_col else "",
    }

    seen: set[str] = set()
    original_skus: list[str] = []
    for row in rows:
        raw_sku = row.get(sku_col)
        if is_blank(raw_sku):
            report.invalid_skus.append("(blank)")
            continue
        sku = str(raw_sku).strip()
        sku_norm = normalize_sku(sku)
        if not sku_norm:
            report.invalid_skus.append(sku)
            continue
        if sku_norm in seen:
            report.duplicate_skus.append(sku)
            report.skipped_duplicates += 1
            continue
        seen.add(sku_norm)
        original_skus.append(sku)
        report.valid_skus += 1

        name_val = row.get(name_col) if name_col else None
        name = str(name_val).strip() if not is_blank(name_val) else sku
        price = _to_float(row.get(price_col)) if price_col else None
        qty = _to_float(row.get(qty_col)) if qty_col else 0.0
        qty = qty if qty is not None else 0.0

        existing = db.query(Product).filter(Product.sku_normalized == sku_norm).one_or_none()
        if dry_run:
            if existing:
                report.updated += 1
            else:
                report.created += 1
            continue

        if existing:
            existing.sku = sku
            existing.name = name
            if price is not None:
                existing.price = price
            existing.qty = qty
            report.updated += 1
        else:
            db.add(
                Product(
                    sku=sku,
                    sku_normalized=sku_norm,
                    name=name,
                    price=price,
                    qty=qty,
                    description_source="migration",
                )
            )
            report.created += 1

    if not dry_run:
        db.flush()

    try:
        img_report = match_images_to_skus(
            db,
            image_root=image_root,
            skus=original_skus if dry_run else None,
        )
        report.missing_images = img_report.missing_for_skus
        report.matched_images = len(img_report.matched)
    except Exception:  # noqa: BLE001
        pass

    _ = category_map
    return report
