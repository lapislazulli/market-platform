"""Tracking service: collects what visitors do on the site and sends it to Kafka (topic clicks.events, key = session).
Public, like the shop. No personal data: the session is a random id from the browser; with a valid token only the account id is added."""
import os
from datetime import datetime
from typing import Literal

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from common.app import create_app
from common.events import flush, now_iso, publish
from common.security import claims_from_header

TOPIC = os.environ.get("CLICKS_TOPIC", "clicks.events")

app = create_app("tracking", "Market — Tracking API", "Site events (page views, carts) to Kafka.")


class ClickEvent(BaseModel):
    type: Literal["page_view", "product_view", "search", "add_to_cart", "remove_from_cart", "checkout"]
    session_id: str = Field(min_length=8, max_length=64)
    product_id: int | None = None
    qty: int | None = Field(None, ge=1, le=100)
    page: str | None = Field(None, max_length=40)
    query: str | None = Field(None, max_length=80)
    ts: datetime | None = None


class EventBatch(BaseModel):
    events: list[ClickEvent] = Field(min_length=1, max_length=50)


@app.post("/v1/events", status_code=202, tags=["events"])
def collect(body: EventBatch, request: Request):
    header = request.headers.get("authorization")
    account = claims_from_header(header, "POST /v1/events").sub if header else None   # a token that is sent must be valid (401)
    sent = 0
    received = now_iso()
    for e in body.events:
        data = e.model_dump(exclude_none=True, mode="json")
        # event time = reception time: a wrong (or forged) browser clock cannot push spark's watermark
        if "ts" in data:
            data["client_ts"] = data.pop("ts")
        data["ts"] = received
        if account:
            data["account_id"] = account
        sent += publish(TOPIC, e.session_id, data)
    if sent < len(body.events):
        raise HTTPException(503, "Event bus unavailable")
    flush(2.0)
    return JSONResponse({"accepted": sent}, status_code=202)
