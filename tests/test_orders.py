import pytest

from app.orders.confirmation import StaffConfirmationGate, get_confirmation_gate
from app.orders.service import confirm_order, ingest_woocommerce_order, post_order_voucher
from app.tally.types import TallyErr, TallyImportResult, TallyOk


class FakeTally:
    def __init__(self):
        self.calls = 0

    def import_sales_voucher(self, voucher):
        self.calls += 1
        return TallyOk(data=TallyImportResult(created=1, last_voucher_id="V1"))


class FakeWoo:
    def update_order(self, order_id, data):
        return {"id": order_id, **data}


def _payload(oid=55):
    return {
        "id": oid,
        "number": str(oid),
        "customer_id": 9,
        "billing": {"first_name": "Ada", "last_name": "Lovelace", "email": "ada@example.com"},
        "line_items": [
            {"sku": "BTG00001", "name": "BTG00001", "quantity": 2, "price": 50, "total": "100"}
        ],
    }


def test_enquiry_never_auto_vouchers(db_session):
    order = ingest_woocommerce_order(db_session, _payload())
    assert order.status == "enquiry"
    gate = StaffConfirmationGate()
    assert not gate.may_create_voucher(order)
    with pytest.raises(PermissionError):
        post_order_voucher(db_session, order.id, tally=FakeTally(), woo=FakeWoo(), update_wc_status=False)


def test_confirm_then_voucher_idempotent(db_session):
    order = ingest_woocommerce_order(db_session, _payload(77))
    confirm_order(db_session, order.id, actor="admin", tally_ledger_name="Ada Lovelace")
    tally = FakeTally()
    v1 = post_order_voucher(db_session, order.id, tally=tally, woo=FakeWoo(), update_wc_status=False)
    v2 = post_order_voucher(db_session, order.id, tally=tally, woo=FakeWoo(), update_wc_status=False)
    assert v1.id == v2.id
    assert v1.post_status == "posted"
    assert tally.calls == 1


def test_confirmation_gate_factory_staff():
    gate = get_confirmation_gate("staff")
    assert gate.mode == "staff"
    assert gate.requires_staff_action()
