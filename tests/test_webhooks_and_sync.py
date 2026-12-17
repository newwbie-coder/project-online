import base64
import hashlib
import hmac
import json

from app.catalogue.pipeline import publish_to_woocommerce, pull_from_tally
from app.catalogue.service import update_product_content
from app.models import Product
from app.tally.types import TallyOk, TallyStockEntry


class FakeTallyChart:
    def fetch_stock_chart(self, **kwargs):
        return TallyOk(
            data=[
                TallyStockEntry(name="BTG00001", qty=3, price=99.0, parent="Soft Toys"),
                TallyStockEntry(name="BTG00002", qty=0, price=10.0, parent="Soft Toys"),
            ]
        )


class FakeWooSync:
    def __init__(self):
        self.base_url = "https://example.test"
        self.consumer_key = "ck_test"
        self.consumer_secret = "cs_test"
        self.created = []
        self.updated = []

    def get_product_by_sku(self, sku):
        return None

    def create_product(self, data):
        pid = 1000 + len(self.created)
        self.created.append(data)
        return {"id": pid, **data}

    def update_product(self, product_id, data):
        self.updated.append((product_id, data))
        return {"id": product_id, **data}


def test_pull_dry_run_writes_nothing(db_session):
    result = pull_from_tally(db_session, tally=FakeTallyChart(), dry_run=True)
    assert result.ok
    assert result.counts["new"] == 2
    assert db_session.query(Product).count() == 0


def test_pull_then_publish_requires_staff_approval(db_session):
    pull = pull_from_tally(db_session, tally=FakeTallyChart())
    assert pull.ok
    assert db_session.query(Product).count() == 2

    woo = FakeWooSync()
    # Nothing is approved yet, so nothing may reach the website.
    first = publish_to_woocommerce(db_session, woo=woo)
    assert first.counts.get("selected") == 0
    assert woo.created == []

    product = db_session.query(Product).filter(Product.sku == "BTG00001").one()
    update_product_content(db_session, product, description="Nice toy", mark_ready=True)

    second = publish_to_woocommerce(db_session, woo=woo)
    assert second.ok
    assert len(woo.created) == 1
    assert woo.created[0]["sku"] == "BTG00001"
    assert woo.created[0]["description"] == "Nice toy"
    assert product.publish_state == "published"


def test_pull_is_incremental(db_session):
    pull_from_tally(db_session, tally=FakeTallyChart())
    again = pull_from_tally(db_session, tally=FakeTallyChart())
    assert again.counts["unchanged"] == 2
    assert again.counts["new"] == 0


def test_webhook_signature_and_ingest(client, auth_header):
    payload = {
        "id": 501,
        "number": "501",
        "billing": {"first_name": "Bob", "email": "bob@example.com"},
        "line_items": [{"sku": "BTG00001", "quantity": 1, "price": 5, "total": "5"}],
    }
    body = json.dumps(payload).encode("utf-8")
    sig = base64.b64encode(hmac.new(b"whsec", body, hashlib.sha256).digest()).decode()
    headers = {
        "Content-Type": "application/json",
        "X-WC-Webhook-Signature": sig,
        "X-WC-Webhook-Topic": "order.created",
        "X-WC-Webhook-Delivery-ID": "del-1",
    }
    res = client.post("/api/webhooks/woocommerce", content=body, headers=headers)
    assert res.status_code == 200
    assert res.json()["status"] == "enquiry"

    res2 = client.post("/api/webhooks/woocommerce", content=body, headers=headers)
    assert res2.json().get("duplicate") is True

    listed = client.get("/api/orders", headers=auth_header)
    assert listed.status_code == 200
    assert listed.json()[0]["status"] == "enquiry"


def test_health(client):
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json()["instance_id"] == "test-toys"
