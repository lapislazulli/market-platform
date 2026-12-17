"""Authentication (401) and role-based authorization (403). Every refusal is logged."""
import logging

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.security.tokens import Claims, decode_token

log = logging.getLogger("security")

# Declares the `bearerAuth` security scheme in the OpenAPI contract ("Authorize" button in Swagger UI).
bearer_scheme = HTTPBearer(auto_error=False, bearerFormat="JWT",
                           description="JWT obtained with POST /v1/auth/login (field access_token)")


def get_claims(request: Request, creds: HTTPAuthorizationCredentials | None = Depends(bearer_scheme)) -> Claims:
    """401 = not identified (token missing / invalid / expired)."""
    action = f"{request.method} {request.url.path}"
    if creds is None:
        log.warning("401 user=anonymous action=%s reason=missing_token", action)
        raise HTTPException(401, "Missing bearer token", headers={"WWW-Authenticate": "Bearer"})
    try:
        return decode_token(creds.credentials)
    except jwt.PyJWTError as exc:
        log.warning("401 user=unknown action=%s reason=%s", action, exc)
        raise HTTPException(401, "Invalid or expired token", headers={"WWW-Authenticate": "Bearer"})


def require_roles(*allowed: str):
    """Reusable dependency: `claims = Depends(require_roles("admin", "analyst"))`.
    403 = identified, but the role is not allowed for this action."""

    def dependency(request: Request, claims: Claims = Depends(get_claims)) -> Claims:
        if not set(claims.roles) & set(allowed):
            log.warning("403 user=%s roles=%s action=%s %s allowed=%s", claims.sub, claims.roles,
                        request.method, request.url.path, allowed)
            raise HTTPException(403, f"Role not allowed (need one of: {', '.join(allowed)})")
        return claims

    return dependency
