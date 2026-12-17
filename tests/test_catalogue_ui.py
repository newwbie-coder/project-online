import io

from app.catalogue.service import save_photo, update_product_content
from app.models import Product


def _product(db):
    p = Product(sku="BTG00001", sku_normalized="BTG00001", name="BTG00001", qty=2, price=50.0)
    db.add(p)
    db.flush()
    return p


def test_save_photo_stores_local_copy(db_session, tmp_path, monkeypatch):
    monkeypatch.setenv("IMAGE_ROOT", str(tmp_path))
    from app.core import settings as settings_mod

    settings_mod.clear_settings_cache()
    product = _product(db_session)
    result = save_photo(
        db_session, product, filename="photo.jpg", stream=io.BytesIO(b"fake-bytes")
    )
    assert result.saved_path.endswith("BTG00001.jpg")
    assert product.primary_image_path
    assert product.image_status == "local"
    settings_mod.clear_settings_cache()


def test_mark_ready_and_unlist(db_session):
    product = _product(db_session)
    update_product_content(db_session, product, description="A toy", mark_ready=True)
    assert product.listed is True
    assert product.publish_state == "ready"
    assert product.description == "A toy"

    update_product_content(db_session, product, mark_ready=False)
    assert product.publish_state == "draft"


def test_ops_pages_require_login(client):
    for path in ["/ops/", "/ops/catalogue", "/ops/orders", "/ops/activity"]:
        res = client.get(path, follow_redirects=False)
        assert res.status_code == 303
        assert res.headers["location"] == "/ops/login"


def test_ops_login_and_catalogue(client):
    res = client.post(
        "/ops/login", data={"username": "admin", "password": "admin"}, follow_redirects=False
    )
    assert res.status_code == 303
    page = client.get("/ops/catalogue")
    assert page.status_code == 200
    assert "Catalogue" in page.text
