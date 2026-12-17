from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

import httpx

from app.core.settings import get_settings


@dataclass
class WooConnectionStatus:
    reachable: bool
    message: str
    target: str
    code: Optional[str] = None


class WooCommerceClient:
    """Per-instance WooCommerce REST API client. Credentials never shared."""

    def __init__(
        self,
        base_url: str,
        consumer_key: str,
        consumer_secret: str,
        *,
        timeout: float = 60.0,
        transport: Any = None,
    ):
        self.base_url = base_url.rstrip("/")
        self.consumer_key = consumer_key
        self.consumer_secret = consumer_secret
        self.timeout = timeout
        self.transport = transport

    @property
    def api_root(self) -> str:
        return f"{self.base_url}/wp-json/wc/v3"

    def _client(self) -> httpx.Client:
        return httpx.Client(
            base_url=self.api_root,
            auth=(self.consumer_key, self.consumer_secret),
            timeout=self.timeout,
            transport=self.transport,
            headers={"User-Agent": "tally-woocommerce-platform/0.1"},
        )

    def request(self, method: str, path: str, **kwargs) -> httpx.Response:
        with self._client() as client:
            return client.request(method, path, **kwargs)

    def test_connection(self) -> WooConnectionStatus:
        if not self.base_url or not self.consumer_key or not self.consumer_secret:
            return WooConnectionStatus(
                reachable=False,
                message="WooCommerce URL or credentials are not configured.",
                target=self.base_url or "(empty)",
                code="CONFIG",
            )
        try:
            res = self.request("GET", "/system_status")
            if res.status_code == 401:
                # system_status may need higher permissions; try products
                res = self.request("GET", "/products", params={"per_page": 1})
            if res.status_code >= 200 and res.status_code < 300:
                return WooConnectionStatus(
                    reachable=True,
                    message=f"Connected to WooCommerce at {self.base_url}.",
                    target=self.base_url,
                )
            return WooConnectionStatus(
                reachable=True,
                message=f"WooCommerce replied HTTP {res.status_code}: {res.text[:200]}",
                target=self.base_url,
                code=f"HTTP_{res.status_code}",
            )
        except Exception as exc:  # noqa: BLE001
            return WooConnectionStatus(
                reachable=False,
                message=f"Could not reach WooCommerce: {exc}",
                target=self.base_url,
                code=type(exc).__name__,
            )

    def list_products(self, *, page: int = 1, per_page: int = 100, sku: Optional[str] = None) -> list[dict]:
        params: dict[str, Any] = {"page": page, "per_page": per_page}
        if sku:
            params["sku"] = sku
        res = self.request("GET", "/products", params=params)
        res.raise_for_status()
        return res.json()

    def get_product_by_sku(self, sku: str) -> Optional[dict]:
        products = self.list_products(sku=sku, per_page=10)
        for p in products:
            if str(p.get("sku", "")).strip().upper() == sku.strip().upper():
                return p
        # WooCommerce sku filter is exact; also try normalized match
        for p in products:
            return p
        return None

    def create_product(self, data: dict) -> dict:
        res = self.request("POST", "/products", json=data)
        res.raise_for_status()
        return res.json()

    def update_product(self, product_id: int, data: dict) -> dict:
        res = self.request("PUT", f"/products/{product_id}", json=data)
        res.raise_for_status()
        return res.json()

    def update_stock_price(
        self,
        product_id: int,
        *,
        stock_quantity: Optional[float] = None,
        regular_price: Optional[str] = None,
    ) -> dict:
        payload: dict[str, Any] = {}
        if stock_quantity is not None:
            payload["manage_stock"] = True
            payload["stock_quantity"] = int(stock_quantity)
        if regular_price is not None:
            payload["regular_price"] = str(regular_price)
        return self.update_product(product_id, payload)

    def list_categories(self, *, page: int = 1, per_page: int = 100) -> list[dict]:
        res = self.request("GET", "/products/categories", params={"page": page, "per_page": per_page})
        res.raise_for_status()
        return res.json()

    def create_category(self, name: str, parent: int = 0, *, slug: Optional[str] = None) -> dict:
        body: dict[str, Any] = {"name": name, "parent": parent}
        if slug:
            body["slug"] = slug
        res = self.request("POST", "/products/categories", json=body)
        res.raise_for_status()
        return res.json()

    def find_category_by_slug(self, slug: str) -> Optional[dict]:
        res = self.request("GET", "/products/categories", params={"slug": slug, "per_page": 10})
        res.raise_for_status()
        rows = res.json()
        for row in rows:
            if str(row.get("slug", "")).lower() == slug.lower():
                return row
        return rows[0] if rows else None

    def ensure_category(self, name: str, *, slug: str, parent: int = 0) -> dict:
        existing = self.find_category_by_slug(slug)
        if existing:
            return existing
        try:
            return self.create_category(name, parent=parent, slug=slug)
        except Exception:
            # Race / duplicate slug — re-read.
            existing = self.find_category_by_slug(slug)
            if existing:
                return existing
            raise

    def list_tags(self, *, search: Optional[str] = None, page: int = 1, per_page: int = 100) -> list[dict]:
        params: dict[str, Any] = {"page": page, "per_page": per_page}
        if search:
            params["search"] = search
        res = self.request("GET", "/products/tags", params=params)
        res.raise_for_status()
        return res.json()

    def create_tag(self, name: str) -> dict:
        res = self.request("POST", "/products/tags", json={"name": name})
        res.raise_for_status()
        return res.json()

    def ensure_tag(self, name: str) -> dict:
        clean = name.strip()
        for row in self.list_tags(search=clean, per_page=100):
            if str(row.get("name", "")).strip().lower() == clean.lower():
                return row
        try:
            return self.create_tag(clean)
        except Exception:
            for row in self.list_tags(search=clean, per_page=100):
                if str(row.get("name", "")).strip().lower() == clean.lower():
                    return row
            raise

    def upload_product_image_url(self, product_id: int, image_url: str, alt: str = "") -> dict:
        """Attach a remotely reachable image URL to a product."""
        return self.update_product(
            product_id,
            {"images": [{"src": image_url, "alt": alt or None}]},
        )

    def list_orders(self, *, status: Optional[str] = None, page: int = 1, per_page: int = 50) -> list[dict]:
        params: dict[str, Any] = {"page": page, "per_page": per_page}
        if status:
            params["status"] = status
        res = self.request("GET", "/orders", params=params)
        res.raise_for_status()
        return res.json()

    def get_order(self, order_id: int) -> dict:
        res = self.request("GET", f"/orders/{order_id}")
        res.raise_for_status()
        return res.json()

    def update_order(self, order_id: int, data: dict) -> dict:
        res = self.request("PUT", f"/orders/{order_id}", json=data)
        res.raise_for_status()
        return res.json()

    def update_order_status(self, order_id: int, status: str, meta: Optional[list[dict]] = None) -> dict:
        payload: dict[str, Any] = {"status": status}
        if meta:
            payload["meta_data"] = meta
        return self.update_order(order_id, payload)


def create_woocommerce_client() -> WooCommerceClient:
    s = get_settings()
    return WooCommerceClient(
        base_url=s.wc_base_url,
        consumer_key=s.wc_consumer_key,
        consumer_secret=s.wc_consumer_secret,
    )
