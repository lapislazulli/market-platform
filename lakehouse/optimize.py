"""Measures what compaction changes: the same query on many small files, then after OPTIMIZE."""
import statistics
import time

from delta.tables import DeltaTable
from pyspark.sql import functions as F

from common import path, read_delta, spark_session, write_delta

spark = spark_session("optimize")
src = read_delta(spark, "curated", "instacart_order_lines")
n = src.count()
# 80 files is what many small streaming commits leave behind
src.repartition(80).write.format("delta").mode("overwrite").option("overwriteSchema", "true").save(path("sandbox", "lines_small"))
target = path("sandbox", "lines_small")


def query():
    return spark.read.format("delta").load(target).groupBy("product_id").agg(F.count("*").alias("n"), F.avg("reordered").alias("r")).orderBy(F.desc("n")).limit(10).collect()


def measure():
    query()                                                     # warm up the jvm and the s3 connection
    runs = []
    for _ in range(5):
        t = time.perf_counter()
        query()
        runs.append(time.perf_counter() - t)
    detail = DeltaTable.forPath(spark, target).detail().first()
    return statistics.median(runs), detail["numFiles"], detail["sizeInBytes"]


before = measure()
DeltaTable.forPath(spark, target).optimize().executeCompaction()
after = measure()
rows = [("files", before[1], after[1]), ("median query time (s)", round(before[0], 2), round(after[0], 2)),
        ("size on disk (MB)", round(before[2] / 1e6, 1), round(after[2] / 1e6, 1))]
print("\ntable of %d rows (instacart order lines)" % n)
print("%-24s %10s %10s" % ("", "before", "after OPTIMIZE"))
for name, b, a in rows:
    print("%-24s %10s %10s" % (name, b, a))
print("speed-up x%.1f" % (before[0] / after[0]))
open("/exports/optimization.md", "w").write(
    "# Lake optimization (compaction)\n\nSame aggregation on %d rows, median of 5 runs.\n\n| | before | after OPTIMIZE |\n|---|---:|---:|\n%s\n\nspeed-up x%.1f\n"
    % (n, "\n".join("| %s | %s | %s |" % r for r in rows), before[0] / after[0]))
