"""Auth service — schema PostgreSQL `auth` (role auth_svc)."""
import logging
import os
from contextlib import asynccontextmanager

import bcrypt
import jwt
from fastapi import Depends, Header, HTTPException, Response
from pydantic import BaseModel, Field

from common.app import create_app
from common.db import connect
from common.security import (ACCESS_TTL, REFRESH_TTL, Claims, decode_token, get_claims,
                             make_token, require_roles)

log = logging.getLogger("auth")

ROLES = {
    "admin": "Platform owner: everything",
    "catalog_manager": "Catalog team: create/update products and prices",
    "analyst": "BI & marketing: read-only",
    "logistics": "Logistics: read orders, update stock and warehouses",
    "service_account": "Technical account for service-to-service calls (no UI login)",
    "customer": "Shop customer: reads the catalog, places orders, reads ONLY their own orders",
}
DEMO_USERS = {
    "admin@market.test": "admin",
    "catalog@market.test": "catalog_manager",
    "analyst@market.test": "analyst",
    "logistics@market.test": "logistics",
    "customer@market.test": "customer",
}


def hash_password(pw: str) -> str:
    return bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode()


def seed() -> None:
    demo_pw = os.environ.get("DEMO_PASSWORD")
    with connect() as conn:
        for name, desc in ROLES.items():
            conn.execute("INSERT INTO auth.roles (name, description) VALUES (%s, %s) "
                         "ON CONFLICT (name) DO NOTHING", (name, desc))
        if not demo_pw:
            return
        for email, role in DEMO_USERS.items():
            row = conn.execute("INSERT INTO auth.users (email, password_hash) VALUES (%s, %s) "
                               "ON CONFLICT (email) DO NOTHING RETURNING id",
                               (email, hash_password(demo_pw))).fetchone()
            if row:
                conn.execute("INSERT INTO auth.user_roles (user_id, role_id) "
                             "SELECT %s, id FROM auth.roles WHERE name = %s", (row["id"], role))
    log.info("auth seed done (roles + demo users)")


@asynccontextmanager
async def lifespan(_app):
    seed()
    yield


app = create_app("auth", "Market — Auth API", "JWT login and RBAC administration.", lifespan=lifespan)
app.state.checks["postgres"] = lambda: connect().close()


def user_roles(conn, user_id: int) -> list[str]:
    rows = conn.execute("SELECT r.name FROM auth.user_roles ur JOIN auth.roles r ON r.id = ur.role_id "
                        "WHERE ur.user_id = %s ORDER BY r.name", (user_id,)).fetchall()
    return [r["name"] for r in rows]


def account_id(sub: str) -> int:
    """The token subject is the account id (no e-mail in the token: it can be read by anyone who holds it)."""
    if not sub.isdigit():
        raise HTTPException(401, "Invalid token subject")
    return int(sub)


def audit(conn, email: str | None, action: str, outcome: int) -> None:
    conn.execute("INSERT INTO auth.access_log (email, action, outcome) VALUES (%s, %s, %s)",
                 (email, action, outcome))


class LoginIn(BaseModel):
    email: str
    password: str


class RegisterIn(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$", max_length=120)
    password: str = Field(min_length=8, max_length=72)


class RefreshIn(BaseModel):
    refresh_token: str


class UserIn(BaseModel):
    email: str = Field(min_length=5, max_length=120)
    password: str = Field(min_length=8, max_length=72)
    roles: list[str] = Field(min_length=1)


class RoleAssignIn(BaseModel):
    email: str
    role: str


@app.post("/v1/auth/login", tags=["auth"])
def login(body: LoginIn):
    with connect() as conn:
        user = conn.execute("SELECT id, email, password_hash, is_active FROM auth.users WHERE lower(email) = lower(%s)",
                            (body.email,)).fetchone()
        ok = bool(user and user["is_active"] and
                  bcrypt.checkpw(body.password.encode(), user["password_hash"].encode()))
        audit(conn, body.email, "POST /v1/auth/login", 200 if ok else 401)
        if not ok:
            log.warning("401 user=%s action=login reason=bad_credentials", body.email)
            raise HTTPException(401, "Invalid email or password")
        roles = user_roles(conn, user["id"])
    sub_ = str(user["id"])
    return {"access_token": make_token(sub_, roles), "token_type": "bearer", "expires_in": ACCESS_TTL,
            "refresh_token": make_token(sub_, roles, ttl=REFRESH_TTL, typ="refresh"), "roles": roles}


@app.post("/v1/auth/register", status_code=201, tags=["auth"])
def register(body: RegisterIn):
    """Public sign-up for shop customers. The ONLY role obtainable this way is `customer`:
    staff accounts are created by an admin (POST /v1/admin/users)."""
    email = body.email.strip().lower()
    with connect() as conn:
        row = conn.execute("INSERT INTO auth.users (email, password_hash) VALUES (%s, %s) "
                           "ON CONFLICT (email) DO NOTHING RETURNING id", (email, hash_password(body.password))).fetchone()
        if not row:
            raise HTTPException(409, "An account with this email already exists")
        conn.execute("INSERT INTO auth.user_roles (user_id, role_id) SELECT %s, id FROM auth.roles WHERE name = 'customer'",
                     (row["id"],))
        audit(conn, email, "POST /v1/auth/register", 201)
    return {"email": email, "roles": ["customer"]}


@app.post("/v1/auth/refresh", tags=["auth"])
def refresh(body: RefreshIn):
    try:
        claims = decode_token(body.refresh_token, typ="refresh")
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid or expired refresh token")
    with connect() as conn:  # roles are re-read: a revoked role disappears at the next refresh
        roles = user_roles(conn, account_id(claims.sub))
    return {"access_token": make_token(claims.sub, roles), "token_type": "bearer", "expires_in": ACCESS_TTL}


@app.get("/v1/auth/verify", tags=["auth"], include_in_schema=False)
def verify(response: Response, claims: Claims = Depends(get_claims)):
    """Called by the gateway for every protected request."""
    response.headers["X-User"] = claims.sub
    response.headers["X-Roles"] = ",".join(claims.roles)
    return {"ok": True}


@app.get("/v1/auth/me", tags=["auth"])
def me(claims: Claims = Depends(get_claims)):
    return {"sub": claims.sub, "roles": claims.roles}


@app.get("/v1/auth/accounts/{account_id}", tags=["auth"])
def get_account(account_id: int, claims: Claims = Depends(require_roles("admin", "service_account"))):
    """Internal: lets a service find the e-mail behind a token subject."""
    with connect() as conn:
        row = conn.execute("SELECT id, email FROM auth.users WHERE id = %s", (account_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Unknown account")
        return {"id": row["id"], "email": row["email"], "roles": user_roles(conn, row["id"])}


@app.get("/v1/admin/users", tags=["admin"])
def list_users(claims: Claims = Depends(require_roles("admin"))):
    with connect() as conn:
        rows = conn.execute("SELECT u.email, u.is_active, u.created_at, "
                            "COALESCE(array_agg(r.name) FILTER (WHERE r.name IS NOT NULL), '{}') AS roles "
                            "FROM auth.users u LEFT JOIN auth.user_roles ur ON ur.user_id = u.id "
                            "LEFT JOIN auth.roles r ON r.id = ur.role_id GROUP BY u.id ORDER BY u.id").fetchall()
    return rows


@app.post("/v1/admin/users", status_code=201, tags=["admin"])
def create_user(body: UserIn, claims: Claims = Depends(require_roles("admin"))):
    unknown = [r for r in body.roles if r not in ROLES]
    if unknown:
        raise HTTPException(422, f"Unknown roles: {unknown}")
    with connect() as conn:
        row = conn.execute("INSERT INTO auth.users (email, password_hash) VALUES (%s, %s) "
                           "ON CONFLICT (email) DO NOTHING RETURNING id",
                           (body.email, hash_password(body.password))).fetchone()
        if not row:
            raise HTTPException(409, "User already exists")
        for role in body.roles:
            conn.execute("INSERT INTO auth.user_roles (user_id, role_id) SELECT %s, id FROM auth.roles "
                         "WHERE name = %s", (row["id"], role))
    log.info("user %s created by %s with roles %s", body.email, claims.sub, body.roles)
    return {"email": body.email, "roles": body.roles}


@app.post("/v1/admin/roles", status_code=201, tags=["admin"])
def assign_role(body: RoleAssignIn, claims: Claims = Depends(require_roles("admin"))):
    if body.role not in ROLES:
        raise HTTPException(422, f"Unknown role: {body.role}")
    with connect() as conn:
        res = conn.execute("INSERT INTO auth.user_roles (user_id, role_id) "
                           "SELECT u.id, r.id FROM auth.users u, auth.roles r "
                           "WHERE u.email = %s AND r.name = %s ON CONFLICT DO NOTHING RETURNING user_id",
                           (body.email, body.role)).fetchone()
    log.info("role %s assigned to %s by %s", body.role, body.email, claims.sub)
    return {"email": body.email, "role": body.role, "assigned": bool(res)}
