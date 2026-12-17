from app.identity.sku import normalize_sku, parse_tally_price, parse_tally_qty


def test_normalize_sku_exact_case_insensitive():
    assert normalize_sku("btg00001") == "BTG00001"
    assert normalize_sku("BTG 00001") == "BTG 00001"
    assert normalize_sku("btg–00001") == "BTG-00001"
    assert normalize_sku("  a   b  ") == "A B"


def test_parse_qty_and_price():
    assert parse_tally_qty("-140 Pcs") == 0
    assert parse_tally_qty("12.7 Pcs") == 12
    assert parse_tally_price("450.00/pcs") == 450.0
    assert parse_tally_price(None) is None
