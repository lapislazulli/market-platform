"""Catalog service — MongoDB collection `catalog` (user catalog_svc). GraphQL CRUD at /v1/graphql."""
import os
from datetime import date, datetime, timedelta, timezone

import strawberry
from fastapi import HTTPException, Request
from graphql import GraphQLError
from pymongo import MongoClient, ReturnDocument
from starlette.concurrency import run_in_threadpool
from strawberry.fastapi import GraphQLRouter
from strawberry.scalars import JSON
from strawberry.types import Info

from common.app import create_app
from common.resilience import ResilientClient, Unavailable
from common.security import Claims, check_roles, claims_from_header, service_token
from catalog.pricing import (active_discount, effective_price_cents, price_after, valid_percent)

CATEGORIES = ["Audio", "Chaussures", "Accessoires", "Bagagerie", "Wearable",
              "Produits laitiers", "Boulangerie", "Charcuterie", "Plats préparés", "Surgelés", "Boissons", "Fruits et légumes"]
READ_ROLES = ("admin", "catalog_manager", "analyst", "logistics", "service_account", "customer")
WRITE_ROLES = ("admin", "catalog_manager")

DB_NAME = os.environ.get("MONGO_DB", "market_catalog")
mongo = MongoClient(host=os.environ.get("MONGO_HOST", "mongodb"), port=int(os.environ.get("MONGO_PORT", "27017")),
                    username=os.environ["CATALOG_DB_USER"], password=os.environ["CATALOG_DB_PASSWORD"],
                    authSource=DB_NAME, serverSelectionTimeoutMS=2000)
products_col = mongo[DB_NAME]["catalog"]
counters_col = mongo[DB_NAME]["counters"]

stock = ResilientClient("stock", os.environ.get("STOCK_URL", "http://stock:8000"))
orders = ResilientClient("orders", os.environ.get("ORDERS_URL", "http://orders:8000"))


def init_counter() -> None:
    """product_id is assigned by the application and must stay unique."""
    last = products_col.find_one(sort=[("product_id", -1)], projection={"product_id": 1})
    counters_col.update_one({"_id": "product_id"}, {"$max": {"seq": last["product_id"] if last else 0}}, upsert=True)


def next_product_id() -> int:
    doc = counters_col.find_one_and_update({"_id": "product_id"}, {"$inc": {"seq": 1}}, upsert=True,
                                           return_document=ReturnDocument.AFTER)
    return int(doc["seq"])


def authorize_read(info: Info, action: str) -> Claims | None:
    """Reading the catalog needs no login (visitors browse the shop). A token, if sent, must carry a read role."""
    claims: Claims | None = info.context["claims"]
    if claims is not None:
        authorize(info, READ_ROLES, action)
    return claims


def can_see_archived(claims: Claims | None) -> bool:
    return claims is not None and bool(set(claims.roles) & set(WRITE_ROLES))


def authorize(info: Info, roles: tuple[str, ...], action: str) -> Claims:
    claims: Claims | None = info.context["claims"]
    if claims is None:
        raise GraphQLError("Authentication required", extensions={"code": "UNAUTHENTICATED", "status": 401})
    try:
        check_roles(claims, roles, f"GraphQL {action}")
    except HTTPException as exc:
        raise GraphQLError(exc.detail, extensions={"code": "FORBIDDEN", "status": 403})
    return claims


@strawberry.type
class Product:
    product_id: int
    name: str
    description: str | None
    category: str
    price_cents: int
    status: str
    attributes: JSON
    discount_percent: int | None = None
    discount_until: str | None = None
    effective_price_cents: int = 0

    @strawberry.field
    async def available(self) -> int | None:
        """Stock available — resolved by calling the Stock API ONLY if the query asks for it."""
        def call():
            try:
                r = stock.request("GET", f"/v1/inventory/{self.product_id}", token=service_token("catalog"))
                return r.json().get("available") if r.status_code == 200 else None
            except Unavailable:
                return None  # degrade gracefully: the catalog stays readable without stock
        return await run_in_threadpool(call)


def to_product(doc: dict) -> Product:
    return Product(product_id=doc["product_id"], name=doc["name"], description=doc.get("description"),
                   category=doc["category"], price_cents=doc["price_cents"], status=doc["status"],
                   attributes=doc.get("attributes", {}),
                   discount_percent=active_discount(doc) or None,
                   discount_until=doc.get("discount_until") if active_discount(doc) else None,
                   effective_price_cents=effective_price_cents(doc))


@strawberry.input
class ProductInput:
    name: str
    category: str
    price_cents: int
    description: str | None = None
    attributes: JSON | None = None
    initial_stock: int = 0


@strawberry.input
class ProductPatch:
    name: str | None = None
    category: str | None = None
    price_cents: int | None = None
    description: str | None = None
    attributes: JSON | None = None


def validate(name: str | None, category: str | None, price: int | None) -> None:
    if name is not None and len(name.strip()) < 3:
        raise GraphQLError("name: 3 characters minimum", extensions={"code": "BAD_INPUT"})
    if category is not None and category not in CATEGORIES:
        raise GraphQLError(f"category must be one of {CATEGORIES}", extensions={"code": "BAD_INPUT"})
    if price is not None and price <= 0:
        raise GraphQLError("price_cents must be > 0", extensions={"code": "BAD_INPUT"})


async def set_status(info: Info, product_id: int, status: str, action: str) -> Product:
    authorize(info, WRITE_ROLES, action)
    doc = await run_in_threadpool(lambda: products_col.find_one_and_update(
        {"product_id": product_id},
        {"$set": {"status": status, "updated_at": datetime.now(timezone.utc)}},
        return_document=ReturnDocument.AFTER))
    if not doc:
        raise GraphQLError("Product not found", extensions={"code": "NOT_FOUND"})
    return to_product(doc)


@strawberry.type
class Location:
    """A site that currently holds the product (from the Stock service)."""
    warehouse_id: int
    name: str
    city: str | None
    kind: str
    lat: float | None
    lon: float | None
    available: int
    next_expiry: str | None
    distance_km: float | None


@strawberry.type
class Offer:
    """An anti-waste offer: stock close to its best-before date, sold cheaper nearby."""
    product_id: int
    name: str
    category: str
    store: str
    city: str | None
    distance_km: float | None
    available: int
    expires_on: str
    days_left: int
    price_cents: int
    offer_price_cents: int
    discount_percent: int
    image_url: str | None


@strawberry.type
class AppliedMarkdown:
    product_id: int
    name: str
    percent: int
    until: str


def stock_get(path: str):
    """GET on the Stock API with a service token. Returns parsed JSON or None when Stock is unavailable."""
    try:
        r = stock.request("GET", path, token=service_token("catalog"))
        return r.json() if r.status_code == 200 else None
    except Unavailable:
        return None


def at_risk_lots(days: int, lat: float | None = None, lon: float | None = None, radius_km: float | None = None) -> list:
    qs = f"days={days}&limit=500" + (f"&lat={lat}&lon={lon}" if lat is not None and lon is not None else "") \
        + (f"&radius_km={radius_km}" if radius_km else "")
    return stock_get(f"/v1/inventory/at-risk?{qs}") or []



@strawberry.type
class Query:
    @strawberry.field
    async def products(self, info: Info, search: str | None = None, category: str | None = None,
                       include_archived: bool = False, limit: int = 100) -> list[Product]:
        claims = authorize_read(info, "products")
        flt: dict = {}
        if not (include_archived and can_see_archived(claims)):   # archived products stay hidden from the public
            flt["status"] = "active"
        if category:
            flt["category"] = category
        if search:
            flt["$text"] = {"$search": search}  # uses the French text index
        docs = await run_in_threadpool(lambda: list(products_col.find(flt).sort("product_id", 1).limit(min(limit, 500))))
        return [to_product(d) for d in docs]

    @strawberry.field
    async def product(self, info: Info, product_id: int) -> Product | None:
        claims = authorize_read(info, "product")
        doc = await run_in_threadpool(lambda: products_col.find_one({"product_id": product_id}))
        if not doc or (doc["status"] != "active" and not can_see_archived(claims)):
            return None
        return to_product(doc)

    @strawberry.field
    async def availability(self, info: Info, product_id: int, lat: float | None = None,
                           lon: float | None = None) -> list[Location]:
        """Where can I find this product? Nearest sites first when lat/lon are given. Public."""
        authorize_read(info, "availability")
        qs = f"?lat={lat}&lon={lon}" if lat is not None and lon is not None else ""
        rows = await run_in_threadpool(lambda: stock_get(f"/v1/inventory/{product_id}/locations{qs}")) or []
        return [Location(warehouse_id=r["warehouse_id"], name=r["name"], city=r["city"], kind=r["kind"], lat=r["lat"],
                         lon=r["lon"], available=r["available"], next_expiry=r["next_expiry"],
                         distance_km=r["distance_km"]) for r in rows]

    @strawberry.field
    async def anti_waste_offers(self, info: Info, lat: float | None = None, lon: float | None = None,
                                radius_km: float | None = None, days_ahead: int = 5, limit: int = 30) -> list[Offer]:
        """Stock close to its date at a reduced price, nearest first ("too good to go" style). Public."""
        authorize_read(info, "antiWasteOffers")

        def work() -> list[Offer]:
            lots = [l for l in at_risk_lots(min(max(days_ahead, 0), 30), lat, lon, radius_km)
                    if l["suggestion"]["action"] in ("markdown", "transfer", "donate")]
            docs = {d["product_id"]: d for d in products_col.find({"product_id": {"$in": [l["product_id"] for l in lots]},
                                                                  "status": "active"})}
            offers = []
            for l in lots:
                doc = docs.get(l["product_id"])
                if not doc:
                    continue
                sug = l["suggestion"]
                percent = max(active_discount(doc), sug.get("percent", 0) or (30 if l["days_left"] <= 1 else 20))
                offers.append(Offer(
                    product_id=doc["product_id"], name=doc["name"], category=doc["category"], store=l["store"],
                    city=l["city"], distance_km=l["distance_km"], available=l["available"], expires_on=str(l["expires_on"]),
                    days_left=l["days_left"], price_cents=doc["price_cents"],
                    offer_price_cents=price_after(doc["price_cents"], percent), discount_percent=percent,
                    image_url=(doc.get("attributes") or {}).get("image_url")))
            return offers[:max(1, min(limit, 100))]

        return await run_in_threadpool(work)


@strawberry.type
class Mutation:
    @strawberry.mutation
    async def create_product(self, info: Info, input: ProductInput) -> Product:
        authorize(info, WRITE_ROLES, "createProduct")
        validate(input.name, input.category, input.price_cents)
        if input.initial_stock < 0:
            raise GraphQLError("initial_stock must be >= 0", extensions={"code": "BAD_INPUT"})

        def work() -> dict:
            now = datetime.now(timezone.utc)
            doc = {"product_id": next_product_id(), "name": input.name.strip(), "category": input.category,
                   "price_cents": input.price_cents, "status": "active", "attributes": input.attributes or {},
                   "created_at": now, "updated_at": now}
            if input.description:
                doc["description"] = input.description
            products_col.insert_one(doc)
            try:  # saga step: the stock line must exist too
                r = stock.request("POST", "/v1/inventory", token=service_token("catalog"),
                                  json={"product_id": doc["product_id"], "on_hand": input.initial_stock})
                ok = r.status_code == 201
                reason = None if ok else r.text[:100]
            except Unavailable as exc:
                ok, reason = False, str(exc)
            if not ok:  # compensation
                products_col.delete_one({"product_id": doc["product_id"]})
                raise GraphQLError(f"Product cancelled, stock creation failed: {reason}",
                                   extensions={"code": "SAGA_ABORTED"})
            return doc

        return to_product(await run_in_threadpool(work))

    @strawberry.mutation
    async def update_product(self, info: Info, product_id: int, patch: ProductPatch) -> Product:
        authorize(info, WRITE_ROLES, "updateProduct")
        validate(patch.name, patch.category, patch.price_cents)
        changes = {k: v for k, v in {"name": patch.name and patch.name.strip(), "category": patch.category,
                                     "price_cents": patch.price_cents, "description": patch.description,
                                     "attributes": patch.attributes}.items() if v is not None}
        changes["updated_at"] = datetime.now(timezone.utc)
        doc = await run_in_threadpool(lambda: products_col.find_one_and_update(
            {"product_id": product_id}, {"$set": changes}, return_document=ReturnDocument.AFTER))
        if not doc:
            raise GraphQLError("Product not found", extensions={"code": "NOT_FOUND"})
        return to_product(doc)

    @strawberry.mutation
    async def archive_product(self, info: Info, product_id: int) -> Product:
        return await set_status(info, product_id, "inactive", "archiveProduct")

    @strawberry.mutation
    async def restore_product(self, info: Info, product_id: int) -> Product:
        return await set_status(info, product_id, "active", "restoreProduct")

    @strawberry.mutation
    async def apply_markdown(self, info: Info, product_id: int, percent: int, days: int = 3) -> Product:
        """Puts a product on sale for `days` days (5-70 %). Applies to the whole product (all sites)."""
        authorize(info, WRITE_ROLES, "applyMarkdown")
        if not valid_percent(percent) or not 1 <= days <= 30:
            raise GraphQLError("percent must be 5-70 and days 1-30", extensions={"code": "BAD_INPUT"})
        until_iso = (date.today() + timedelta(days=days)).isoformat()
        doc = await run_in_threadpool(lambda: products_col.find_one_and_update(
            {"product_id": product_id}, {"$set": {"discount_percent": percent, "discount_until": until_iso,
                                                  "updated_at": datetime.now(timezone.utc)}},
            return_document=ReturnDocument.AFTER))
        if not doc:
            raise GraphQLError("Product not found", extensions={"code": "NOT_FOUND"})
        return to_product(doc)

    @strawberry.mutation
    async def clear_markdown(self, info: Info, product_id: int) -> Product:
        authorize(info, WRITE_ROLES, "clearMarkdown")
        doc = await run_in_threadpool(lambda: products_col.find_one_and_update(
            {"product_id": product_id}, {"$unset": {"discount_percent": "", "discount_until": ""},
                                         "$set": {"updated_at": datetime.now(timezone.utc)}},
            return_document=ReturnDocument.AFTER))
        if not doc:
            raise GraphQLError("Product not found", extensions={"code": "NOT_FOUND"})
        return to_product(doc)

    @strawberry.mutation
    async def apply_suggested_markdowns(self, info: Info, days_ahead: int = 5,
                                        product_ids: list[int] | None = None) -> list[AppliedMarkdown]:
        """Triggers the markdown action: every at-risk lot whose suggestion is a markdown puts its product on sale"""
        authorize(info, WRITE_ROLES, "applySuggestedMarkdowns")

        def work() -> list[AppliedMarkdown]:
            best: dict[int, tuple[int, str]] = {}
            for l in at_risk_lots(min(max(days_ahead, 0), 30)):
                sug = l["suggestion"]
                if sug["action"] != "markdown" or (product_ids is not None and l["product_id"] not in product_ids):
                    continue
                pct, until = best.get(l["product_id"], (0, "9999-12-31"))
                best[l["product_id"]] = (max(pct, sug["percent"]), min(until, str(l["expires_on"])))
            applied = []
            for pid, (pct, until) in best.items():
                doc = products_col.find_one_and_update(
                    {"product_id": pid, "status": "active"},
                    {"$set": {"discount_percent": pct, "discount_until": until, "updated_at": datetime.now(timezone.utc)}},
                    return_document=ReturnDocument.AFTER)
                if doc:
                    applied.append(AppliedMarkdown(product_id=pid, name=doc["name"], percent=pct, until=until))
            return applied

        return await run_in_threadpool(work)

    @strawberry.mutation
    async def delete_product(self, info: Info, product_id: int) -> bool:
        authorize(info, WRITE_ROLES, "deleteProduct")

        def work() -> bool:
            if not products_col.find_one({"product_id": product_id}):
                raise GraphQLError("Product not found", extensions={"code": "NOT_FOUND"})
            try:  # fail closed: if we cannot check, we do not delete
                r = orders.request("GET", f"/v1/orders/by-product/{product_id}", token=service_token("catalog"))
            except Unavailable as exc:
                raise GraphQLError(f"Cannot verify orders, delete refused: {exc}", extensions={"code": "UNAVAILABLE"})
            if r.status_code != 200:
                raise GraphQLError("Cannot verify orders, delete refused", extensions={"code": "UNAVAILABLE"})
            if r.json()["ordered"]:
                raise GraphQLError("Product already ordered: archive it instead (archiveProduct)",
                                   extensions={"code": "ALREADY_ORDERED"})
            try:
                s = stock.request("DELETE", f"/v1/inventory/{product_id}", token=service_token("catalog"))
            except Unavailable as exc:
                raise GraphQLError(f"Stock service unavailable, delete refused: {exc}",
                                   extensions={"code": "UNAVAILABLE"})
            if s.status_code not in (200, 404):
                raise GraphQLError(f"Stock line not removed: {s.text[:100]}", extensions={"code": "CONFLICT"})
            return products_col.delete_one({"product_id": product_id}).deleted_count == 1

        return await run_in_threadpool(work)


def get_context(request: Request) -> dict:
    header = request.headers.get("authorization")
    if not header:   # anonymous visitor: may read the catalog, every mutation answers UNAUTHENTICATED
        return {"claims": None}
    # A token that IS sent must be valid: 401 (HTTP level) when invalid or expired
    return {"claims": claims_from_header(header, "GraphQL /v1/graphql")}


schema = strawberry.Schema(query=Query, mutation=Mutation)
app = create_app("catalog", "Market — Catalog API", "GraphQL CRUD over MongoDB at /v1/graphql.")
app.state.checks["mongodb"] = lambda: mongo.admin.command("ping")
app.include_router(GraphQLRouter(schema, context_getter=get_context), prefix="/v1/graphql")


@app.on_event("startup")
def startup() -> None:
    try:
        init_counter()
    except Exception:  # noqa: BLE001 - /health reports the dependency problem
        pass
