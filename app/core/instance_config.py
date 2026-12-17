"""Load/store non-secret instance settings from DB with env defaults."""

from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from app.core.settings import Settings, get_settings
from app.models import InstanceSetting

DEFAULT_SYNC_POLICY = {
    "overwrite_name": True,
    "overwrite_sku": True,
    "overwrite_regular_price": True,
    "overwrite_stock_quantity": True,
    "overwrite_categories": True,
    "overwrite_description": False,
    "overwrite_images": False,
    "overwrite_short_description": False,
}


def get_setting(db: Session, key: str, default: Any = None) -> Any:
    row = db.get(InstanceSetting, key)
    if row is None:
        return default
    return row.value


def set_setting(db: Session, key: str, value: Any) -> InstanceSetting:
    row = db.get(InstanceSetting, key)
    if row is None:
        row = InstanceSetting(key=key, value=value)
        db.add(row)
    else:
        row.value = value
    db.flush()
    return row


def ensure_defaults(db: Session, settings: Settings | None = None) -> dict[str, Any]:
    settings = settings or get_settings()
    defaults = {
        "price_level": settings.default_price_level,
        "default_godown": None,
        "stock_group_allowlist": [],
        "stock_group_denylist": [],
        "sales_voucher_type": settings.default_sales_voucher_type,
        "sales_ledger": settings.default_sales_ledger,
        "party_ledger_parent": "Sundry Debtors",
        "sync_policy": DEFAULT_SYNC_POLICY,
        "confirmation_mode": settings.confirmation_mode,
        "tdl_stock_report": "Toy Hub Stock Chart",
        "tdl_price_report": "Toy Hub Cash Price List",
        "whatsapp_number": None,
        "show_prices_on_website": True,
        "show_stock_on_website": True,
    }
    out: dict[str, Any] = {}
    for key, value in defaults.items():
        existing = db.get(InstanceSetting, key)
        if existing is None:
            db.add(InstanceSetting(key=key, value=value))
            out[key] = value
        else:
            out[key] = existing.value
    db.flush()
    return out


def all_settings(db: Session) -> dict[str, Any]:
    rows = db.query(InstanceSetting).all()
    return {r.key: r.value for r in rows}


def sync_policy(db: Session) -> dict[str, bool]:
    policy = get_setting(db, "sync_policy", DEFAULT_SYNC_POLICY) or DEFAULT_SYNC_POLICY
    merged = dict(DEFAULT_SYNC_POLICY)
    if isinstance(policy, dict):
        merged.update({k: bool(v) for k, v in policy.items() if k in DEFAULT_SYNC_POLICY})
    return merged
