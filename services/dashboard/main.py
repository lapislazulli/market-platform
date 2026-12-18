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
        per_hour = conn.execute(
            "SELECT to_char(date_trunc('hour', window_start), 'HH24') AS hour, sum(orders)::int AS orders, "
            "sum(revenue_cents)::bigint AS revenue_cents FROM analytics.kpi_minute WHERE window_start >= date_trunc('day', now()) "
            "GROUP BY 1 ORDER BY 1").fetchall()
        alerts = conn.execute("SELECT kind, severity, message, window_start FROM analytics.alerts "
                              "ORDER BY created_at DESC LIMIT 10").fetchall()
        pipe = conn.execute("SELECT batch_id, at, input_rows, processed_rate, batch_ms, lag_messages "
                            "FROM analytics.pipeline_progress WHERE query_name = 'orders' ORDER BY batch_id DESC LIMIT 1").fetchone()
        clicks = conn.execute(
            "SELECT COALESCE(sum(page_views),0)::int AS page_views, COALESCE(sum(product_views),0)::int AS product_views, "
            "COALESCE(sum(add_to_cart),0)::int AS add_to_cart, COALESCE(sum(checkouts),0)::int AS checkouts "
            "FROM analytics.clicks_minute WHERE window_start >= date_trunc('day', now())").fetchone()
        carts = conn.execute(
            "SELECT count(*) FILTER (WHERE items_added > 0)::int AS with_cart, "
            "count(*) FILTER (WHERE items_added > 0 AND checked_out)::int AS converted, "
            "count(*) FILTER (WHERE items_added > 0 AND NOT checked_out)::int AS abandoned "
            "FROM analytics.cart_sessions WHERE session_end >= date_trunc('day', now())").fetchone()
        fill = conn.execute("SELECT warehouse_id, fill_pct::float AS fill_pct, updated_at FROM analytics.warehouse_fill_live "
                            "ORDER BY fill_pct DESC").fetchall()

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
        "orders_per_hour": per_hour,
        "alerts": alerts,
        "waste": {"lots_at_risk_3_days": len(risk) if risk is not None else None,
                  "last_30_days": waste["by_reason"] if waste else None},
        "traffic": {**clicks,
                    "conversion_pct": round(100 * carts["converted"] / carts["with_cart"], 1) if carts["with_cart"] else None,
                    "abandoned_carts": carts["abandoned"]},
        "warehouses_live": fill,
        "pipeline": pipe,
        "data_freshness": kpi["last_update"],
        "source": "kafka (orders, clicks, stock events) -> spark structured streaming -> analytics schema",
    }
