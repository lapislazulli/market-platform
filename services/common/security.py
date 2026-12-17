"""JWT authentication + role-based authorization (RBAC)."""
import logging
import os
import time
from dataclasses import dataclass

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

log = logging.getLogger("security")
ALGO = "HS256"
ACCESS_TTL = int(os.environ.get("JWT_ACCESS_TTL_MINUTES", "15")) * 60
REFRESH_TTL = int(os.environ.get("JWT_REFRESH_TTL_DAYS", "7")) * 86400


@dataclass
class Claims:
    sub: str
    roles: list[str]


def _secret() -> str:
    return os.environ["JWT_SECRET"]


def make_token(sub: str, roles: list[str], ttl: int = ACCESS_TTL, typ: str = "access") -> str:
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
    """Short-lived token with the limited role `service_account`, used for
    service-to-service calls (e.g. Orders -> Stock)."""
    return make_token(f"svc:{service_name}", ["service_account"], ttl=300)


def claims_from_header(authorization: str | None, action: str = "?") -> Claims:
    if not authorization or not authorization.lower().startswith("bearer "):
        log.warning("401 user=anonymous action=%s reason=missing_token", action)
        raise HTTPException(401, "Missing bearer token", headers={"WWW-Authenticate": "Bearer"})
    try:
        return decode_token(authorization.split(" ", 1)[1].strip())
    except jwt.PyJWTError as exc:
        log.warning("401 user=unknown action=%s reason=%s", action, exc)
        raise HTTPException(401, "Invalid or expired token", headers={"WWW-Authenticate": "Bearer"})


# Declares the `bearerAuth` security scheme in every OpenAPI contract (adds the "Authorize" button in Swagger UI).
bearer_scheme = HTTPBearer(auto_error=False, bearerFormat="JWT",
                           description="JWT obtained with POST /v1/auth/login (field access_token)")


def get_claims(request: Request,
               creds: HTTPAuthorizationCredentials | None = Depends(bearer_scheme)) -> Claims:
    header = f"Bearer {creds.credentials}" if creds else None
    return claims_from_header(header, f"{request.method} {request.url.path}")


def check_roles(claims: Claims, allowed: tuple[str, ...], action: str) -> None:
    if not set(claims.roles) & set(allowed):
        log.warning("403 user=%s roles=%s action=%s allowed=%s", claims.sub, claims.roles, action, allowed)
        raise HTTPException(403, f"Role not allowed (need one of: {', '.join(allowed)})")


def require_roles(*allowed: str):
    """FastAPI dependency: `claims = Depends(require_roles("admin", "analyst"))`.
    Reusable everywhere — no copy-pasted `if role == ...` in handlers."""

    def dependency(request: Request, claims: Claims = Depends(get_claims)) -> Claims:
        check_roles(claims, allowed, f"{request.method} {request.url.path}")
        return claims

    return dependency
