"""Shared helpers for the data loaders: talk to the platform ONLY through the API gateway (never directly to the
databases), exactly like any other client. Python 3.9+, standard library only."""
import json
import os
import time
import urllib.error
import urllib.request

GATEWAY = os.environ.get("GATEWAY", "http://localhost:8000")
UA = "MarketStudentProject/1.0 (anonymous@example.com)"


def read_env(key, default=None):
    """Value from the environment, else from the project's .env file."""
    if key in os.environ:
        return os.environ[key]
    path = os.path.join(os.path.dirname(__file__), "..", ".env")
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            if line.startswith(key + "="):
                return line.split("=", 1)[1].strip()
    return default


def http(method, url, body=None, headers=None, retries=4):
    data = json.dumps(body).encode() if body is not None else None
    hdrs = {"User-Agent": UA, "Content-Type": "application/json", **(headers or {})}
    for attempt in range(retries):
        req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                raw = r.read().decode()
                return r.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as e:
            raw = e.read().decode()
            if e.code == 429 and attempt < retries - 1:   # rate limited: back off and retry
                time.sleep(1.5 * (attempt + 1))
                continue
            try:
                return e.code, json.loads(raw)
            except ValueError:
                return e.code, {"detail": raw[:200]}
        except urllib.error.URLError as e:
            if attempt == retries - 1:
                raise SystemExit("Cannot reach %s (%s). Is the stack running? (make up)" % (url, e.reason))
            time.sleep(2)


class Api:
    """Authenticated client for the gateway. Re-logs in before the 15-minute token expires."""

    def __init__(self, email="admin@market.test"):
        self.email, self.password, self._token, self._at = email, read_env("DEMO_PASSWORD"), None, 0
        if not self.password:
            raise SystemExit("DEMO_PASSWORD not found (.env)")

    def token(self):
        if self._token is None or time.time() - self._at > 600:
            status, body = http("POST", GATEWAY + "/v1/auth/login", {"email": self.email, "password": self.password})
            if status != 200:
                raise SystemExit("Login failed (%s): %s" % (status, body))
            self._token, self._at = body["access_token"], time.time()
        return self._token

    def call(self, method, path, body=None):
        return http(method, GATEWAY + path, body, {"Authorization": "Bearer " + self.token()})

    def graphql(self, query, variables=None):
        status, body = self.call("POST", "/v1/graphql", {"query": query, "variables": variables or {}})
        return status, body
