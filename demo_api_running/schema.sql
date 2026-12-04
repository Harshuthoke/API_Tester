-- Run this ONCE in pgAdmin: select the payments_demo database -> Query Tool -> paste -> Run (F5)

CREATE TABLE IF NOT EXISTS users (
    id            SERIAL PRIMARY KEY,
    email         VARCHAR(150) NOT NULL UNIQUE,
    full_name     VARCHAR(100) NOT NULL,
    password_hash TEXT         NOT NULL,
    status        INTEGER      NOT NULL DEFAULT 1,
    created_at    TIMESTAMP    NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS login_audit (
    id              SERIAL PRIMARY KEY,
    user_id         INTEGER REFERENCES users(id),   -- NULL when the email does not exist
    email_attempted VARCHAR(150) NOT NULL,
    success         BOOLEAN      NOT NULL,
    login_time      TIMESTAMP    NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS auth_tokens (
    token      TEXT PRIMARY KEY,
    user_id    INTEGER   NOT NULL REFERENCES users(id),
    created_at TIMESTAMP NOT NULL DEFAULT now()
);

-- Descriptions stored inside Postgres (an AI tool can read these later)
COMMENT ON TABLE  users        IS 'Registered users of the demo Payments app';
COMMENT ON COLUMN users.status IS '1 = active, 2 = locked, 3 = deleted';
COMMENT ON COLUMN users.password_hash IS 'bcrypt hash, never the plain password';
COMMENT ON TABLE  login_audit  IS 'One row per login attempt, successful or failed';
COMMENT ON COLUMN login_audit.success IS 'true = login succeeded, false = rejected';
COMMENT ON TABLE  auth_tokens  IS 'Bearer tokens issued on successful login';

-- OPTIONAL (for the later AI testing tool): a read-only database user.
-- Uncomment, change the password, and run.
-- CREATE USER tester_ro WITH PASSWORD 'change_me';
-- GRANT CONNECT ON DATABASE payments_demo TO tester_ro;
-- GRANT USAGE ON SCHEMA public TO tester_ro;
-- GRANT SELECT ON ALL TABLES IN SCHEMA public TO tester_ro;