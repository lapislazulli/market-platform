"""Dashboard service: the numbers of the Overview tab. Reads the analytics schema (written by Spark) and the Stock API."""
import os

from fastapi import Depends

from common.app import create_app
from common.db import connect
from common.resilience import ResilientClient, Unavailable
from common.security import Claims, require_roles, service_token

app = create_app("dashboard", "Market — Dashboard API", "Aggregates computed by Spark Structured Streaming.")
app.state.checks["postgres"] = lambda: connect().close()

stock = ResilientClient("stock", os.environ.get("STOCK_URL", "http://stock:8000"))
LOW_STOCK_UNITS = 15


def stock_get(path):
    try:
        r = stock.request("GET", path, token=service_token("dashboard"))
        return r.json() if r.status_code == 200 else None
    except Unavailable:
        return None  # the kpis stay available when stock is down


@app.get("/v1/dashboard/summary", tags=["dashboard"])
def summary(claims: Claims = Depends(require_roles("admin", "catalog_manager", "analyst", "logistics"))):
    with connect() as conn:
        kpi = conn.execute(
            "SELECT COALESCE(sum(orders),0)::int AS orders, COALESCE(sum(paid),0)::int AS paid, "
            "COALESCE(sum(payment_failed),0)::int AS payment_failed, COALESCE(sum(cancelled),0)::int AS cancelled, "
            "COALESCE(sum(revenue_cents),0)::bigint AS revenue_cents, max(updated_at) AS last_update "
            "FROM analytics.kpi_minute WHERE window_start >= date_trunc('day', now())").fetchone()
        per_minute = conn.execute(
            "SELECT to_char(window_start, 'HH24:MI') AS minute, orders, payment_failed, cancelled FROM analytics.kpi_minute "
            "ORDER BY window_start DESC LIMIT 15").fetchall()[::-1]
        alerts = conn.execute("SELECT kind, severity, message, window_start FROM analytics.alerts "
                              "ORDER BY created_at DESC LIMIT 10").fetchall()
        pipe = conn.execute("SELECT batch_id, at, input_rows, processed_rate, batch_ms, lag_messages "
                            "FROM analytics.pipeline_progress ORDER BY batch_id DESC LIMIT 1").fetchone()

    items = stock_get("/v1/inventory")
    risk = stock_get("/v1/inventory/at-risk?days=3&limit=500")
    waste = stock_get("/v1/inventory/waste-summary?days=30")
    paid = kpi["paid"]
    return {
        "orders_today": kpi["orders"],
        "revenue_cents": kpi["revenue_cents"],
        "avg_basket_cents": round(kpi["revenue_cents"] / paid) if paid else 0,
        "payment_failed_today": kpi["payment_failed"],
        "cancelled_today": kpi["cancelled"],
        "stockout_rate_pct": round(100 * sum(1 for i in items if i["available"] <= 0) / len(items), 1) if items else None,
        "low_stock": [i for i in items if i["available"] <= LOW_STOCK_UNITS][:5] if items else None,
        "orders_per_minute": per_minute,
        "alerts": alerts,
        "waste": {"lots_at_risk_3_days": len(risk) if risk is not None else None,
                  "last_30_days": waste["by_reason"] if waste else None},
        "pipeline": pipe,
        "data_freshness": kpi["last_update"],
        "source": "kafka -> spark structured streaming -> analytics.kpi_minute",
    }
