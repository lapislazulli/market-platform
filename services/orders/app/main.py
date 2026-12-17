"""Entry point: creates the FastAPI application of the Orders service (schema PostgreSQL `orders`)."""
from fastapi import FastAPI

from app.clients.catalog_client import CatalogClient
from app.clients.events import EventPublisher
from app.clients.payment_client import PaymentClient
from app.clients.resilient import ResilientClient
from app.clients.stock_client import StockClient
from app.core.config import Settings
from app.core.database import connect
from app.core.observability import configure_logging, install
from app.exceptions import handlers
from app.repositories.orders_repository import OrdersRepository
from app.routers import orders
from app.services.order_service import OrderService


def build_order_service(settings: Settings) -> OrderService:
    return OrderService(
        repo=OrdersRepository(),
        catalog=CatalogClient(ResilientClient("catalog", settings.catalog_url)),
        stock=StockClient(ResilientClient("stock", settings.stock_url)),
        payment=PaymentClient(ResilientClient("payment", settings.payment_url)),
        events=EventPublisher(settings.kafka_bootstrap, settings.events_topic))


def create_app(order_service: OrderService | None = None) -> FastAPI:
    settings = Settings.from_env()
    configure_logging(settings.service_name)
    app = FastAPI(title="Market — Orders API", description="Order creation (saga) and read.", version="1.0.0")
    install(app, settings.service_name)                       # /health, /metrics, request metrics
    app.state.checks["postgres"] = lambda: connect().close()
    handlers.register(app)                                    # common error format
    app.state.order_service = order_service or build_order_service(settings)
    app.include_router(orders.router)
    return app


app = create_app()
