"""Reads order events from Kafka, counts them per minute and raises alerts. Results go to the analytics schema."""
import os
import time

import psycopg
from pyspark.sql import SparkSession, functions as F, types as T

KAFKA = os.environ.get("KAFKA_BOOTSTRAP", "kafka:19092")
TOPIC = os.environ.get("EVENTS_TOPIC", "orders.events")
CHECKPOINT = os.environ.get("CHECKPOINT_DIR", "/checkpoints/orders_kpi")
FAIL_MIN = int(os.environ.get("ALERT_FAILED_MIN", "5"))          # failed payments in one minute...
FAIL_SHARE = float(os.environ.get("ALERT_FAILED_SHARE", "0.1"))  # ...and at least this share of the minute's orders
SPIKE_ORDERS = int(os.environ.get("ALERT_SPIKE_ORDERS", "150"))

DSN = "host=%s dbname=%s user=%s password=%s" % (os.environ["DB_HOST"], os.environ["DB_NAME"],
                                                 os.environ["DB_USER"], os.environ["DB_PASSWORD"])

schema = T.StructType([
    T.StructField("event_id", T.StringType()), T.StructField("order_ref", T.StringType()),
    T.StructField("status", T.StringType()), T.StructField("total_cents", T.LongType()),
    T.StructField("customer_hash", T.StringType()), T.StructField("ts", T.StringType()),
])

spark = (SparkSession.builder.appName("market-orders-stream")
         .config("spark.jars.packages", "org.apache.spark:spark-sql-kafka-0-10_2.12:3.5.3")
         .config("spark.jars.ivy", "/ivy")
         .config("spark.sql.shuffle.partitions", "3")
         .config("spark.sql.session.timeZone", "UTC")
         .getOrCreate())
spark.sparkContext.setLogLevel("WARN")

raw = (spark.readStream.format("kafka")
       .option("kafka.bootstrap.servers", KAFKA).option("subscribe", TOPIC)
       .option("startingOffsets", "earliest").option("failOnDataLoss", "false").load())

events = (raw.select(F.from_json(F.col("value").cast("string"), schema).alias("e")).select("e.*")
          .withColumn("ts", F.to_timestamp("ts")).where(F.col("ts").isNotNull()))

# 2 minutes of lateness allowed; an event_id seen twice inside that delay is counted once
per_minute = (events.withWatermark("ts", "2 minutes")
              .dropDuplicatesWithinWatermark(["event_id"])
              .groupBy(F.window("ts", "1 minute").alias("w"))
              .agg(F.count("*").alias("orders"),
                   F.sum((F.col("status") == "paid").cast("int")).alias("paid"),
                   F.sum((F.col("status") == "payment_failed").cast("int")).alias("payment_failed"),
                   F.sum((F.col("status") == "cancelled").cast("int")).alias("cancelled"),
                   F.sum(F.when(F.col("status") == "paid", F.col("total_cents")).otherwise(0)).alias("revenue_cents"))
              .select(F.col("w.start").alias("window_start"), "orders", "paid", "payment_failed", "cancelled", "revenue_cents"))

UPSERT = """INSERT INTO analytics.kpi_minute (window_start, orders, paid, payment_failed, cancelled, revenue_cents)
VALUES (%(window_start)s, %(orders)s, %(paid)s, %(payment_failed)s, %(cancelled)s, %(revenue_cents)s)
ON CONFLICT (window_start) DO UPDATE SET orders = EXCLUDED.orders, paid = EXCLUDED.paid,
  payment_failed = EXCLUDED.payment_failed, cancelled = EXCLUDED.cancelled,
  revenue_cents = EXCLUDED.revenue_cents, updated_at = now()"""
ALERT = """INSERT INTO analytics.alerts (kind, window_start, severity, message, value)
VALUES (%s, %s, %s, %s, %s)
ON CONFLICT (kind, window_start) DO UPDATE SET message = EXCLUDED.message, value = EXCLUDED.value"""


def write_batch(df, batch_id):
    rows = [r.asDict() for r in df.collect()]
    if not rows:
        return
    # the upsert is keyed on the window, so a batch replayed after a crash gives the same table
    with psycopg.connect(DSN) as conn:
        for r in rows:
            conn.execute(UPSERT, r)
            if r["payment_failed"] >= FAIL_MIN and r["payment_failed"] >= FAIL_SHARE * r["orders"]:
                conn.execute(ALERT, ("payment_failures", r["window_start"], "critical",
                                     "%d failed payments out of %d orders in one minute" % (r["payment_failed"], r["orders"]),
                                     r["payment_failed"]))
            if r["orders"] >= SPIKE_ORDERS:
                conn.execute(ALERT, ("order_spike", r["window_start"], "warning",
                                     "%d orders in one minute" % r["orders"], r["orders"]))
    print("batch %s: %d window(s) written" % (batch_id, len(rows)), flush=True)


query = (per_minute.writeStream.outputMode("update").foreachBatch(write_batch)
         .option("checkpointLocation", CHECKPOINT).trigger(processingTime="5 seconds").start())


def offsets_total(progress, key):
    total = 0
    for src in progress.get("sources", []):
        for parts in (src.get(key) or {}).values():
            total += sum(parts.values())
    return total


seen = -1
while query.isActive:
    time.sleep(4)
    p = query.lastProgress
    if not p or p["batchId"] == seen or not p.get("numInputRows"):
        continue
    seen = p["batchId"]
    lag = offsets_total(p, "latestOffset") - offsets_total(p, "endOffset")
    with psycopg.connect(DSN) as conn:
        conn.execute("INSERT INTO analytics.pipeline_progress (batch_id, input_rows, input_rate, processed_rate, batch_ms, lag_messages) "
                     "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (batch_id) DO NOTHING",
                     (p["batchId"], p["numInputRows"], p.get("inputRowsPerSecond"), p.get("processedRowsPerSecond"),
                      (p.get("durationMs") or {}).get("triggerExecution"), lag))
query.awaitTermination()
