-- auth service: users, roles, user_roles. Passwords are stored as bcrypt hashes.
CREATE SCHEMA IF NOT EXISTS auth AUTHORIZATION auth_svc;
SET search_path TO auth;

CREATE TABLE roles (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE
                CHECK (name IN ('admin','catalog_manager','analyst','logistics','service_account')),
    description TEXT
);

CREATE TABLE users (
    id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email         TEXT        NOT NULL UNIQUE,
    password_hash TEXT        NOT NULL,
    is_active     BOOLEAN     NOT NULL DEFAULT true,
    created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE user_roles (
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    role_id BIGINT NOT NULL REFERENCES roles(id) ON DELETE CASCADE,
    PRIMARY KEY (user_id, role_id)
);

-- login attempts and refusals
CREATE TABLE access_log (
    id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    email      TEXT,
    action     TEXT    NOT NULL,
    outcome    SMALLINT NOT NULL CHECK (outcome IN (200,201,401,403))
);

CREATE INDEX idx_user_roles_role ON user_roles (role_id);
CREATE INDEX idx_access_log_at   ON access_log (at DESC);

GRANT USAGE ON SCHEMA auth TO auth_svc;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA auth TO auth_svc;
ALTER DEFAULT PRIVILEGES IN SCHEMA auth GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO auth_svc;
