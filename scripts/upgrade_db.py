"""Add any missing catalogue columns/tables to an existing instance database.

Safe to run repeatedly. Use this for local SQLite instances; production
PostgreSQL deployments should use `alembic upgrade head`.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sqlalchemy import inspect, text

from app.core.db import SessionLocal, engine, init_db
from app.core.instance_config import ensure_defaults

NEW_COLUMNS = {
    "description": "TEXT",
    "primary_image_path": "VARCHAR(1024)",
    "wc_image_id": "INTEGER",
    "wc_image_url": "VARCHAR(1024)",
    "category_name": "VARCHAR(255)",
    "wc_category_id": "INTEGER",
    "tags": "VARCHAR(1024)",
    "listed": "BOOLEAN DEFAULT 0",
    "publish_state": "VARCHAR(32) DEFAULT 'draft'",
    "publish_error": "TEXT",
    "last_published_at": "TIMESTAMP",
}


def main() -> None:
    init_db()
    inspector = inspect(engine)
    existing = {c["name"] for c in inspector.get_columns("products")}
    added = []
    with engine.begin() as conn:
        for name, ddl in NEW_COLUMNS.items():
            if name in existing:
                continue
            conn.execute(text(f"ALTER TABLE products ADD COLUMN {name} {ddl}"))
            added.append(name)
        if added:
            conn.execute(
                text("UPDATE products SET publish_state = 'draft' WHERE publish_state IS NULL")
            )
            conn.execute(text("UPDATE products SET listed = 0 WHERE listed IS NULL"))

    # Named catalogues + membership are created via init_db / create_all.
    with SessionLocal() as db:
        ensure_defaults(db)
        db.commit()

    tables = set(inspect(engine).get_table_names())
    print(f"Added columns: {added or 'none (already up to date)'}")
    print(
        "Catalogue tables:",
        "ok" if {"catalogues", "product_catalogues"} <= tables else "missing",
    )


if __name__ == "__main__":
    main()
