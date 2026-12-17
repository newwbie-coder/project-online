"""Probe how this Tally company stores FullPriceList / rates."""

from __future__ import annotations

from pathlib import Path

import httpx

from app.core.settings import clear_settings_cache, get_settings
from app.tally.xml_utils import escape_xml


def main() -> None:
    clear_settings_cache()
    s = get_settings()
    company = escape_xml(s.tally_company)
    xml = f"""<ENVELOPE>
 <HEADER>
  <VERSION>1</VERSION>
  <TALLYREQUEST>Export</TALLYREQUEST>
  <TYPE>Collection</TYPE>
  <ID>ProbePrices</ID>
 </HEADER>
 <BODY>
  <DESC>
   <STATICVARIABLES>
    <SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>
    <SVCURRENTCOMPANY>{company}</SVCURRENTCOMPANY>
   </STATICVARIABLES>
   <TDL>
    <TDLMESSAGE>
      <COLLECTION NAME="ProbePrices">
       <TYPE>Stock Item</TYPE>
       <FETCH>Name, Parent, ClosingBalance, FullPriceList</FETCH>
      </COLLECTION>
    </TDLMESSAGE>
   </TDL>
  </DESC>
 </BODY>
</ENVELOPE>"""
    with httpx.Client(timeout=180.0) as client:
        r = client.post(
            f"http://{s.tally_host}:{s.tally_port}",
            content=xml.encode("utf-8"),
            headers={"Content-Type": "text/xml;charset=utf-8"},
        )
    out = Path("data/probe_prices.xml")
    out.write_text(r.text, encoding="utf-8", errors="replace")
    print("status", r.status_code, "len", len(r.text), "wrote", out)
    print(r.text[:3000])


if __name__ == "__main__":
    main()
