"""Lag benchmark: does an optimization make the lag go down? (make bench-lag)
Same processing as the orders query (1-minute window, 2-minute watermark, dedup on event_id), on separate bench.* topics
so no fake order reaches the real dashboards. A backlog of N events is written first, then each configuration drains it
with the same cap per micro-batch. Each batch's lag is written to analytics.pipeline_progress (query_name bench_<config>),
so the curves show up in Grafana's lag panel next to the real queries.
    configurations: kafka partitions x spark shuffle partitions
"""
import os
import sys
import time
import psycopg
from pyspark.sql import SparkSession, functions as F, types as T

N = int(os.environ.get("BENCH_EVENTS", "300000"))
CAP = int(os.environ.get("BENCH_MAX_PER_BATCH", "30000"))
KAFKA = os.environ.get("KAFKA_BOOTSTRAP", "kafka:19092")
DSN = "host=%s dbname=%s user=%s password=%s options='-c timezone=UTC'" % (
    os.environ["DB_HOST"], os.environ["DB_NAME"], os.environ["DB_USER"], os.environ["DB_PASSWORD"])
CONFIGS = [("p1_s200", 1, 200), ("p1_s3", 1, 3), ("p3_s3", 3, 3), ("p6_s6", 6, 6)]   # name, kafka partitions, shuffle partitions

spark = (SparkSession.builder.appName("bench-lag").config("spark.jars.packages", "org.apache.spark:spark-sql-kafka-0-10_2.12:3.5.3")
         .config("spark.jars.ivy", "/ivy").config("spark.sql.session.timeZone", "UTC").getOrCreate())
spark.sparkContext.setLogLevel("ERROR")


def fill(topic):
    # orders-like events over the last 10 minutes, 1 % sent twice (the dedup has work to do)
    df = (spark.range(N).withColumn("i", F.when(F.col("id") % 100 == 0, F.col("id") - 1).otherwise(F.col("id")))
          .select(F.to_json(F.struct(F.concat(F.lit("bench-"), F.col("i")).alias("event_id"),
                                     F.when(F.col("i") % 10 == 0, "payment_failed").otherwise("paid").alias("status"),
                                     (F.col("i") % 9000 + 100).alias("total_cents"),
                                     F.date_format(F.current_timestamp() - F.expr("make_interval(0,0,0,0,0,0, i % 600)"),
                                                   "yyyy-MM-dd'T'HH:mm:ss.SSSXXX").alias("ts"))).alias("value")))
    df.write.format("kafka").option("kafka.bootstrap.servers", KAFKA).option("topic", topic).save()


schema = T.StructType([T.StructField("event_id", T.StringType()), T.StructField("status", T.StringType()),
                       T.StructField("total_cents", T.LongType()), T.StructField("ts", T.StringType())])


def run(name, topic, shuffle):
    spark.conf.set("spark.sql.shuffle.partitions", str(shuffle))
    events = (spark.readStream.format("kafka").option("kafka.bootstrap.servers", KAFKA).option("subscribe", topic)
              .option("startingOffsets", "earliest").option("maxOffsetsPerTrigger", CAP).load()
              .select(F.from_json(F.col("value").cast("string"), schema).alias("e")).select("e.*").withColumn("ts", F.to_timestamp("ts")))
    agg = (events.withWatermark("ts", "2 minutes").dropDuplicatesWithinWatermark(["event_id"])
           .groupBy(F.window("ts", "1 minute")).agg(F.count("*").alias("orders"), F.sum("total_cents").alias("revenue")))
    q = (agg.writeStream.queryName(name).outputMode("update").foreachBatch(lambda df, _id: df.collect())
         .option("checkpointLocation", "/tmp/bench-%s-%d" % (name, time.time())).trigger(processingTime="1 second").start())
    t0, seen, rows = time.time(), -1, []
    done = False
    while not done:
        time.sleep(1)
        for p in q.recentProgress:              # every batch since the last look, even the ones shorter than the poll interval
            if p["batchId"] <= seen:
                continue
            seen = p["batchId"]
            done = record(name, topic, p, rows) or done
    q.stop()
    took = time.time() - t0
    busy = [r for r in rows if r[1]]
    return {"config": name, "drain_s": round(took, 1), "batches": len(busy),
            "avg_batch_ms": round(sum(r[3] for r in busy) / len(busy)), "rows_per_s": round(N / took),
            "lag_after_10s": next((r[4] for r in rows if sum(x[3] or 0 for x in rows[:rows.index(r) + 1]) >= 10000), 0)}


def record(name, topic, p, rows):
    src = p["sources"][0]
    lag = sum(src["latestOffset"][topic].values()) - sum(src["endOffset"][topic].values()) if src.get("latestOffset") and src.get("endOffset") else 0
    rows.append((p["batchId"], p["numInputRows"], p.get("processedRowsPerSecond"), (p.get("durationMs") or {}).get("triggerExecution"), lag))
    with psycopg.connect(DSN) as conn:
        conn.execute("INSERT INTO analytics.pipeline_progress (query_name, batch_id, input_rows, input_rate, processed_rate, batch_ms, lag_messages) "
                     "VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (query_name, batch_id) DO UPDATE SET at = now(), "
                     "input_rows = EXCLUDED.input_rows, processed_rate = EXCLUDED.processed_rate, batch_ms = EXCLUDED.batch_ms, "
                     "lag_messages = EXCLUDED.lag_messages",
                     ("bench_" + name, p["batchId"], p["numInputRows"], p.get("inputRowsPerSecond"), p.get("processedRowsPerSecond"),
                      (p.get("durationMs") or {}).get("triggerExecution"), lag))
    return lag == 0 and sum(r[1] for r in rows) >= N


results = []
for name, kparts, shuffle in CONFIGS:
    if len(sys.argv) > 1 and name not in sys.argv[1:]:
        continue
    topic = "bench.p%d" % kparts
    if not any(r["topic"] == topic for r in results):   # topics are (re)created empty by make bench-lag
        fill(topic)
    r = run(name, topic, shuffle)
    r["topic"] = topic
    results.append(r)
    print("  %-8s kafka partitions=%d shuffle=%-3d -> drained %d events in %5.1f s, %3d batches, %5d ms per batch, %6d rows/s, lag after 10 s: %d"
          % (name, kparts, shuffle, N, r["drain_s"], r["batches"], r["avg_batch_ms"], r["rows_per_s"], r["lag_after_10s"]), flush=True)
print("cores available to spark:", spark.sparkContext.defaultParallelism)
