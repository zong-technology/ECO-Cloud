CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY, username TEXT UNIQUE NOT NULL COLLATE NOCASE,
    password TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN ('admin','member')),
    enabled INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS devices (
    id TEXT PRIMARY KEY, owner_id TEXT REFERENCES users(id), name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('device','node')), revoked INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL, last_seen TEXT, firmware TEXT
);
CREATE INDEX IF NOT EXISTS devices_owner ON devices(owner_id);
CREATE TABLE IF NOT EXISTS tokens (
    digest TEXT PRIMARY KEY, user_id TEXT REFERENCES users(id), device_id TEXT REFERENCES devices(id),
    expires INTEGER NOT NULL, CHECK ((user_id IS NULL) <> (device_id IS NULL))
);
CREATE INDEX IF NOT EXISTS tokens_expiry ON tokens(expires);
CREATE TABLE IF NOT EXISTS pairings (
    code TEXT PRIMARY KEY, device_id TEXT NOT NULL UNIQUE REFERENCES devices(id), expires INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS audit (
    seq INTEGER PRIMARY KEY, at TEXT NOT NULL, owner_id TEXT, action TEXT NOT NULL,
    target TEXT, request_id TEXT, status INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS audit_owner ON audit(owner_id,seq);
