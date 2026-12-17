"""Calls the Catalog service (GraphQL). The price is NEVER taken from the client."""
from dataclasses import dataclass

from app.clients.resilient import ResilientClient
from app.security.tokens import service_token

# effectivePriceCents = the price to CHARGE: list price, or the markdown price while a discount is active
PRODUCT_QUERY = "query($id: Int!) { product(productId: $id) { productId name effectivePriceCents status } }"


@dataclass
class CatalogProduct:
    product_id: int
    price_cents: int          # price to charge (markdown included)
    status: str


class CatalogClient:
    def __init__(self, http: ResilientClient):
        self._http = http

    def get_product(self, product_id: int) -> CatalogProduct | None:
        resp = self._http.request("POST", "/v1/graphql", token=service_token("orders"),
                                  json={"query": PRODUCT_QUERY, "variables": {"id": product_id}})
        data = resp.json().get("data") if resp.status_code == 200 else None
        product = (data or {}).get("product")
        if not product:
            return None
        return CatalogProduct(product["productId"], product["effectivePriceCents"], product["status"])
