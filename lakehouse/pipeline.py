"""Data lake pipeline. Usage: python pipeline.py [ingest|stage|curate|consume|catalog|all]

raw         data as received (postgres snapshot, mongodb catalog through its API, kafka events, instacart files)
staging     typed and deduplicated; customer e-mails replaced by a pseudonym, names dropped
curated     rows that pass the quality rules (the others go to quarantine with the rules they broke)
consumption tables ready for analysis, plus the data catalog and the quality report
"""
import json
import os
import sys
import urllib.request
from datetime import datetime, timezone

from pyspark.sql import Window, functions as F, types as T

from common import Metrics, path, read_delta, spark_session, write_delta

spark = spark_session()
metrics = Metrics()
RUN_AT = datetime.now(timezone.utc)
PII_KEY = os.environ["PII_KEY"]
JDBC = "jdbc:postgresql://%s:5432/%s" % (os.environ["DB_HOST"], os.environ["DB_NAME"])
STATUSES = ["pending", "paid", "preparing", "payment_failed", "shipped", "delivered", "cancelled"]


def lineage(df, source):
    return df.withColumn("_source", F.lit(source)).withColumn("_ingested_at", F.current_timestamp())


# ---------------------------------------------------------------- raw
def pg(table):
    return (spark.read.format("jdbc").option("url", JDBC).option("dbtable", table).option("driver", "org.postgresql.Driver")
            .option("user", os.environ["DB_USER"]).option("password", os.environ["DB_PASSWORD"]).load())


def api_catalog():
    """The catalog lives in MongoDB and is only reachable through its GraphQL API, so the lake reads it the same way."""
    base = os.environ["API_URL"]
    req = urllib.request.Request(base + "/v1/auth/login", json.dumps({"email": os.environ["API_USER"], "password": os.environ["API_PASSWORD"]}).encode(),
                                 {"Content-Type": "application/json"})
    token = json.load(urllib.request.urlopen(req))["access_token"]
    query = "{ products(includeArchived: true, limit: 500) { productId name category priceCents status attributes } }"
    req = urllib.request.Request(base + "/v1/graphql", json.dumps({"query": query}).encode(),
                                 {"Content-Type": "application/json", "Authorization": "Bearer " + token})
    products = json.load(urllib.request.urlopen(req))["data"]["products"]
    rows = [(p["productId"], p["name"], p["category"], p["priceCents"], p["status"], json.dumps(p["attributes"] or {}, ensure_ascii=False)) for p in products]
    schema = "product_id int, name string, category string, price_cents int, status string, attributes_json string"
    return spark.createDataFrame(rows, schema)


def ingest():
    print("== raw")
    for table, name in [("orders.orders", "pg_orders"), ("orders.order_lines", "pg_order_lines"), ("orders.customers", "pg_customers"),
                        ("payments.payments", "pg_payments"), ("inventory.stock_lots", "pg_stock_lots"),
                        ("inventory.warehouses", "pg_warehouses"), ("inventory.waste_events", "pg_waste_events")]:
        metrics.timed("raw", name, lambda t=table, n=name: (lambda d: (write_delta(d, "raw", n), d)[1])(lineage(pg(t), "postgresql:" + t)))
    metrics.timed("raw", "mongo_catalog", lambda: (lambda d: (write_delta(d, "raw", "mongo_catalog"), d)[1])(lineage(api_catalog(), "mongodb:catalog (graphql)")))

    # kafka: streaming API used incrementally. availableNow reads what is new since the checkpoint, then stops.
    q = (spark.readStream.format("kafka").option("kafka.bootstrap.servers", os.environ["KAFKA_BOOTSTRAP"]).option("subscribe", "orders.events")
         .option("startingOffsets", "earliest").option("failOnDataLoss", "false").load()
         .select(F.col("value").cast("string").alias("value"), "topic", "partition", "offset", F.col("timestamp").alias("kafka_ts"))
         .withColumn("_ingested_at", F.current_timestamp())
         .writeStream.format("delta").option("checkpointLocation", path("_checkpoints", "kafka_order_events"))
         .trigger(availableNow=True).start(path("raw", "kafka_order_events")))
    q.awaitTermination()
    n = read_delta(spark, "raw", "kafka_order_events").count()
    metrics.rows.append(("raw", "kafka_order_events", n, 0.0, 0))
    print("  %-12s %-26s %9d rows (incremental)" % ("raw", "kafka_order_events", n))

    for f in ("orders", "order_lines", "products"):
        name = "instacart_" + f
        metrics.timed("raw", name, lambda f=f, name=name: (lambda d: (write_delta(d, "raw", name), d)[1])(
            lineage(spark.read.option("header", True).csv("/data/instacart/%s.csv" % f), "file:instacart/%s.csv" % f)))


# ---------------------------------------------------------------- staging
def pseudonym(col):
    """Same keyed hash as the orders service puts in its Kafka events, so both can be joined."""
    return F.substring(F.sha2(F.concat(F.lit(PII_KEY + ":"), F.lower(col)), 256), 1, 12)


def stage():
    print("== staging")
    raw = lambda n: read_delta(spark, "raw", n)
    event_schema = ("event_id string, order_ref string, status string, total_cents long, customer_hash string, ts string, "
                    "lines array<struct<product_id:int,qty:int>>")
    jobs = {
        "customers": lambda: raw("pg_customers").select("id", pseudonym(F.col("email")).alias("customer_key"), "created_at").dropDuplicates(["id"]),
        "orders": lambda: raw("pg_orders").dropDuplicates(["id", "created_at"]).drop("_source", "_ingested_at"),
        "order_lines": lambda: raw("pg_order_lines").dropDuplicates(["id"]).drop("_source", "_ingested_at"),
        "payments": lambda: raw("pg_payments").dropDuplicates(["id"]).drop("_source", "_ingested_at"),
        "stock_lots": lambda: raw("pg_stock_lots").dropDuplicates(["id"]).drop("_source", "_ingested_at"),
        "warehouses": lambda: raw("pg_warehouses").dropDuplicates(["id"]).drop("_source", "_ingested_at"),
        "waste_events": lambda: raw("pg_waste_events").dropDuplicates(["id"]).drop("_source", "_ingested_at"),
        "catalog": lambda: (raw("mongo_catalog").dropDuplicates(["product_id"])
                            .withColumn("brand", F.get_json_object("attributes_json", "$.brand"))
                            .withColumn("nutriscore", F.get_json_object("attributes_json", "$.nutriscore"))
                            .withColumn("storage", F.get_json_object("attributes_json", "$.storage"))
                            .withColumn("kcal_100g", F.get_json_object("attributes_json", "$.kcal_100g").cast("double"))
                            .withColumn("sugars_100g", F.get_json_object("attributes_json", "$.sugars_100g").cast("double"))
                            .withColumn("shelf_life_days", F.get_json_object("attributes_json", "$.shelf_life_days").cast("int"))
                            .drop("_source", "_ingested_at")),
        "events": lambda: (raw("kafka_order_events").select(F.from_json("value", event_schema).alias("e"), "partition", "offset")
                           .select("e.*", "partition", "offset").withColumn("ts", F.to_timestamp("ts"))),
        "instacart_orders": lambda: (raw("instacart_orders").select(*[F.col(c).cast("int") for c in ("order_id", "user_id", "order_number", "order_dow", "order_hour_of_day")],
                                                                  F.col("eval_set"), F.col("days_since_prior_order").cast("double"))),
        "instacart_order_lines": lambda: raw("instacart_order_lines").select(*[F.col(c).cast("int") for c in ("order_id", "product_id", "add_to_cart_order", "reordered")]),
        "instacart_products": lambda: raw("instacart_products").select(F.col("product_id").cast("int"), "product_name", "aisle", "department"),
    }
    for name, fn in jobs.items():
        metrics.timed("staging", name, lambda n=name, f=fn: (lambda d: (write_delta(d, "staging", n), d)[1])(f()))


# ---------------------------------------------------------------- curated: quality rules
RULES = {
    "orders": ([("id_not_null", F.col("id").isNotNull()), ("total_not_negative", F.col("total_cents") >= 0),
                ("status_known", F.col("status").isin(STATUSES)), ("created_at_not_null", F.col("created_at").isNotNull())], ["id", "created_at"]),
    "order_lines": ([("qty_positive", F.col("qty") > 0), ("price_not_negative", F.col("unit_cents") >= 0),
                     ("product_id_not_null", F.col("product_id").isNotNull())], ["id"]),
    "payments": ([("amount_not_negative", F.col("amount_cents") >= 0),
                  ("status_known", F.col("status").isin("pending", "authorized", "captured", "failed", "refunded"))], ["id"]),
    "catalog": ([("name_min_3_chars", F.length("name") >= 3), ("price_positive", F.col("price_cents") > 0), ("category_not_null", F.col("category").isNotNull()),
                 ("kcal_plausible", F.col("kcal_100g").isNull() | F.col("kcal_100g").between(0, 900)),
                 ("sugars_plausible", F.col("sugars_100g").isNull() | F.col("sugars_100g").between(0, 100)),
                 ("nutriscore_a_to_e", F.col("nutriscore").isNull() | F.col("nutriscore").isin("A", "B", "C", "D", "E"))], ["product_id"]),
    "events": ([("event_id_not_null", F.col("event_id").isNotNull()), ("status_known", F.col("status").isin("paid", "payment_failed", "cancelled")),
                ("total_not_negative", F.col("total_cents") >= 0), ("ts_not_null", F.col("ts").isNotNull())], ["event_id"]),
    "instacart_orders": ([("hour_0_23", F.col("order_hour_of_day").between(0, 23)), ("dow_0_6", F.col("order_dow").between(0, 6)),
                          ("user_id_not_null", F.col("user_id").isNotNull())], ["order_id"]),
    "instacart_order_lines": ([("product_id_not_null", F.col("product_id").isNotNull()), ("reordered_0_or_1", F.col("reordered").isin(0, 1))], ["order_id", "product_id"]),
}
PASS_THROUGH = ["customers", "stock_lots", "warehouses", "waste_events", "instacart_products"]   # reference data: copied as is
quality = []


def apply_rules(name, df, rules, key):
    """Splits df into rows that pass every rule and rows that do not (with the names of the rules they broke)."""
    total = df.count()
    df = df.withColumn("_rn", F.row_number().over(Window.partitionBy(*key).orderBy(F.lit(1))))   # a repeated key is a duplicate
    checks = rules + [("duplicate_key", F.col("_rn") == 1)]
    flags = [F.coalesce(c, F.lit(False)) for _, c in checks]
    df = df.withColumn("_failed_rules", F.array_compact(F.array(*[F.when(~f, F.lit(r)) for (r, _), f in zip(checks, flags)])))
    df.cache()
    failed = df.select(*[F.sum((~f).cast("int")).alias(r) for (r, _), f in zip(checks, flags)]).first().asDict()
    good = df.where(F.size("_failed_rules") == 0).drop("_failed_rules", "_rn")
    bad = df.where(F.size("_failed_rules") > 0).drop("_rn")
    return total, good, bad, [(name, r, total, int(failed[r] or 0)) for r, _ in checks]


def curate():
    print("== curated")
    for name, (rules, key) in RULES.items():
        total, good, bad, report = apply_rules(name, read_delta(spark, "staging", name), rules, key)
        write_delta(good, "curated", name)
        write_delta(bad, "quarantine", name)
        n_bad = bad.count()
        quality.extend(report)
        print("  %-24s %9d rows  ->  %9d curated, %d quarantined" % (name, total, total - n_bad, n_bad), flush=True)
    for name in PASS_THROUGH:
        write_delta(read_delta(spark, "staging", name), "curated", name)
        print("  %-24s reference data, copied" % name)


def quality_demo():
    """The real data is clean, so this shows the gate working: 5 deliberately broken order lines are added to a copy."""
    print("== quality demo (injected bad rows, nothing is written to curated)")
    base = read_delta(spark, "staging", "order_lines").limit(200)
    bad_rows = spark.createDataFrame(
        [(900001, 1, 1, 7, 0, 899), (900002, 1, 1, 7, -3, 899), (900003, 1, 1, None, 2, 899), (900004, 1, 1, 7, 2, -50), (900001, 1, 1, 7, 0, 899)],
        "id long, order_id long, order_created_at int, product_id int, qty int, unit_cents int").withColumn("order_created_at", F.current_timestamp())
    df = base.select(*bad_rows.columns).unionByName(bad_rows)
    rules, key = RULES["order_lines"]
    total, good, bad, report = apply_rules("order_lines", df, rules, key)
    print("  %d rows checked, %d passed, %d quarantined:" % (total, good.count(), bad.count()))
    bad.select("id", "product_id", "qty", "unit_cents", "_failed_rules").orderBy("id").show(truncate=False)
    write_delta(bad, "quarantine", "order_lines_demo")


# ---------------------------------------------------------------- consumption
def consume():
    print("== consumption")
    cur = lambda n: read_delta(spark, "curated", n)
    pay = cur("payments").groupBy("order_ref").agg(F.max_by("status", "id").alias("payment_status"))
    orders = cur("orders")
    fact = (orders.join(cur("customers").select(F.col("id").alias("customer_id"), "customer_key"), "customer_id", "left")
            .join(pay, orders.reference == pay.order_ref, "left").drop("order_ref")
            .withColumn("order_date", F.to_date("created_at")).select("reference", "order_date", "created_at", "customer_key", "status",
                                                                       "payment_status", "total_cents"))
    metrics.timed("consumption", "fact_orders", lambda: (write_delta(fact, "consumption", "fact_orders", partition_by="order_date"), fact)[1])

    daily = fact.groupBy("order_date").agg(F.count("*").alias("orders"), F.sum((F.col("status") == "paid").cast("int")).alias("paid_orders"),
                                           F.sum(F.when(F.col("status") == "paid", F.col("total_cents")).otherwise(0)).alias("revenue_cents"))
    daily = daily.withColumn("avg_basket_cents", F.round(F.col("revenue_cents") / F.col("paid_orders")))
    metrics.timed("consumption", "kpi_daily_sales", lambda: (write_delta(daily, "consumption", "kpi_daily_sales"), daily)[1])

    fill = (cur("warehouses").withColumn("fill_pct", F.round(F.col("used") / F.col("capacity") * 100, 1))
            .withColumn("alert_over_90", F.col("fill_pct") > 90).select("name", "kind", "city", "lat", "lon", "capacity", "used", "fill_pct", "alert_over_90"))
    metrics.timed("consumption", "warehouse_fill", lambda: (write_delta(fill, "consumption", "warehouse_fill"), fill)[1])

    lots = cur("stock_lots").join(cur("catalog").select("product_id", "category", "name"), "product_id", "left")
    days = F.datediff("expires_on", F.current_date())
    waste = (lots.where(F.col("expires_on").isNotNull()).groupBy("category")
             .agg(F.sum("qty").alias("units"), F.sum(F.when(days < 0, F.col("qty") - F.col("reserved")).otherwise(0)).alias("units_expired"),
                  F.sum(F.when(days.between(0, 3), F.col("qty") - F.col("reserved")).otherwise(0)).alias("units_expiring_3_days"),
                  F.countDistinct("product_id").alias("products")))
    metrics.timed("consumption", "waste_exposure", lambda: (write_delta(waste, "consumption", "waste_exposure"), waste)[1])

    ev = cur("events")
    per_min = ev.groupBy(F.window("ts", "1 minute").alias("w")).agg(F.count("*").alias("orders"), F.sum((F.col("status") == "payment_failed").cast("int")).alias("payment_failed")
                                                                  ).select(F.col("w.start").alias("minute"), "orders", "payment_failed")
    metrics.timed("consumption", "events_per_minute", lambda: (write_delta(per_min, "consumption", "events_per_minute"), per_min)[1])
    matched = ev.join(fact.select("reference", "customer_key"), ev.order_ref == fact.reference, "left_semi").count()
    total_ev = ev.count()
    print("  integration check: %d/%d kafka events match an order in postgres" % (matched, total_ev))
    same_customer = ev.join(fact.select("reference", "customer_key"), ev.order_ref == fact.reference).where(ev.customer_hash == F.col("customer_key")).count()
    print("  integration check: %d events carry the same customer pseudonym as the postgres side" % same_customer)

    io, il, ip = cur("instacart_orders"), cur("instacart_order_lines"), cur("instacart_products")
    hourly = io.groupBy("order_dow", "order_hour_of_day").agg(F.count("*").alias("orders"))
    metrics.timed("consumption", "instacart_orders_by_hour", lambda: (write_delta(hourly, "consumption", "instacart_orders_by_hour"), hourly)[1])
    dept = (il.join(F.broadcast(ip), "product_id").groupBy("department")
            .agg(F.count("*").alias("lines"), F.round(F.avg("reordered") * 100, 1).alias("reorder_rate_pct")))
    metrics.timed("consumption", "instacart_by_department", lambda: (write_delta(dept, "consumption", "instacart_by_department"), dept)[1])


# ---------------------------------------------------------------- catalog + reports
CATALOG_INFO = {  # dataset -> (owner, description, contains personal data)
    "pg_customers": ("orders team", "shop customers (e-mail and name)", True), "pg_orders": ("orders team", "orders, snapshot", False),
    "pg_order_lines": ("orders team", "order lines", False), "pg_payments": ("payments team", "payments", False),
    "pg_stock_lots": ("logistics", "stock lots with best-before dates", False), "pg_warehouses": ("logistics", "warehouses and stores", False),
    "pg_waste_events": ("logistics", "expired / donated / transferred units", False), "mongo_catalog": ("catalog team", "product catalog (read through the GraphQL API)", False),
    "kafka_order_events": ("data team", "order outcome events, incremental from kafka", False), "instacart_orders": ("data team", "real Instacart orders (sample)", False),
    "instacart_order_lines": ("data team", "real Instacart order lines (sample)", False), "instacart_products": ("data team", "Instacart products", False),
    "customers": ("data team", "customers with pseudonym only (no e-mail, no name)", False), "fact_orders": ("data team", "orders with customer pseudonym and payment status", False),
    "kpi_daily_sales": ("data team", "daily orders and revenue", False), "warehouse_fill": ("logistics", "fill rate per site, alert above 90%", False),
    "waste_exposure": ("logistics", "units at risk of expiring, by category", False), "events_per_minute": ("data team", "orders per minute from kafka events", False),
    "instacart_orders_by_hour": ("data team", "orders by weekday and hour", False), "instacart_by_department": ("data team", "lines and reorder rate by department", False),
}
ZONES = ["raw", "staging", "curated", "quarantine", "consumption"]


def build_catalog():
    print("== catalog")
    from delta.tables import DeltaTable
    rows = []
    for zone in ZONES:
        for obj in spark.sparkContext._jvm.org.apache.hadoop.fs.Path(path(zone, "")).getFileSystem(spark.sparkContext._jsc.hadoopConfiguration()).listStatus(
                spark.sparkContext._jvm.org.apache.hadoop.fs.Path(path(zone, ""))):
            name = obj.getPath().getName()
            if name.startswith("_"):
                continue
            try:
                t = DeltaTable.forPath(spark, path(zone, name))
                d = t.detail().first()
                h = t.history(1).first()
                df = t.toDF()
                owner, desc, pii = CATALOG_INFO.get(name, CATALOG_INFO.get(name.replace("pg_", ""), ("data team", "", False)))
                source = (df.select("_source").first()[0] if "_source" in df.columns else "kafka:orders.events" if name.startswith("kafka") else "derived from " + {"staging": "raw", "curated": "staging", "quarantine": "staging", "consumption": "curated"}.get(zone, "raw"))
                rows.append((zone, name, source, owner, desc, "yes" if (pii and zone == "raw") else "no", df.count(), len(df.columns), d["numFiles"],
                             d["sizeInBytes"], h["version"], h["timestamp"].isoformat()))
            except Exception:
                continue
    cols = "zone string, dataset string, source string, owner string, description string, personal_data string, rows long, columns int, files long, bytes long, version long, last_updated string"
    cat = spark.createDataFrame(rows, cols).orderBy("zone", "dataset")
    write_delta(cat, "consumption", "data_catalog")
    lines = ["# Data catalog (generated by lakehouse/pipeline.py on %s)\n" % RUN_AT.strftime("%Y-%m-%d %H:%M UTC"),
             "| zone | dataset | source | owner | personal data | rows | files | version | last updated |", "|---|---|---|---|---|---:|---:|---:|---|"]
    for r in cat.collect():
        lines.append("| %s | %s | %s | %s | %s | %d | %d | %d | %s |" % (r.zone, r.dataset, r.source, r.owner, r.personal_data, r.rows, r.files, r.version, r.last_updated[:19]))
    open("/exports/data_catalog.md", "w").write("\n".join(lines) + "\n")
    print("  %d datasets catalogued -> docs/lake/data_catalog.md" % len(rows))


def write_reports():
    qs = spark.createDataFrame([(RUN_AT.isoformat(), d, r, t, f, round(100 * (t - f) / t, 2) if t else 100.0) for d, r, t, f in quality],
                               "run_at string, dataset string, rule string, checked long, failed long, pass_rate_pct double")
    write_delta(qs, "consumption", "quality_report", mode="append")
    lines = ["# Data quality report (run %s)\n" % RUN_AT.strftime("%Y-%m-%d %H:%M UTC"), "| dataset | rule | checked | failed | pass rate |", "|---|---|---:|---:|---:|"]
    for d, r, t, f in quality:
        lines.append("| %s | %s | %d | %d | %.2f%% |" % (d, r, t, f, 100 * (t - f) / t if t else 100))
    open("/exports/quality_report.md", "w").write("\n".join(lines) + "\n")
    ms = spark.createDataFrame([(RUN_AT.isoformat(),) + m for m in metrics.rows], "run_at string, stage string, dataset string, rows long, seconds double, rows_per_second long")
    write_delta(ms, "consumption", "pipeline_metrics", mode="append")
    print("  quality report and pipeline metrics written")


if __name__ == "__main__":
    step = sys.argv[1] if len(sys.argv) > 1 else "all"
    t0 = datetime.now()
    if step in ("ingest", "all"):
        ingest()
    if step in ("stage", "all"):
        stage()
    if step in ("curate", "all"):
        curate()
    if step == "quality-demo":
        quality_demo()
    if step in ("consume", "all"):
        consume()
    if step in ("catalog", "all"):
        if quality:
            write_reports()
        build_catalog()
    print("done in %.0fs" % (datetime.now() - t0).total_seconds())
