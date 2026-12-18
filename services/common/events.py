"""Kafka publisher shared by the services. Best effort: a Kafka outage never breaks the request that produced the event
(no outbox table, see ADR-004). Disabled when KAFKA_BOOTSTRAP is not set (unit tests)."""
import json
import logging
import os
import uuid
from datetime import datetime, timezone

from prometheus_client import Counter

log = logging.getLogger("events")
PUBLISHED = Counter("kafka_events_published_total", "Events sent to Kafka", ["topic", "outcome"])
_producer = None


def _get_producer():
    global _producer
    if _producer is None:
        from confluent_kafka import Producer
        _producer = Producer({"bootstrap.servers": os.environ["KAFKA_BOOTSTRAP"], "enable.idempotence": True, "acks": "all",
                              "linger.ms": 20, "socket.timeout.ms": 3000, "message.timeout.ms": 8000})
    return _producer


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def publish(topic: str, key: str, event: dict) -> bool:
    if not os.environ.get("KAFKA_BOOTSTRAP"):
        return False
    event = {"event_id": event.get("event_id") or uuid.uuid4().hex, "ts": event.get("ts") or now_iso(), **event}
    try:
        p = _get_producer()
        p.produce(topic, key=str(key), value=json.dumps(event, default=str),
                  callback=lambda err, _m: PUBLISHED.labels(topic, "error" if err else "delivered").inc())
        p.poll(0)
        return True
    except Exception as exc:  # noqa: BLE001 - never break the caller because of Kafka
        PUBLISHED.labels(topic, "error").inc()
        log.warning("could not publish to %s: %s", topic, exc)
        return False


def flush(timeout: float = 2.0) -> int:
    return _get_producer().flush(timeout) if _producer is not None else 0
