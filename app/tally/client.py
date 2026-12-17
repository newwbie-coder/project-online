from __future__ import annotations

import time
from typing import Optional

import httpx

from app.core.settings import get_settings
from app.tally import parse as tally_parse
from app.tally import requests as tally_requests
from app.tally.types import (
    TallyConnectionConfig,
    TallyConnectionStatus,
    TallyErr,
    TallyImportResult,
    TallyLedger,
    TallyOk,
    TallyResult,
    TallyStockEntry,
    TallyVoucherInput,
)
from app.tally.xml_utils import is_missing_report_fault, tally_response_fault


class TallyConnector:
    """Shared Tally Prime XML/HTTP connector for one company/gateway."""

    def __init__(self, config: TallyConnectionConfig):
        self.config = config

    @property
    def target(self) -> str:
        scheme = "https" if self.config.use_https else "http"
        return f"{scheme}://{self.config.host}:{self.config.port}"

    def _classify_error(self, err: Exception, timeout_ms: int) -> TallyErr:
        msg = str(err)
        code = getattr(err, "code", None) or type(err).__name__
        if isinstance(err, httpx.TimeoutException):
            return TallyErr(
                reachable=False,
                error=f"Tally did not respond within {timeout_ms}ms at {self.target}.",
                code="ETIMEDOUT",
            )
        if isinstance(err, httpx.ConnectError):
            return TallyErr(
                reachable=False,
                error=(
                    f"Nothing is listening at {self.target}. "
                    "Is TallyPrime running with the gateway enabled on this port?"
                ),
                code="ECONNREFUSED",
            )
        return TallyErr(reachable=False, error=f"Could not reach Tally at {self.target}: {msg}", code=str(code))

    def post(self, xml: str) -> TallyResult[str]:
        timeout_s = (self.config.timeout_ms or 60_000) / 1000.0
        try:
            with httpx.Client(timeout=timeout_s, transport=self.config.transport) as client:
                response = client.post(
                    self.target,
                    content=xml.encode("utf-8"),
                    headers={"Content-Type": "text/xml;charset=utf-8"},
                )
        except Exception as err:  # noqa: BLE001 — classified for callers
            return self._classify_error(err, self.config.timeout_ms)

        if response.status_code < 200 or response.status_code >= 300:
            return TallyErr(
                reachable=True,
                error=f"Tally replied with HTTP {response.status_code}.",
                code=f"HTTP_{response.status_code}",
            )
        return TallyOk(data=response.text)

    def test_connection(self) -> TallyConnectionStatus:
        started = time.time()
        res = self.post(tally_requests.build_company_info_request(self.config))
        latency = int((time.time() - started) * 1000)
        if not res.ok:
            assert isinstance(res, TallyErr)
            return TallyConnectionStatus(
                reachable=res.reachable,
                message=res.error,
                code=res.code,
                target=self.target,
            )
        assert isinstance(res, TallyOk)
        company = tally_parse.parse_company_name(res.data) or self.config.company
        return TallyConnectionStatus(
            reachable=True,
            latency_ms=latency,
            company=company,
            target=self.target,
            message=(
                f"Connected to Tally at {self.target} (company: {company})."
                if company
                else f"Connected to Tally at {self.target}."
            ),
        )

    def fetch_stock_chart(
        self,
        *,
        price_level: Optional[str] = None,
        tdl_stock_report: str = tally_requests.TDL_STOCK_QTY_REPORT,
        tdl_price_report: str = tally_requests.TDL_STOCK_PRICE_REPORT,
    ) -> TallyResult[list[TallyStockEntry]]:
        level = (price_level or "").strip()

        # 1) Prefer one collection export with nested FullPriceList (proven on POPTA).
        if level:
            priced = self._load_stock_with_embedded_prices(level)
            if priced.ok:
                assert isinstance(priced, TallyOk)
                with_price = sum(1 for row in priced.data if row.price is not None)
                if with_price:
                    return priced

        # 2) TDL v2 (or legacy) stock qty + price reports.
        stock_res = self._load_stock(tdl_stock_report=tdl_stock_report)
        if not stock_res.ok:
            return stock_res
        assert isinstance(stock_res, TallyOk)
        stock = stock_res.data
        if not level:
            return TallyOk(data=stock)

        # If TDL stock rows already carried rates, use them.
        if any(row.price is not None for row in stock):
            return TallyOk(data=stock)

        price_res = self._load_prices(level, tdl_price_report=tdl_price_report)
        if price_res.ok:
            assert isinstance(price_res, TallyOk)
            return TallyOk(data=tally_parse.merge_prices(stock, price_res.data))

        # 3) Collection path may have returned qty-only; surface level hint.
        assert isinstance(price_res, TallyErr)
        levels: list[str] = []
        probe = self.post(
            tally_requests.build_stock_qty_request(
                company=self.config.company, include_prices=True
            )
        )
        if probe.ok:
            assert isinstance(probe, TallyOk)
            levels = tally_parse.discover_price_levels(probe.data)
            # Last chance: parse embedded prices from that probe payload.
            try:
                embedded = tally_parse.parse_qty_collection(probe.data, price_level=level)
                if any(r.price is not None for r in embedded):
                    return TallyOk(data=embedded)
            except Exception:  # noqa: BLE001
                pass
        hint = price_res.error
        if levels:
            hint = f"{hint} Levels found: {', '.join(levels)}."
        return TallyOk(data=stock, price_error=hint)

    def _load_stock_with_embedded_prices(
        self, price_level: str
    ) -> TallyResult[list[TallyStockEntry]]:
        res = self.post(
            tally_requests.build_stock_qty_request(
                company=self.config.company, include_prices=True
            )
        )
        if not res.ok:
            return res
        assert isinstance(res, TallyOk)
        fault = tally_response_fault(res.data)
        if fault:
            return TallyErr(reachable=True, error=fault)
        try:
            rows = tally_parse.parse_qty_collection(res.data, price_level=price_level)
        except Exception as exc:  # noqa: BLE001
            return TallyErr(reachable=True, error=f"Could not parse stock+prices: {exc}")
        return TallyOk(data=rows)

    def _load_stock(self, *, tdl_stock_report: str) -> TallyResult[list[TallyStockEntry]]:
        company = self.config.company
        report_names = [
            tdl_stock_report,
            tally_requests.TDL_STOCK_QTY_REPORT,
            tally_requests.TDL_STOCK_REPORT_V1,
        ]
        seen: set[str] = set()
        for report_name in report_names:
            if report_name in seen:
                continue
            seen.add(report_name)
            tdl_res = self.post(
                tally_requests.build_tdl_stock_request(
                    company=company, report_name=report_name
                )
            )
            if not tdl_res.ok:
                continue
            assert isinstance(tdl_res, TallyOk)
            fault = tally_response_fault(tdl_res.data)
            if fault:
                continue
            try:
                rows = tally_parse.parse_tdl_stock_report(tdl_res.data)
            except Exception:  # noqa: BLE001
                continue
            if rows:
                return TallyOk(data=rows)

        slim = self.post(tally_requests.build_stock_qty_request(company=company))
        if not slim.ok:
            return slim
        assert isinstance(slim, TallyOk)
        fault = tally_response_fault(slim.data)
        if fault:
            return TallyErr(reachable=True, error=fault)
        return TallyOk(data=tally_parse.parse_qty_collection(slim.data))

    def _load_prices(
        self, price_level: str, *, tdl_price_report: str
    ) -> TallyResult[dict[str, float]]:
        company = self.config.company
        tdl_problem = "no TDL price report tried"
        report_names = [
            tdl_price_report,
            tally_requests.TDL_STOCK_PRICE_REPORT,
            tally_requests.TDL_PRICE_REPORT_V1,
        ]
        seen: set[str] = set()
        for report_name in report_names:
            if report_name in seen:
                continue
            seen.add(report_name)
            tdl_res = self.post(
                tally_requests.build_tdl_price_request(
                    price_level, company=company, report_name=report_name
                )
            )
            if not tdl_res.ok:
                assert isinstance(tdl_res, TallyErr)
                tdl_problem = tdl_res.error
                continue
            assert isinstance(tdl_res, TallyOk)
            fault = tally_response_fault(tdl_res.data)
            if fault:
                if is_missing_report_fault(fault):
                    tdl_problem = (
                        f'Tally has no report "{report_name}" — '
                        "load C:\\TallyTDL\\integration-hub-v2.tdl"
                    )
                else:
                    tdl_problem = fault
                continue
            try:
                prices = tally_parse.parse_tdl_price_report(tdl_res.data)
            except Exception as exc:  # noqa: BLE001
                tdl_problem = f"TDL price XML parse failed: {exc}"
                continue
            if prices:
                return TallyOk(data=prices)
            tdl_problem = (
                f'"{report_name}" returned no usable name/rate rows for "{price_level}".'
            )

        legacy = self.post(
            tally_requests.build_price_list_export_request(price_level, company=company)
        )
        if legacy.ok:
            assert isinstance(legacy, TallyOk)
            legacy_fault = tally_response_fault(legacy.data)
            if not legacy_fault:
                prices = tally_parse.parse_price_list_report(legacy.data)
                if prices:
                    return TallyOk(data=prices)
            legacy_problem = legacy_fault or "it returned no rates"
        else:
            assert isinstance(legacy, TallyErr)
            legacy_problem = legacy.error

        return TallyErr(
            reachable=True,
            error=(
                f"{price_level} prices did not come back. {tdl_problem} "
                f"The built-in Price List export did not work either: {legacy_problem}. "
                "Stock quantities are still usable."
            ),
        )

    def fetch_ledgers(self) -> TallyResult[list[TallyLedger]]:
        res = self.post(tally_requests.build_ledgers_request(self.config))
        if not res.ok:
            return res
        assert isinstance(res, TallyOk)
        fault = tally_response_fault(res.data)
        if fault:
            return TallyErr(reachable=True, error=fault)
        try:
            return TallyOk(data=tally_parse.parse_ledgers(res.data))
        except Exception as exc:  # noqa: BLE001
            return TallyErr(reachable=True, error=f"Could not parse ledgers: {exc}")

    def import_sales_voucher(self, voucher: TallyVoucherInput) -> TallyResult[TallyImportResult]:
        xml = tally_requests.build_sales_voucher_import(self.config, voucher)
        res = self.post(xml)
        if not res.ok:
            return res
        assert isinstance(res, TallyOk)
        fault = tally_response_fault(res.data)
        try:
            parsed = tally_parse.parse_import_response(res.data)
        except Exception as exc:  # noqa: BLE001
            return TallyErr(reachable=True, error=f"Could not parse import response: {exc}")
        if fault or parsed.errors or parsed.exceptions:
            return TallyErr(
                reachable=True,
                error=fault or "; ".join(parsed.messages) or "Tally voucher import failed",
            )
        return TallyOk(data=parsed)


def create_tally_connector(config: Optional[TallyConnectionConfig] = None) -> TallyConnector:
    if config is None:
        s = get_settings()
        config = TallyConnectionConfig(
            host=s.tally_host,
            port=s.tally_port,
            company=s.tally_company_or_none,
            use_https=s.tally_use_https,
            timeout_ms=s.tally_timeout_ms,
        )
    return TallyConnector(config)
