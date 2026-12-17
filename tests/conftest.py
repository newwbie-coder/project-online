import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

# Force test settings before app imports mutate cache
os.environ["INSTANCE_ID"] = "test-toys"
os.environ["BUSINESS_NAME"] = "Test Toys"
os.environ["DATABASE_URL"] = "sqlite+pysqlite:///:memory:"
os.environ["SECRET_KEY"] = "test-secret-key"
os.environ["ADMIN_USERNAME"] = "admin"
os.environ["ADMIN_PASSWORD"] = "admin"
os.environ["ENABLE_QUICKSELL_MIGRATION"] = "true"
os.environ["ENABLE_BULK_IMAGE_IMPORT"] = "true"
os.environ["CONFIRMATION_MODE"] = "staff"
os.environ["WC_WEBHOOK_SECRET"] = "whsec"

from app.core import settings as settings_mod
from app.core.db import Base, get_db
from app.core.instance_config import ensure_defaults
from app.main import create_app


@pytest.fixture()
def db_session():
    settings_mod.clear_settings_cache()
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    session = Session()
    ensure_defaults(session)
    session.commit()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture()
def client(db_session):
    settings_mod.clear_settings_cache()
    app = create_app()

    def _override():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[get_db] = _override
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture()
def auth_header(client):
    res = client.post("/api/auth/login", json={"username": "admin", "password": "admin"})
    assert res.status_code == 200
    token = res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def tmp_images(tmp_path: Path):
    img = tmp_path / "BTG00001.jpg"
    img.write_bytes(b"fake")
    (tmp_path / "ORPHAN.jpg").write_bytes(b"x")
    return tmp_path
