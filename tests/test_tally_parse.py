from app.tally.parse import parse_import_response, parse_qty_collection, parse_tdl_stock_report
from app.tally.requests import build_sales_voucher_import
from app.tally.types import TallyConnectionConfig, TallyVoucherInput, TallyVoucherLine


def test_parse_tdl_stock():
    xml = """
    <ENVELOPE><BODY>
      <TSHITEM><NAME>BTG00001</NAME><QTY>5 Pcs</QTY></TSHITEM>
      <TSHITEM><NAME>btg00001</NAME><QTY>9 Pcs</QTY></TSHITEM>
      <TSHITEM><NAME>BTG00002</NAME><QTY>2</QTY></TSHITEM>
    </BODY></ENVELOPE>
    """
    rows = parse_tdl_stock_report(xml)
    # duplicate normalized SKU kept first only
    assert len(rows) == 2
    assert rows[0].name == "BTG00001"
    assert rows[0].qty == 5


def test_parse_qty_collection():
    xml = """
    <ENVELOPE>
      <STOCKITEM NAME="Alpha"><CLOSINGBALANCE>3 Pcs</CLOSINGBALANCE><PARENT>Toys</PARENT></STOCKITEM>
      <STOCKITEM NAME="Beta"><NAME>Beta</NAME><CLOSINGBALANCE>-1</CLOSINGBALANCE></STOCKITEM>
    </ENVELOPE>
    """
    rows = parse_qty_collection(xml)
    assert rows[0].qty == 3
    assert rows[1].qty == 0


def test_sales_voucher_xml_contains_reference():
    cfg = TallyConnectionConfig(company="Test Co")
    voucher = TallyVoucherInput(
        voucher_type="Sales",
        date="20261214",
        party_ledger_name="Walk-in",
        reference="WC-100",
        lines=[TallyVoucherLine(stock_item_name="BTG00001", quantity=1, rate=10, amount=10)],
    )
    xml = build_sales_voucher_import(cfg, voucher)
    assert "WC-100" in xml
    assert "BTG00001" in xml
    assert "Import Data" in xml


def test_parse_import_response():
    raw = "<RESPONSE><CREATED>1</CREATED><ERRORS>0</ERRORS><LASTVCHID>123</LASTVCHID></RESPONSE>"
    result = parse_import_response(raw)
    assert result.created == 1
    assert result.last_voucher_id == "123"
