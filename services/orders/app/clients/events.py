"""Publishes the FINAL outcome of an order to Kafka (Volet 4). Disabled when KAFKA_BOOTSTRAP is unset."""
import hashlib
import json
import logging
import os
from datetime import datetime, timezone

from prometheus_client import Counter

from app.models.tables import OrderLine

log = logging.getLogger("events")


def pseudonym(email: str) -> str:
    """Keyed hash of the e-mail: the same customer always gets the same code, but the code cannot be reversed without PII_KEY."""
    return hashlib.sha256((os.environ.get("PII_KEY", "") + ":" + email.lower()).encode()).hexdigest()[:12]
EVENTS_PUBLISHED = Counter("order_events_published_total", "Order events sent to Kafka", ["outcome"])


class EventPublisher:
    def __init__(self, bootstrap: str | None, topic: str):
        self._bootstrap, self._topic, self._producer = bootstrap, topic, None

    def _delivery(self, err, _msg) -> None:
        EVENTS_PUBLISHED.labels("error" if err else "delivered").inc()
        if err:
            log.warning("kafka delivery failed: %s", err)

    def publish_delivery(self, ref: str, previous: str, status: str) -> None:
        """Delivery progress goes to its own topic (deliveries.events), read by the data lake."""
        if not self._bootstrap:
            return
        try:
            if self._producer is None:
                from confluent_kafka import Producer
                self._producer = Producer({"bootstrap.servers": self._bootstrap, "enable.idempotence": True,
                                           "acks": "all", "socket.timeout.ms": 3000, "message.timeout.ms": 8000})
            event = {"event_id": f"{ref}:{status}", "type": "delivery_status", "order_ref": ref, "previous_status": previous,
                     "status": status, "ts": datetime.now(timezone.utc).isoformat()}
            self._producer.produce("deliveries.events", key=ref, value=json.dumps(event), callback=self._delivery)
            self._producer.poll(0.02)
        except Exception as exc:  # noqa: BLE001 - never break the request because of Kafka
            EVENTS_PUBLISHED.labels("error").inc()
            log.warning("could not publish delivery event for %s: %s", ref, exc)

    def publish_order_completed(self, ref: str, status: str, total_cents: int,
                                lines: list[OrderLine], email: str) -> None:
        if not self._bootstrap:
            return
        try:
            if self._producer is None:
                from confluent_kafka import Producer
                self._producer = Producer({"bootstrap.servers": self._bootstrap, "enable.idempotence": True,
                                           "acks": "all", "socket.timeout.ms": 3000, "message.timeout.ms": 8000})
            event = {"event_id": f"{ref}:{status}", "type": "order_completed", "order_ref": ref, "status": status,
                     "total_cents": total_cents, "lines": [{"product_id": l.product_id, "qty": l.qty} for l in lines],
                     "customer_hash": pseudonym(email),
                     "ts": datetime.now(timezone.utc).isoformat()}
            self._producer.produce(self._topic, key=ref, value=json.dumps(event), callback=self._delivery)
            self._producer.poll(0.02)
        except Exception as exc:  # noqa: BLE001 - never break the order because of Kafka
            EVENTS_PUBLISHED.labels("error").inc()
            log.warning("could not publish order event for %s: %s", ref, exc)
