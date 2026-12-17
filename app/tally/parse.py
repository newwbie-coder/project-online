from __future__ import annotations

import re
from typing import Optional

from app.identity.sku import normalize_sku, parse_tally_price, parse_tally_qty
from app.tally.types import TallyImportResult, TallyLedger, TallyStockEntry
from app.tally.xml_utils import child_text, find_all, local_tag, parse_xml, text_of


def parse_company_name(raw: str) -> Optional[str]:
    root = parse_xml(raw)
    for el in find_all(root, "NAME"):
        name = text_of(el)
        if name:
            return name
    for el in find_all(root, "COMPANY"):
        name = el.attrib.get("NAME") or child_text(el, "NAME")
        if name:
            return name
    return None


def _price_from_full_price_list(item, wanted_level: str) -> tuple[Optional[float], set[str]]:
    """Read FULLPRICELIST.LIST rows; prefer wanted_level (case-insensitive)."""
    wanted = normalize_sku(wanted_level)
    levels_seen: set[str] = set()
    best: dict[str, tuple[str, float]] = {}  # level_norm -> (date, rate)

    for block in list(item.iter()):
        if local_tag(block.tag).upper() != "FULLPRICELIST.LIST":
            continue
        level = child_text(block, "PRICELEVEL")
        if not level:
            continue
        levels_seen.add(level)
        rate = None
        for slab in list(block):
            if local_tag(slab.tag).upper() != "PRICELEVELLIST.LIST":
                continue
            rate = parse_tally_price(child_text(slab, "RATE"))
            if rate is not None:
                break
        if rate is None:
            continue
        date = child_text(block, "DATE")
        key = normalize_sku(level)
        prev = best.get(key)
        if prev is None or date >= prev[0]:
            best[key] = (date, rate)

    if wanted and wanted in best:
        return best[wanted][1], levels_seen
    return None, levels_seen


def parse_qty_collection(
    raw: str,
    *,
    price_level: Optional[str] = None,
) -> list[TallyStockEntry]:
    root = parse_xml(raw)
    rows: list[TallyStockEntry] = []
    seen: set[str] = set()
    for item in find_all(root, "STOCKITEM"):
        name = item.attrib.get("NAME") or child_text(item, "NAME")
        if not name:
            continue
        key = normalize_sku(name)
        if not key or key in seen:
            continue
        seen.add(key)
        qty = parse_tally_qty(child_text(item, "CLOSINGBALANCE"))
        parent = child_text(item, "PARENT") or None
        if parent:
            parent = re.sub(r"^\s+", "", parent)
        unit = child_text(item, "BASEUNITS") or None
        price = None
        if price_level:
            price, _ = _price_from_full_price_list(item, price_level)
        rows.append(
            TallyStockEntry(name=name, qty=float(qty), price=price, parent=parent, unit=unit)
        )
    return rows


def discover_price_levels(raw: str) -> list[str]:
    root = parse_xml(raw)
    found: set[str] = set()
    for el in find_all(root, "PRICELEVEL"):
        text = text_of(el)
        if text:
            found.add(text)
    return sorted(found)


def parse_tdl_stock_report(raw: str) -> list[TallyStockEntry]:
    """Parse v1 TSHITEM or v2 IHITEM stock-qty rows."""
    root = parse_xml(raw)
    rows: list[TallyStockEntry] = []
    seen: set[str] = set()
    for tag in ("IHITEM", "TSHITEM"):
        for item in find_all(root, tag):
            name = child_text(item, "NAME")
            if not name:
                continue
            key = normalize_sku(name)
            if not key or key in seen:
                continue
            seen.add(key)
            qty = parse_tally_qty(child_text(item, "QTY"))
            rate = parse_tally_price(child_text(item, "RATE"))
            rows.append(TallyStockEntry(name=name, qty=float(qty), price=rate))
    return rows


def parse_tdl_price_report(raw: str) -> dict[str, float]:
    """Parse v1 TSHPRICE or v2 IHITEM price rows (latest date wins)."""
    root = parse_xml(raw)
    prices: dict[str, float] = {}
    dates: dict[str, str] = {}
    for tag in ("IHITEM", "TSHPRICE"):
        for item in find_all(root, tag):
            name = child_text(item, "NAME")
            rate = parse_tally_price(child_text(item, "RATE"))
            if not name or rate is None:
                continue
            key = normalize_sku(name)
            dt = child_text(item, "DATE")
            prev = dates.get(key)
            if prev is None or dt >= prev:
                prices[key] = rate
                dates[key] = dt
    return prices


def parse_price_list_report(raw: str) -> dict[str, float]:
    """Best-effort parse of built-in Price List export."""
    root = parse_xml(raw)
    prices: dict[str, float] = {}
    for item in find_all(root, "STOCKITEM"):
        name = item.attrib.get("NAME") or child_text(item, "NAME")
        if not name:
            continue
        rate_text = child_text(item, "RATE") or child_text(item, "STANDARDPRICE")
        if not rate_text:
            # search nested
            for el in item.iter():
                if local_tag(el.tag).upper() in {"RATE", "STANDARDPRICE"} and el.text:
                    rate_text = el.text.strip()
                    break
        rate = parse_tally_price(rate_text)
        if rate is None:
            continue
        prices[normalize_sku(name)] = rate
    return prices


def merge_prices(
    stock: list[TallyStockEntry],
    prices: dict[str, float],
) -> list[TallyStockEntry]:
    out: list[TallyStockEntry] = []
    for row in stock:
        key = normalize_sku(row.name)
        price = prices.get(key)
        out.append(
            TallyStockEntry(
                name=row.name,
                qty=row.qty,
                price=price if price is not None else row.price,
                parent=row.parent,
                unit=row.unit,
            )
        )
    return out


def parse_ledgers(raw: str) -> list[TallyLedger]:
    root = parse_xml(raw)
    rows: list[TallyLedger] = []
    for item in find_all(root, "LEDGER"):
        name = item.attrib.get("NAME") or child_text(item, "NAME")
        if not name:
            continue
        rows.append(
            TallyLedger(
                name=name,
                parent=child_text(item, "PARENT") or None,
                phone=child_text(item, "LEDGERPHONE") or None,
                email=child_text(item, "EMAIL") or None,
                gstin=child_text(item, "PARTYGSTIN") or None,
            )
        )
    return rows


def parse_import_response(raw: str) -> TallyImportResult:
    def grab(tag: str) -> int:
        m = re.search(rf"<{tag}>(\d+)</{tag}>", raw, re.I)
        return int(m.group(1)) if m else 0

    messages = re.findall(r"<LINEERROR>([\s\S]*?)</LINEERROR>", raw, re.I)
    last_id = None
    m = re.search(r"<LASTVCHID>([\s\S]*?)</LASTVCHID>", raw, re.I)
    if m:
        last_id = m.group(1).strip()
    return TallyImportResult(
        created=grab("CREATED"),
        altered=grab("ALTERED"),
        deleted=grab("DELETED"),
        ignored=grab("IGNORED"),
        combined=grab("COMBINED"),
        errors=grab("ERRORS"),
        exceptions=grab("EXCEPTIONS"),
        last_voucher_id=last_id,
        messages=[m.strip() for m in messages],
    )
