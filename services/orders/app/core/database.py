"""PostgreSQL access. The service logs in with its own role (DB_USER=orders_svc), which only sees the orders schema."""
import os

from psycopg.conninfo import make_conninfo
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

_pool = None


def pool() -> ConnectionPool:
    global _pool
    if _pool is None:
        conninfo = make_conninfo(host=os.environ["DB_HOST"], port=os.environ.get("DB_PORT", "5432"), dbname=os.environ["DB_NAME"],
                                 user=os.environ["DB_USER"], password=os.environ["DB_PASSWORD"], connect_timeout=3)
        _pool = ConnectionPool(conninfo, min_size=2, max_size=int(os.environ.get("DB_POOL_MAX", "20")),
                               kwargs={"row_factory": dict_row}, open=True)
    return _pool


def connect():
    """`with connect() as conn:` takes a connection from the pool, commits on success, rolls back on error."""
    return pool().connection()


def ping() -> None:
    with connect() as conn:
        conn.execute("SELECT 1")
