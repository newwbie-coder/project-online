"""Bootstrap database tables and default instance settings for this deployment."""

from pathlib import Path

from app.core.db import SessionLocal, init_db
from app.core.instance_config import ensure_defaults
from app.core.settings import get_settings


def main() -> None:
    settings = get_settings()
    Path(settings.image_root).mkdir(parents=True, exist_ok=True)
    Path("data").mkdir(parents=True, exist_ok=True)
    print(f"Instance: {settings.instance_id} ({settings.business_name})")
    print(f"Database: {settings.database_url}")
    init_db()
    with SessionLocal() as db:
        keys = ensure_defaults(db)
        db.commit()
    print(f"Defaults ready ({len(keys)} settings).")
    print("Next: alembic upgrade head (Postgres) or start API for SQLite bootstrap.")


if __name__ == "__main__":
    main()
