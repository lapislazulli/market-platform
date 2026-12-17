"""REST endpoints /v1/orders. No business logic here: it is in services/order_service.py."""
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request

from app.schemas.orders import OrderIn, OrderOut, OrderSummaryOut, ProductOrderedOut, order_out
from app.security.rbac import require_roles
from app.security.tokens import Claims
from app.services.order_service import OrderService

router = APIRouter(prefix="/v1/orders", tags=["orders"])

READERS = ("admin", "analyst", "logistics", "service_account")
STAFF = set(READERS)


def own_orders_only(claims: Claims) -> str | None:
    """A pure `customer` only sees their own orders: returns their e-mail (the JWT subject), else None (staff)."""
    return claims.sub if "customer" in claims.roles and not (set(claims.roles) & STAFF) else None


def get_service(request: Request) -> OrderService:
    return request.app.state.order_service


@router.post("", status_code=201, response_model=OrderOut, response_model_exclude_unset=True)
def create_order(body: OrderIn, idempotency_key: str = Header(min_length=3, max_length=120),
                 claims: Claims = Depends(require_roles("admin", "service_account", "customer")),
                 service: OrderService = Depends(get_service)):
    """Creates an order (saga: catalog -> stock -> payment, with compensation)."""
    owner = own_orders_only(claims)
    if owner is not None and body.customer.email.lower() != owner.lower():
        raise HTTPException(403, "A customer can only place orders for their own account")
    result = service.create(body.customer.email, body.customer.full_name, body.lines, idempotency_key)
    return order_out(result.order, result.payment, result.replay)


@router.get("", response_model=list[OrderSummaryOut])
def list_orders(limit: int = Query(20, ge=1, le=200), claims: Claims = Depends(require_roles(*READERS, "customer")),
                service: OrderService = Depends(get_service)):
    """Staff see every order; a customer sees only their own."""
    return service.list_recent(limit, own_orders_only(claims))


@router.get("/by-product/{product_id}", response_model=ProductOrderedOut, tags=["internal"])
def ordered_by_product(product_id: int, claims: Claims = Depends(require_roles("admin", "service_account")),
                       service: OrderService = Depends(get_service)):
    """Used by the Catalog service: a product that was ordered is archived, never deleted."""
    n = service.count_lines_for_product(product_id)
    return ProductOrderedOut(product_id=product_id, ordered=n > 0, lines=n)


@router.get("/{ref}", response_model=OrderOut, response_model_exclude_unset=True)
def get_order(ref: str, claims: Claims = Depends(require_roles(*READERS, "customer")),
              service: OrderService = Depends(get_service)):
    return order_out(service.get(ref, own_orders_only(claims)))
