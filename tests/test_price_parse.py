from app.tally.parse import discover_price_levels, parse_qty_collection

SAMPLE = """
<ENVELOPE><BODY>
 <STOCKITEM NAME="002.WATER GUN">
  <PARENT>Primary</PARENT>
  <CLOSINGBALANCE>5 Pcs</CLOSINGBALANCE>
  <FULLPRICELIST.LIST>
   <DATE>20090704</DATE>
   <PRICELEVEL>WHOLESALE</PRICELEVEL>
   <PRICELEVELLIST.LIST>
    <RATE>72.00/doz</RATE>
   </PRICELEVELLIST.LIST>
  </FULLPRICELIST.LIST>
  <FULLPRICELIST.LIST>
   <DATE>20140828</DATE>
   <PRICELEVEL>BAZAAR</PRICELEVEL>
   <PRICELEVELLIST.LIST>
    <RATE>90.00/pkt</RATE>
   </PRICELEVELLIST.LIST>
  </FULLPRICELIST.LIST>
 </STOCKITEM>
</BODY></ENVELOPE>
"""


def test_parse_embedded_wholesale_price():
    rows = parse_qty_collection(SAMPLE, price_level="WHOLESALE")
    assert len(rows) == 1
    assert rows[0].qty == 5
    assert rows[0].price == 72.0


def test_discover_levels():
    assert discover_price_levels(SAMPLE) == ["BAZAAR", "WHOLESALE"]
