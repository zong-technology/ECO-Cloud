-- Keep consumed digests until the original login expires, even after access TTL cleanup.
CREATE TABLE IF NOT EXISTS refresh_tokens (
    digest TEXT PRIMARY KEY,
    family TEXT NOT NULL,
    user_id TEXT NOT NULL REFERENCES users(id),
    access_digest TEXT NOT NULL UNIQUE,
    expires INTEGER NOT NULL,
    used INTEGER NOT NULL DEFAULT 0 CHECK (used IN (0,1))
);
CREATE UNIQUE INDEX IF NOT EXISTS refresh_current ON refresh_tokens(family) WHERE used=0;
CREATE INDEX IF NOT EXISTS refresh_family ON refresh_tokens(family);
CREATE INDEX IF NOT EXISTS refresh_expiry ON refresh_tokens(expires);
CREATE INDEX IF NOT EXISTS refresh_user ON refresh_tokens(user_id);
