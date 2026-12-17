"""SQLAlchemy models for a single business instance database."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Optional

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import JSON

from app.core.db import Base

# Portable JSON type (JSONB on Postgres, JSON elsewhere)
JsonType = JSON().with_variant(JSONB(), "postgresql")


class InstanceSetting(Base):
    """Key/value instance configuration (non-secret)."""

    __tablename__ = "instance_settings"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value: Mapped[Any] = mapped_column(JsonType, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class Product(Base):
    __tablename__ = "products"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sku: Mapped[str] = mapped_column(String(255), nullable=False)
    sku_normalized: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    name: Mapped[str] = mapped_column(String(512), nullable=False)
    tally_parent: Mapped[Optional[str]] = mapped_column(String(255))
    unit: Mapped[Optional[str]] = mapped_column(String(64), default="pcs")
    price: Mapped[Optional[float]] = mapped_column(Float)
    qty: Mapped[float] = mapped_column(Float, default=0.0)
    wc_product_id: Mapped[Optional[int]] = mapped_column(Integer, unique=True)
    description_source: Mapped[str] = mapped_column(String(32), default="website")
    image_status: Mapped[str] = mapped_column(String(32), default="unknown")
    last_tally_hash: Mapped[Optional[str]] = mapped_column(String(64))
    last_synced_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    active: Mapped[bool] = mapped_column(Boolean, default=True)

    # Stage 2 (staff enrichment) — website-owned content, never overwritten by Tally
    description: Mapped[Optional[str]] = mapped_column(Text)
    primary_image_path: Mapped[Optional[str]] = mapped_column(String(1024))
    wc_image_id: Mapped[Optional[int]] = mapped_column(Integer)
    wc_image_url: Mapped[Optional[str]] = mapped_column(String(1024))
    category_name: Mapped[Optional[str]] = mapped_column(String(255))
    wc_category_id: Mapped[Optional[int]] = mapped_column(Integer)
    # Comma-separated staff tags; WooCommerce tag ids are resolved at publish time.
    tags: Mapped[Optional[str]] = mapped_column(String(1024))

    # Stage 3 (publish) — explicit staff control, nothing goes live by accident
    listed: Mapped[bool] = mapped_column(Boolean, default=False)
    publish_state: Mapped[str] = mapped_column(String(32), default="draft")
    # draft | ready | published | failed
    publish_error: Mapped[Optional[str]] = mapped_column(Text)
    last_published_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    images: Mapped[list["ProductImage"]] = relationship(back_populates="product")
    catalogue_links: Mapped[list["ProductCatalogue"]] = relationship(
        back_populates="product", cascade="all, delete-orphan"
    )


class Catalogue(Base):
    """Named staff catalogue (Birthday, Wedding, Retail). One product can belong to many."""

    __tablename__ = "catalogues"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    slug: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    note: Mapped[Optional[str]] = mapped_column(String(512))
    wc_category_id: Mapped[Optional[int]] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    product_links: Mapped[list["ProductCatalogue"]] = relationship(
        back_populates="catalogue", cascade="all, delete-orphan"
    )


class ProductCatalogue(Base):
    __tablename__ = "product_catalogues"
    __table_args__ = (UniqueConstraint("product_id", "catalogue_id", name="uq_product_catalogue"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True)
    catalogue_id: Mapped[int] = mapped_column(
        ForeignKey("catalogues.id", ondelete="CASCADE"), nullable=False, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    product: Mapped[Product] = relationship(back_populates="catalogue_links")
    catalogue: Mapped[Catalogue] = relationship(back_populates="product_links")


class CategoryMap(Base):
    __tablename__ = "category_maps"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tally_group: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    tally_group_normalized: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    wc_category_id: Mapped[int] = mapped_column(Integer, nullable=False)
    wc_category_name: Mapped[Optional[str]] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ProductImage(Base):
    __tablename__ = "product_images"
    __table_args__ = (UniqueConstraint("sku_normalized", "local_path", name="uq_image_sku_path"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    product_id: Mapped[Optional[int]] = mapped_column(ForeignKey("products.id", ondelete="SET NULL"))
    sku: Mapped[str] = mapped_column(String(255), nullable=False)
    sku_normalized: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    local_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    wc_media_id: Mapped[Optional[int]] = mapped_column(Integer)
    match_status: Mapped[str] = mapped_column(String(32), default="matched")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    product: Mapped[Optional[Product]] = relationship(back_populates="images")


class Customer(Base):
    __tablename__ = "customers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    wc_customer_id: Mapped[Optional[int]] = mapped_column(Integer, unique=True)
    email: Mapped[Optional[str]] = mapped_column(String(255), index=True)
    phone: Mapped[Optional[str]] = mapped_column(String(64))
    name: Mapped[Optional[str]] = mapped_column(String(255))
    tally_ledger_name: Mapped[Optional[str]] = mapped_column(String(255))
    mapping_status: Mapped[str] = mapped_column(String(32), default="unmapped")
    raw: Mapped[Optional[Any]] = mapped_column(JsonType)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    orders: Mapped[list["Order"]] = relationship(back_populates="customer")


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    wc_order_id: Mapped[int] = mapped_column(Integer, unique=True, nullable=False, index=True)
    wc_order_number: Mapped[Optional[str]] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32), default="enquiry", index=True)
    # enquiry | staff_confirmed | voucher_pending | voucher_posted | failed | cancelled
    customer_id: Mapped[Optional[int]] = mapped_column(ForeignKey("customers.id", ondelete="SET NULL"))
    payload: Mapped[Any] = mapped_column(JsonType, nullable=False)
    confirmed_by: Mapped[Optional[str]] = mapped_column(String(128))
    confirmed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    failure_reason: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    customer: Mapped[Optional[Customer]] = relationship(back_populates="orders")
    vouchers: Mapped[list["OrderVoucher"]] = relationship(back_populates="order")


class OrderVoucher(Base):
    __tablename__ = "order_vouchers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    tally_voucher_id: Mapped[Optional[str]] = mapped_column(String(128))
    tally_voucher_number: Mapped[Optional[str]] = mapped_column(String(128))
    post_status: Mapped[str] = mapped_column(String(32), default="pending")
    # pending | posted | failed
    raw_response: Mapped[Optional[str]] = mapped_column(Text)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    order: Mapped[Order] = relationship(back_populates="vouchers")


class SyncRun(Base):
    __tablename__ = "sync_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    direction: Mapped[str] = mapped_column(String(32), nullable=False)  # tally_to_wc | wc_to_tally
    mode: Mapped[str] = mapped_column(String(32), nullable=False)  # full|incremental|manual|dry_run|scheduled
    dry_run: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(32), default="running")
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    total: Mapped[int] = mapped_column(Integer, default=0)
    created_count: Mapped[int] = mapped_column(Integer, default=0)
    updated_count: Mapped[int] = mapped_column(Integer, default=0)
    skipped_count: Mapped[int] = mapped_column(Integer, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, default=0)
    message: Mapped[Optional[str]] = mapped_column(Text)

    items: Mapped[list["SyncRunItem"]] = relationship(back_populates="run")


class SyncRunItem(Base):
    __tablename__ = "sync_run_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("sync_runs.id", ondelete="CASCADE"), nullable=False, index=True)
    sku: Mapped[str] = mapped_column(String(255), nullable=False)
    action: Mapped[str] = mapped_column(String(64), nullable=False)
    success: Mapped[bool] = mapped_column(Boolean, default=True)
    error: Mapped[Optional[str]] = mapped_column(Text)
    detail: Mapped[Optional[Any]] = mapped_column(JsonType)

    run: Mapped[SyncRun] = relationship(back_populates="items")


class Job(Base):
    __tablename__ = "jobs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    job_type: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    payload: Mapped[Any] = mapped_column(JsonType, default=dict)
    status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    # pending | running | succeeded | failed | cancelled
    run_after: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=5)
    last_error: Mapped[Optional[str]] = mapped_column(Text)
    locked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    actor: Mapped[str] = mapped_column(String(128), nullable=False)
    action: Mapped[str] = mapped_column(String(128), nullable=False)
    entity_type: Mapped[Optional[str]] = mapped_column(String(64))
    entity_id: Mapped[Optional[str]] = mapped_column(String(128))
    before: Mapped[Optional[Any]] = mapped_column(JsonType)
    after: Mapped[Optional[Any]] = mapped_column(JsonType)
    ip: Mapped[Optional[str]] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class WebhookEvent(Base):
    __tablename__ = "webhook_events"
    __table_args__ = (UniqueConstraint("provider", "delivery_id", name="uq_webhook_delivery"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    delivery_id: Mapped[str] = mapped_column(String(255), nullable=False)
    topic: Mapped[Optional[str]] = mapped_column(String(128))
    payload: Mapped[Optional[Any]] = mapped_column(JsonType)
    processed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
