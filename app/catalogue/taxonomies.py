"""Named catalogues, tags, and WhatsApp sharing helpers."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Iterable, Optional
from urllib.parse import quote

from sqlalchemy.orm import Session

from app.core.settings import get_settings
from app.models import Catalogue, Product, ProductCatalogue

_SLUG_SAFE = re.compile(r"[^a-z0-9]+")


def slugify(name: str) -> str:
    slug = _SLUG_SAFE.sub("-", name.strip().lower()).strip("-")
    return slug or "catalogue"


def parse_tags(raw: Optional[str]) -> list[str]:
    if not raw:
        return []
    seen: set[str] = set()
    out: list[str] = []
    for part in raw.split(","):
        tag = part.strip()
        if not tag:
            continue
        key = tag.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(tag)
    return out


def format_tags(tags: Iterable[str]) -> str:
    return ", ".join(parse_tags(",".join(tags)))


def create_catalogue(db: Session, name: str, *, note: Optional[str] = None) -> Catalogue:
    clean = name.strip()
    if not clean:
        raise ValueError("Catalogue name is required.")
    existing = db.query(Catalogue).filter(Catalogue.name == clean).one_or_none()
    if existing:
        raise ValueError(f"Catalogue '{clean}' already exists.")
    base = slugify(clean)
    slug = base
    n = 2
    while db.query(Catalogue).filter(Catalogue.slug == slug).one_or_none():
        slug = f"{base}-{n}"
        n += 1
    row = Catalogue(name=clean, slug=slug, note=(note or "").strip() or None)
    db.add(row)
    db.flush()
    return row


def set_product_catalogues(db: Session, product: Product, catalogue_ids: list[int]) -> None:
    wanted = set(catalogue_ids)
    existing = {link.catalogue_id: link for link in product.catalogue_links}
    for cid, link in list(existing.items()):
        if cid not in wanted:
            db.delete(link)
    for cid in wanted:
        if cid not in existing:
            db.add(ProductCatalogue(product_id=product.id, catalogue_id=cid))
    db.flush()


def add_products_to_catalogue(db: Session, catalogue_id: int, product_ids: list[int]) -> int:
    catalogue = db.get(Catalogue, catalogue_id)
    if catalogue is None:
        raise ValueError("Catalogue not found.")
    added = 0
    for pid in product_ids:
        product = db.get(Product, pid)
        if product is None:
            continue
        link = (
            db.query(ProductCatalogue)
            .filter(
                ProductCatalogue.product_id == pid,
                ProductCatalogue.catalogue_id == catalogue_id,
            )
            .one_or_none()
        )
        if link is None:
            db.add(ProductCatalogue(product_id=pid, catalogue_id=catalogue_id))
            added += 1
    db.flush()
    return added


def product_catalogue_ids(product: Product) -> list[int]:
    return [link.catalogue_id for link in product.catalogue_links]


@dataclass
class SharePayload:
    title: str
    text: str
    url: Optional[str]
    whatsapp_url: str
    ready: bool
    note: str = ""


def catalogue_share(catalogue: Catalogue) -> SharePayload:
    settings = get_settings()
    site = settings.wc_base_url.rstrip("/")
    if not catalogue.wc_category_id or not site:
        return SharePayload(
            title=catalogue.name,
            text="",
            url=None,
            whatsapp_url="#",
            ready=False,
            note="Publish this catalogue once so the website category exists, then share.",
        )
    url = f"{site}/product-category/{catalogue.slug}/"
    text = f"{catalogue.name} catalogue from {settings.business_name}\n{url}"
    return SharePayload(
        title=catalogue.name,
        text=text,
        url=url,
        whatsapp_url=f"https://wa.me/?text={quote(text)}",
        ready=True,
    )


def selected_products_share(products: list[Product]) -> SharePayload:
    settings = get_settings()
    site = settings.wc_base_url.rstrip("/")
    lines = [f"{settings.business_name} — selected items:"]
    for p in products:
        price = f"₹{p.price:.2f}" if p.price is not None else "price on request"
        line = f"• {p.name} ({p.sku}) — {price}"
        if p.wc_product_id and site and p.publish_state == "published":
            # Stable WordPress permalink by post id (slug may differ from SKU).
            line += f"\n  {site}/?p={p.wc_product_id}"
        lines.append(line)
    text = "\n".join(lines)
    return SharePayload(
        title="Selected products",
        text=text,
        url=None,
        whatsapp_url=f"https://wa.me/?text={quote(text)}",
        ready=bool(products),
        note="" if products else "Select at least one product.",
    )
