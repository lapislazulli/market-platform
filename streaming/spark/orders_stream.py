"""Spark Structured Streaming. Four queries, each with its own checkpoint, results in the analytics schema:
  orders   orders.events -> orders and revenue per minute, alerts payment_failures and order_spike
  clicks   clicks.events -> site traffic per minute
  carts    clicks.events -> one row per visit (session window), alert abandoned_carts
  stock    stock.events  -> latest fill rate of each site, alert warehouse_full above 90 %, alert low_stock when a product nears stock-out
"""
import os
import time

import psycopg
from pyspark.sql import SparkSession, functions as F, types as T

KAFKA = os.environ.get("KAFKA_BOOTSTRAP", "kafka:19092")
CHECKPOINTS = os.environ.get("CHECKPOINT_DIR", "/checkpoints")
FAIL_MIN = int(os.environ.get("ALERT_FAILED_MIN", "5"))          # failed payments in one minute...
FAIL_SHARE = float(os.environ.get("ALERT_FAILED_SHARE", "0.1"))  # ...and at least this share of the minute's orders
SPIKE_ORDERS = int(os.environ.get("ALERT_SPIKE_ORDERS", "150"))
ABANDON_MIN = int(os.environ.get("ALERT_ABANDONED_MIN", "5"))    # abandoned carts ending in the same minute
SESSION_GAP = os.environ.get("SESSION_GAP", "2 minutes")         # a visit ends after this much inactivity
FULL_PCT = float(os.environ.get("ALERT_FULL_PCT", "90"))
LOW_UNITS = int(os.environ.get("ALERT_LOW_UNITS", "15"))          # same threshold as the dashboard's low-stock list
TRIGGER = os.environ.get("TRIGGER", "5 seconds")
# logistics needs the fill rate on screen in under 5 s (brief): its query runs every second, the others every 5 s
STOCK_TRIGGER = os.environ.get("STOCK_TRIGGER", "1 second")

# spark hands back naive UTC datetimes: the connection is pinned to UTC so postgres (Europe/Paris by default) reads them right
DSN = "host=%s dbname=%s user=%s password=%s options='-c timezone=UTC'" % (os.environ["DB_HOST"], os.environ["DB_NAME"],
                                                 os.environ["DB_USER"], os.environ["DB_PASSWORD"])

spark = (SparkSession.builder.appName("market-streaming")
         .config("spark.jars.packages", "org.apache.spark:spark-sql-kafka-0-10_2.12:3.5.3")
         .config("spark.jars.ivy", "/ivy")
         .config("spark.sql.shuffle.partitions", "3")
         .config("spark.sql.session.timeZone", "UTC")
         .getOrCreate())
spark.sparkContext.setLogLevel("WARN")


def kafka(topic, schema):
    raw = (spark.readStream.format("kafka").option("kafka.bootstrap.servers", KAFKA).option("subscribe", topic)
           .option("startingOffsets", "earliest").option("failOnDataLoss", "false").load())
    return (raw.select(F.from_json(F.col("value").cast("string"), schema).alias("e")).select("e.*")
            .withColumn("ts", F.to_timestamp("ts")).where(F.col("ts").isNotNull()))


def alert(conn, kind, window_start, severity, message, value):
    conn.execute("INSERT INTO analytics.alerts (kind, window_start, severity, message, value) VALUES (%s, %s, %s, %s, %s) "
                 "ON CONFLICT (kind, window_start) DO UPDATE SET message = EXCLUDED.message, value = EXCLUDED.value",
                 (kind, window_start, severity, message, value))


# orders ----------------------------------------------------------------------------------------------------------------
orders = kafka("orders.events", T.StructType([
    T.StructField("event_id", T.StringType()), T.StructField("order_ref", T.StringType()), T.StructField("status", T.StringType()),
    T.StructField("total_cents", T.LongType()), T.StructField("customer_hash", T.StringType()), T.StructField("ts", T.StringType())]))

# 2 minutes of lateness allowed; an event_id seen twice inside that delay is counted once
orders_per_minute = (orders.withWatermark("ts", "2 minutes").dropDuplicatesWithinWatermark(["event_id"])
                     .groupBy(F.window("ts", "1 minute").alias("w"))
                     .agg(F.count("*").alias("orders"),
                          F.sum((F.col("status") == "paid").cast("int")).alias("paid"),
                          F.sum((F.col("status") == "payment_failed").cast("int")).alias("payment_failed"),
                          F.sum((F.col("status") == "cancelled").cast("int")).alias("cancelled"),
                          F.sum(F.when(F.col("status") == "paid", F.col("total_cents")).otherwise(0)).alias("revenue_cents"))
                     .select(F.col("w.start").alias("window_start"), "orders", "paid", "payment_failed", "cancelled", "revenue_cents"))


def write_orders(df, batch_id):
    rows = [r.asDict() for r in df.collect()]
    if not rows:
        return
    # keyed on the window: a batch replayed after a crash gives the same table
    with psycopg.connect(DSN) as conn:
        for r in rows:
            conn.execute("INSERT INTO analytics.kpi_minute (window_start, orders, paid, payment_failed, cancelled, revenue_cents) "
                         "VALUES (%(window_start)s, %(orders)s, %(paid)s, %(payment_failed)s, %(cancelled)s, %(revenue_cents)s) "
                         "ON CONFLICT (window_start) DO UPDATE SET orders = EXCLUDED.orders, paid = EXCLUDED.paid, "
                         "payment_failed = EXCLUDED.payment_failed, cancelled = EXCLUDED.cancelled, "
                         "revenue_cents = EXCLUDED.revenue_cents, updated_at = now()", r)
            if r["payment_failed"] >= FAIL_MIN and r["payment_failed"] >= FAIL_SHARE * r["orders"]:
                alert(conn, "payment_failures", r["window_start"], "critical",
                      "%d failed payments out of %d orders in one minute" % (r["payment_failed"], r["orders"]), r["payment_failed"])
            if r["orders"] >= SPIKE_ORDERS:
                alert(conn, "order_spike", r["window_start"], "warning", "%d orders in one minute" % r["orders"], r["orders"])


# clicks ----------------------------------------------------------------------------------------------------------------
clicks = kafka("clicks.events", T.StructType([
    T.StructField("event_id", T.StringType()), T.StructField("type", T.StringType()), T.StructField("session_id", T.StringType()),
    T.StructField("product_id", T.IntegerType()), T.StructField("qty", T.IntegerType()), T.StructField("ts", T.StringType())]))
clicks = clicks.withWatermark("ts", "2 minutes").dropDuplicatesWithinWatermark(["event_id"])

count_type = lambda t: F.sum((F.col("type") == t).cast("int"))
traffic = (clicks.groupBy(F.window("ts", "1 minute").alias("w"))
           .agg(count_type("page_view").alias("page_views"), count_type("product_view").alias("product_views"),
                count_type("search").alias("searches"), count_type("add_to_cart").alias("add_to_cart"),
                count_type("checkout").alias("checkouts"), F.approx_count_distinct("session_id").alias("sessions"))
           .select(F.col("w.start").alias("window_start"), "page_views", "product_views", "searches", "add_to_cart", "checkouts", "sessions"))


def write_traffic(df, batch_id):
    rows = [r.asDict() for r in df.collect()]
    if not rows:
        return
    with psycopg.connect(DSN) as conn:
        for r in rows:
            conn.execute("INSERT INTO analytics.clicks_minute (window_start, page_views, product_views, searches, add_to_cart, checkouts, sessions) "
                         "VALUES (%(window_start)s, %(page_views)s, %(product_views)s, %(searches)s, %(add_to_cart)s, %(checkouts)s, %(sessions)s) "
                         "ON CONFLICT (window_start) DO UPDATE SET page_views = EXCLUDED.page_views, product_views = EXCLUDED.product_views, "
                         "searches = EXCLUDED.searches, add_to_cart = EXCLUDED.add_to_cart, checkouts = EXCLUDED.checkouts, "
                         "sessions = EXCLUDED.sessions, updated_at = now()", r)


# a visit = events of one session with no gap longer than SESSION_GAP; emitted once the visit is over (append mode)
visits = (clicks.groupBy("session_id", F.session_window("ts", SESSION_GAP).alias("s"))
          .agg(F.sum(F.when(F.col("type") == "add_to_cart", F.coalesce("qty", F.lit(1))).otherwise(0)).alias("items_added"),
               F.max((F.col("type") == "checkout").cast("int")).alias("checked_out"))
          .select("session_id", F.col("s.start").alias("session_start"), F.col("s.end").alias("session_end"), "items_added", "checked_out"))


def write_visits(df, batch_id):
    rows = [r.asDict() for r in df.collect()]
    if not rows:
        return
    with psycopg.connect(DSN) as conn:
        for r in rows:
            conn.execute("INSERT INTO analytics.cart_sessions (session_id, session_start, session_end, items_added, checked_out) "
                         "VALUES (%s, %s, %s, %s, %s) ON CONFLICT (session_id, session_start) DO UPDATE SET "
                         "session_end = EXCLUDED.session_end, items_added = EXCLUDED.items_added, checked_out = EXCLUDED.checked_out",
                         (r["session_id"], r["session_start"], r["session_end"], r["items_added"], bool(r["checked_out"])))
        # alert on the minutes touched by this batch, counted from the table (so a replay does not count twice)
        for m in conn.execute("SELECT date_trunc('minute', session_end) AS m, count(*) AS n FROM analytics.cart_sessions "
                              "WHERE NOT checked_out AND items_added > 0 AND date_trunc('minute', session_end) = ANY(%s) GROUP BY 1",
                              (list({r["session_end"].replace(second=0, microsecond=0) for r in rows}),)).fetchall():
            if m[1] >= ABANDON_MIN:
                alert(conn, "abandoned_carts", m[0], "warning", "%d carts abandoned in one minute" % m[1], m[1])


# stock -----------------------------------------------------------------------------------------------------------------
stock = kafka("stock.events", T.StructType([
    T.StructField("event_id", T.StringType()), T.StructField("type", T.StringType()), T.StructField("warehouse_id", T.LongType()),
    T.StructField("warehouse_used", T.IntegerType()), T.StructField("warehouse_capacity", T.IntegerType()),
    T.StructField("product_id", T.IntegerType()), T.StructField("product_available", T.IntegerType()), T.StructField("ts", T.StringType())]))


def write_stock(df, batch_id):
    # stock-out coming: the latest level of each product in this batch, alert while it is low (sold out = 0 included)
    low = (df.where(F.col("product_available").isNotNull()).groupBy("product_id")
           .agg(F.max_by(F.struct("product_available", "ts"), "ts").alias("l")).select("product_id", "l.*")
           .where(F.col("product_available") <= LOW_UNITS).collect())
    if low:
        with psycopg.connect(DSN) as conn:
            for r in low:
                # one alert per product and hour (updated in place), so a busy product does not push the other alerts away
                alert(conn, "low_stock_%d" % r["product_id"], r["ts"].replace(minute=0, second=0, microsecond=0),
                      "critical" if r["product_available"] <= 0 else "warning",
                      "product %d: %d units left in all sites" % (r["product_id"], r["product_available"]), r["product_available"])
    latest = (df.where(F.col("warehouse_used").isNotNull() & (F.col("warehouse_capacity") > 0))
              .groupBy("warehouse_id").agg(F.max_by(F.struct("warehouse_used", "warehouse_capacity", "ts"), "ts").alias("l"))
              .select("warehouse_id", "l.*").collect())
    if not latest:
        return
    with psycopg.connect(DSN) as conn:
        for r in latest:
            pct = round(100.0 * r["warehouse_used"] / r["warehouse_capacity"], 1)
            # only a newer event replaces the stored value: replays and late events cannot move the fill rate backwards
            conn.execute("INSERT INTO analytics.warehouse_fill_live (warehouse_id, used, capacity, fill_pct, updated_at) VALUES (%s, %s, %s, %s, %s) "
                         "ON CONFLICT (warehouse_id) DO UPDATE SET used = EXCLUDED.used, capacity = EXCLUDED.capacity, "
                         "fill_pct = EXCLUDED.fill_pct, updated_at = EXCLUDED.updated_at "
                         "WHERE analytics.warehouse_fill_live.updated_at <= EXCLUDED.updated_at",
                         (r["warehouse_id"], r["warehouse_used"], r["warehouse_capacity"], pct, r["ts"]))
            if pct > FULL_PCT:
                alert(conn, "warehouse_full_%d" % r["warehouse_id"], r["ts"].replace(second=0, microsecond=0), "warning",
                      "site %d is %.1f %% full" % (r["warehouse_id"], pct), int(pct))


# start -----------------------------------------------------------------------------------------------------------------
def start(name, df, fn, mode, trigger=TRIGGER):
    return (df.writeStream.queryName(name).outputMode(mode).foreachBatch(fn)
            .option("checkpointLocation", "%s/%s" % (CHECKPOINTS, "orders_kpi" if name == "orders" else name))
            .trigger(processingTime=trigger).start())


queries = [start("orders", orders_per_minute, write_orders, "update"),
           start("clicks", traffic, write_traffic, "update"),
           start("carts", visits, write_visits, "append"),
           start("stock", stock, write_stock, "append", STOCK_TRIGGER)]


def offsets_total(progress, key):
    total = 0
    for src in progress.get("sources", []):
        for parts in (src.get(key) or {}).values():
            total += sum(parts.values())
    return total


seen = {}
while any(q.isActive for q in queries):
    time.sleep(4)
    # recentProgress, not lastProgress: a stateful query runs an empty batch right after a data batch (to move the
    # watermark), so looking only at the last one would miss most of the batches that read something
    for q, p in [(q, p) for q in queries for p in q.recentProgress]:
        if p["batchId"] <= seen.get(q.name, -1):
            continue
        seen[q.name] = p["batchId"]
        if not p.get("numInputRows"):
            continue
        lag = offsets_total(p, "latestOffset") - offsets_total(p, "endOffset")
        with psycopg.connect(DSN) as conn:
            conn.execute("INSERT INTO analytics.pipeline_progress (query_name, batch_id, input_rows, input_rate, processed_rate, batch_ms, lag_messages) "
                         "VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (query_name, batch_id) DO NOTHING",
                         (q.name, p["batchId"], p["numInputRows"], p.get("inputRowsPerSecond"), p.get("processedRowsPerSecond"),
                          (p.get("durationMs") or {}).get("triggerExecution"), lag))
    for q in queries:
        if q.exception():
            raise q.exception()
