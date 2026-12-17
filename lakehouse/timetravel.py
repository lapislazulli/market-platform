"""Time-travel demo on curated/orders: break the table, look at the old version, restore it."""
from delta.tables import DeltaTable

from common import path, spark_session

spark = spark_session("timetravel")
p = path("curated", "orders")
table = DeltaTable.forPath(spark, p)


def show(title):
    print("\n-- " + title)
    table.history().select("version", "timestamp", "operation", "operationMetrics").orderBy("version", ascending=False).limit(4).select(
        "version", "timestamp", "operation").show(truncate=False)


good = table.history(1).first()["version"]
n_good = spark.read.format("delta").load(p).count()
print("curated/orders at version %d: %d orders (%d paid)" % (good, n_good, spark.read.format("delta").load(p).where("status = 'paid'").count()))

table.delete("status = 'paid'")                         # the incident: a bad job deletes every paid order
n_bad = spark.read.format("delta").load(p).count()
print("after the bad job: %d orders" % n_bad)
show("history after the incident")

old = spark.read.format("delta").option("versionAsOf", good).load(p).count()
print("reading version %d still gives %d orders (the data was never lost)" % (good, old))

table.restoreToVersion(good)
n_back = spark.read.format("delta").load(p).count()
print("after RESTORE to version %d: %d orders" % (good, n_back))
show("history after the restore")
assert n_back == n_good, "restore did not bring the table back"
print("\nOK: table restored, %d rows as before" % n_back)
