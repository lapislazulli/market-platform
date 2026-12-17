"""PostgreSQL connection. This service logs in with ITS OWN SQL role (DB_USER=orders_svc),
which only has privileges on the `orders` schema."""
import os

import psycopg
from psycopg.rows import dict_row


def connect() -> psycopg.Connection:
    """Use as a context manager: commits on success, rolls back on error, always closes."""
    return psycopg.connect(
        host=os.environ["DB_HOST"],
        port=int(os.environ.get("DB_PORT", "5432")),
        dbname=os.environ["DB_NAME"],
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        row_factory=dict_row,
        connect_timeout=3,
    )
