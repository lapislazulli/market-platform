"""Configuration read from environment variables (.env), never hard-coded."""
import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    service_name: str
    catalog_url: str
    stock_url: str
    payment_url: str
    auth_url: str
    kafka_bootstrap: str | None
    events_topic: str

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            service_name="orders",
            catalog_url=os.environ.get("CATALOG_URL", "http://catalog:8000"),
            stock_url=os.environ.get("STOCK_URL", "http://stock:8000"),
            payment_url=os.environ.get("PAYMENT_URL", "http://payment:8000"),
            auth_url=os.environ.get("AUTH_URL", "http://auth:8000"),
            kafka_bootstrap=os.environ.get("KAFKA_BOOTSTRAP") or None,
            events_topic=os.environ.get("EVENTS_TOPIC", "orders.events"),
        )
