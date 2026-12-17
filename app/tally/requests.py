from __future__ import annotations

from datetime import date
from typing import Optional

from app.tally.types import TallyConnectionConfig, TallyVoucherInput
from app.tally.xml_utils import escape_xml


def _company_var(company: Optional[str]) -> str:
    name = (company or "").strip()
    if not name:
        return ""
    return f"\n    <SVCURRENTCOMPANY>{escape_xml(name)}</SVCURRENTCOMPANY>"


def build_company_info_request(config: TallyConnectionConfig) -> str:
    return f"""<ENVELOPE>
 <HEADER>
  <VERSION>1</VERSION>
  <TALLYREQUEST>Export</TALLYREQUEST>
  <TYPE>Collection</TYPE>
  <ID>List of Companies</ID>
 </HEADER>
 <BODY>
  <DESC>
   <STATICVARIABLES>
    <SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>{_company_var(config.company)}
   </STATICVARIABLES>
   <TDL>
    <TDLMESSAGE>
      <COLLECTION NAME="List of Companies">
       <TYPE>Company</TYPE>
       <FETCH>NAME</FETCH>
      </COLLECTION>
    </TDLMESSAGE>
   </TDL>
  </DESC>
 </BODY>
</ENVELOPE>"""


def build_ledgers_request(config: TallyConnectionConfig) -> str:
    return f"""<ENVELOPE>
 <HEADER>
  <VERSION>1</VERSION>
  <TALLYREQUEST>Export</TALLYREQUEST>
  <TYPE>Collection</TYPE>
  <ID>Ledgers</ID>
 </HEADER>
 <BODY>
  <DESC>
   <STATICVARIABLES>
    <SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>{_company_var(config.company)}
   </STATICVARIABLES>
   <TDL>
    <TDLMESSAGE>
      <COLLECTION NAME="Ledgers">
       <TYPE>Ledger</TYPE>
       <FETCH>NAME, PARENT, OPENINGBALANCE, CLOSINGBALANCE, LEDGERPHONE, EMAIL, PARTYGSTIN</FETCH>
      </COLLECTION>
    </TDLMESSAGE>
   </TDL>
  </DESC>
 </BODY>
</ENVELOPE>"""


def build_stock_qty_request(
    *,
    company: Optional[str] = None,
    collection_id: str = "StockItems",
    include_prices: bool = False,
) -> str:
    fetch = "Name,ClosingBalance,Parent,BaseUnits"
    if include_prices:
        # Nested FullPriceList carries PRICELEVEL + PRICELEVELLIST.RATE
        fetch = "Name,ClosingBalance,Parent,BaseUnits,FullPriceList"
    return f"""<ENVELOPE>
 <HEADER>
  <VERSION>1</VERSION>
  <TALLYREQUEST>Export</TALLYREQUEST>
  <TYPE>Collection</TYPE>
  <ID>{escape_xml(collection_id)}</ID>
 </HEADER>
 <BODY>
  <DESC>
   <STATICVARIABLES>
    <SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>{_company_var(company)}
   </STATICVARIABLES>
   <TDL>
    <TDLMESSAGE>
      <COLLECTION NAME="{escape_xml(collection_id)}">
       <TYPE>Stock Item</TYPE>
       <FETCH>{fetch}</FETCH>
      </COLLECTION>
    </TDLMESSAGE>
   </TDL>
  </DESC>
 </BODY>
</ENVELOPE>"""


# v2 reports from tally_tdl/integration-hub-v2.tdl
TDL_STOCK_QTY_REPORT = "Integration Hub Stock Qty"
TDL_STOCK_PRICE_REPORT = "Integration Hub Stock Price"
# legacy v1 (toy-shop-hub) names still tried as fallback
TDL_STOCK_REPORT_V1 = "Toy Hub Stock Chart"
TDL_PRICE_REPORT_V1 = "Toy Hub Cash Price List"


def build_tdl_stock_request(
    *,
    company: Optional[str] = None,
    report_name: str = TDL_STOCK_QTY_REPORT,
) -> str:
    return f"""<ENVELOPE>
 <HEADER>
  <VERSION>1</VERSION>
  <TALLYREQUEST>Export</TALLYREQUEST>
  <TYPE>Data</TYPE>
  <ID>{escape_xml(report_name)}</ID>
 </HEADER>
 <BODY>
  <DESC>
   <STATICVARIABLES>
    <SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>{_company_var(company)}
   </STATICVARIABLES>
  </DESC>
 </BODY>
</ENVELOPE>"""


def build_tdl_price_request(
    price_level: str,
    *,
    company: Optional[str] = None,
    report_name: str = TDL_STOCK_PRICE_REPORT,
) -> str:
    level = escape_xml(price_level)
    return f"""<ENVELOPE>
 <HEADER>
  <VERSION>1</VERSION>
  <TALLYREQUEST>Export</TALLYREQUEST>
  <TYPE>Data</TYPE>
  <ID>{escape_xml(report_name)}</ID>
 </HEADER>
 <BODY>
  <DESC>
   <STATICVARIABLES>
    <SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>{_company_var(company)}
    <TSHPRICELEVEL>{level}</TSHPRICELEVEL>
    <SVPRICELEVEL>{level}</SVPRICELEVEL>
   </STATICVARIABLES>
  </DESC>
 </BODY>
</ENVELOPE>"""


def build_price_list_export_request(
    price_level: str,
    *,
    company: Optional[str] = None,
) -> str:
    return f"""<ENVELOPE>
 <HEADER>
  <VERSION>1</VERSION>
  <TALLYREQUEST>Export</TALLYREQUEST>
  <TYPE>Data</TYPE>
  <ID>Price List</ID>
 </HEADER>
 <BODY>
  <DESC>
   <STATICVARIABLES>
    <SVEXPORTFORMAT>$$SysName:XML</SVEXPORTFORMAT>
    <SVPRICELEVEL>{escape_xml(price_level)}</SVPRICELEVEL>
    <EXPLODEFLAG>Yes</EXPLODEFLAG>{_company_var(company)}
   </STATICVARIABLES>
  </DESC>
 </BODY>
</ENVELOPE>"""


def build_sales_voucher_import(
    config: TallyConnectionConfig,
    voucher: TallyVoucherInput,
) -> str:
    inventory = []
    for line in voucher.lines:
        unit = line.unit or "pcs"
        inventory.append(
            f"""   <ALLINVENTORYENTRIES.LIST>
    <STOCKITEMNAME>{escape_xml(line.stock_item_name)}</STOCKITEMNAME>
    <RATE>{line.rate}/{escape_xml(unit)}</RATE>
    <ACTUALQTY>{line.quantity} {escape_xml(unit)}</ACTUALQTY>
    <BILLEDQTY>{line.quantity} {escape_xml(unit)}</BILLEDQTY>
    <AMOUNT>{line.amount:.2f}</AMOUNT>
   </ALLINVENTORYENTRIES.LIST>"""
        )

    ledgers = []
    for entry in voucher.ledger_entries:
        deemed = "Yes" if entry.amount >= 0 else "No"
        ledgers.append(
            f"""   <LEDGERENTRIES.LIST>
    <LEDGERNAME>{escape_xml(entry.ledger_name)}</LEDGERNAME>
    <ISDEEMEDPOSITIVE>{deemed}</ISDEEMEDPOSITIVE>
    <AMOUNT>{entry.amount:.2f}</AMOUNT>
   </LEDGERENTRIES.LIST>"""
        )

    optional = ""
    if voucher.voucher_number:
        optional += f"\n   <VOUCHERNUMBER>{escape_xml(voucher.voucher_number)}</VOUCHERNUMBER>"
    if voucher.reference:
        optional += f"\n   <REFERENCE>{escape_xml(voucher.reference)}</REFERENCE>"
    if voucher.narration:
        optional += f"\n   <NARRATION>{escape_xml(voucher.narration)}</NARRATION>"

    company = escape_xml(config.company or "")
    return f"""<ENVELOPE>
 <HEADER>
  <TALLYREQUEST>Import Data</TALLYREQUEST>
 </HEADER>
 <BODY>
  <IMPORTDATA>
   <REQUESTDESC>
    <REPORTNAME>Vouchers</REPORTNAME>
    <STATICVARIABLES>
     <SVCURRENTCOMPANY>{company}</SVCURRENTCOMPANY>
    </STATICVARIABLES>
   </REQUESTDESC>
   <REQUESTDATA>
    <TALLYMESSAGE xmlns:UDF="TallyUDF">
     <VOUCHER VCHTYPE="{escape_xml(voucher.voucher_type)}" ACTION="Create" OBJVIEW="Invoice Voucher View">
      <DATE>{escape_xml(voucher.date)}</DATE>
      <VOUCHERTYPENAME>{escape_xml(voucher.voucher_type)}</VOUCHERTYPENAME>
      <PARTYLEDGERNAME>{escape_xml(voucher.party_ledger_name)}</PARTYLEDGERNAME>{optional}
{chr(10).join(inventory)}
{chr(10).join(ledgers)}
     </VOUCHER>
    </TALLYMESSAGE>
   </REQUESTDATA>
  </IMPORTDATA>
 </BODY>
</ENVELOPE>"""


def today_yyyymmdd() -> str:
    d = date.today()
    return d.strftime("%Y%m%d")
