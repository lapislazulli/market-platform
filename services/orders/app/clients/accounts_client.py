"""Finds the e-mail of a customer account. The JWT only carries the account id, so Orders asks the Auth service."""
import time

from app.clients.resilient import ResilientClient
from app.security.tokens import service_token


class AccountsClient:
    def __init__(self, http: ResilientClient, ttl_seconds: int = 300):
        self._http, self._ttl, self._cache = http, ttl_seconds, {}

    def email(self, account_id: str) -> str | None:
        hit = self._cache.get(account_id)
        if hit and time.monotonic() - hit[1] < self._ttl:
            return hit[0]
        r = self._http.request("GET", f"/v1/auth/accounts/{account_id}", token=service_token("orders"))
        email = r.json()["email"].lower() if r.status_code == 200 else None
        if email:
            self._cache[account_id] = (email, time.monotonic())
        return email
