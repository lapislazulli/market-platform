import os
import time

from pyspark.sql import SparkSession

BUCKET = os.environ.get("LAKE_BUCKET", "market-lake")
ROOT = "s3a://%s" % BUCKET
PACKAGES = ",".join([
    "io.delta:delta-spark_2.12:3.2.1",
    "org.apache.hadoop:hadoop-aws:3.3.4",
    "org.postgresql:postgresql:42.7.4",
    "org.apache.spark:spark-sql-kafka-0-10_2.12:3.5.3",
])


def path(zone, name):
    return "%s/%s/%s" % (ROOT, zone, name)


def spark_session(app="market-lake"):
    s = (SparkSession.builder.appName(app)
         .config("spark.jars.packages", PACKAGES).config("spark.jars.ivy", "/ivy")
         .config("spark.sql.extensions", "io.delta.sql.DeltaSparkSessionExtension")
         .config("spark.sql.catalog.spark_catalog", "org.apache.spark.sql.delta.catalog.DeltaCatalog")
         .config("spark.hadoop.fs.s3a.endpoint", os.environ.get("S3_ENDPOINT", "http://minio:9000"))
         .config("spark.hadoop.fs.s3a.access.key", os.environ["MINIO_ROOT_USER"])
         .config("spark.hadoop.fs.s3a.secret.key", os.environ["MINIO_ROOT_PASSWORD"])
         .config("spark.hadoop.fs.s3a.path.style.access", "true")
         .config("spark.hadoop.fs.s3a.connection.ssl.enabled", "false")
         .config("spark.hadoop.fs.s3a.impl", "org.apache.hadoop.fs.s3a.S3AFileSystem")
         .config("spark.sql.shuffle.partitions", "4")
         .config("spark.sql.session.timeZone", os.environ.get("TZ", "UTC"))
         .getOrCreate())
    s.sparkContext.setLogLevel("ERROR")
    return s


def read_delta(spark, zone, name):
    return spark.read.format("delta").load(path(zone, name))


def write_delta(df, zone, name, mode="overwrite", partition_by=None):
    w = df.write.format("delta").mode(mode).option("overwriteSchema", "true")
    if partition_by:
        w = w.partitionBy(partition_by)
    w.save(path(zone, name))


class Metrics:
    """Rows and seconds per dataset and stage: the pipeline's own performance indicators."""
    def __init__(self):
        self.rows = []

    def timed(self, stage, dataset, fn):
        t = time.time()
        df = fn()
        n = df.count() if df is not None else 0
        secs = time.time() - t
        self.rows.append((stage, dataset, n, float(round(secs, 2)), int(round(n / secs)) if secs > 0 else 0))
        print("  %-12s %-26s %9d rows %7.1fs" % (stage, dataset, n, secs), flush=True)
        return df
