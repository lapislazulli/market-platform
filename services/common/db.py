"""PostgreSQL access. Each service connects with ITS OWN SQL role (DB_USER),
which only has privileges on its own schema (see volet1-storage/postgres/init)."""
import os

import psycopg
from psycopg.rows import dict_row


def connect() -> psycopg.Connection:
    """Open a connection. Use as a context manager: commits on success,
    rolls back on exception, always closes."""
    return psycopg.connect(
        host=os.environ["DB_HOST"],
        port=int(os.environ.get("DB_PORT", "5432")),
        dbname=os.environ["DB_NAME"],
        user=os.environ["DB_USER"],
        password=os.environ["DB_PASSWORD"],
        row_factory=dict_row,
        connect_timeout=3,
    )
