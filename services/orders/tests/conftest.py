import os

os.environ.setdefault("JWT_SECRET", "test-secret-test-secret-test-secret")
os.environ.setdefault("DB_HOST", "localhost")
os.environ.setdefault("DB_NAME", "market")
os.environ.setdefault("DB_USER", "orders_svc")
os.environ.setdefault("DB_PASSWORD", "unused-in-unit-tests")
