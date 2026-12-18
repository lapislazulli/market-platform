"""Business errors. Each one carries its HTTP status and a stable machine-readable code."""


class DomainError(Exception):
    status_code = 400
    code = "domain_error"

    def __init__(self, detail: str):
        super().__init__(detail)
        self.detail = detail


class ProductNotFound(DomainError):
    status_code, code = 422, "unknown_product"


class ProductArchived(DomainError):
    status_code, code = 422, "product_archived"


class OrderNotFound(DomainError):
    status_code, code = 404, "order_not_found"


class NotYourOrder(DomainError):
    status_code, code = 403, "not_your_order"


class StockRefused(DomainError):
    status_code, code = 409, "stock_refused"


class DeliveryStepRefused(DomainError):
    status_code, code = 409, "delivery_step_refused"


class DependencyUnavailable(DomainError):
    status_code, code = 503, "dependency_unavailable"


class IdempotencyConflict(Exception):
    """Internal: the same Idempotency-Key was inserted concurrently (not an HTTP error)."""
