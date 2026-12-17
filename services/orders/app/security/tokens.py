"""JWT creation / verification (HS256). The secret comes from JWT_SECRET (.env)."""
import os
import time
from dataclasses import dataclass

import jwt

ALGO = "HS256"


@dataclass
class Claims:
    sub: str
    roles: list[str]


def _secret() -> str:
    return os.environ["JWT_SECRET"]


def make_token(sub: str, roles: list[str], ttl: int = 900, typ: str = "access") -> str:
    now = int(time.time())
    payload = {"sub": sub, "roles": roles, "typ": typ, "iat": now, "exp": now + ttl}
    return jwt.encode(payload, _secret(), algorithm=ALGO)


def decode_token(token: str, typ: str = "access") -> Claims:
    """Raises jwt.PyJWTError if the signature is wrong or the token is expired."""
    data = jwt.decode(token, _secret(), algorithms=[ALGO], options={"require": ["exp", "sub"]})
    if data.get("typ") != typ:
        raise jwt.InvalidTokenError("wrong token type")
    return Claims(sub=data["sub"], roles=list(data.get("roles", [])))


def service_token(service_name: str) -> str:
    """Short-lived token with the limited role `service_account`, for service-to-service calls."""
    return make_token(f"svc:{service_name}", ["service_account"], ttl=300)
