CREATE TABLE records (
    user_id TEXT NOT NULL, kind TEXT NOT NULL, project_id TEXT NOT NULL,
    id TEXT NOT NULL, data TEXT NOT NULL, revision INTEGER NOT NULL CHECK(revision > 0),
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    PRIMARY KEY(user_id,kind,project_id,id)
);
CREATE INDEX records_page ON records(user_id,kind,project_id,created_at,id);
CREATE TABLE revisions (
    user_id TEXT NOT NULL, kind TEXT NOT NULL, project_id TEXT NOT NULL, id TEXT NOT NULL,
    revision INTEGER NOT NULL, data TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    PRIMARY KEY(user_id,kind,project_id,id,revision)
);
CREATE TABLE receipts (
    user_id TEXT NOT NULL, request_key TEXT NOT NULL, fingerprint TEXT NOT NULL,
    kind TEXT NOT NULL, project_id TEXT NOT NULL, item_id TEXT NOT NULL,
    response TEXT, created_at TEXT NOT NULL, PRIMARY KEY(user_id,request_key)
);
CREATE INDEX receipts_entity ON receipts(user_id,kind,project_id,item_id);
CREATE TABLE uploads (
    user_id TEXT NOT NULL, kind TEXT NOT NULL, project_id TEXT NOT NULL, id TEXT NOT NULL,
    metadata TEXT NOT NULL, byte_offset INTEGER NOT NULL, updated_at TEXT NOT NULL,
    PRIMARY KEY(user_id,kind,project_id,id)
);
CREATE TABLE pending_unlinks (
    user_id TEXT NOT NULL, project_id TEXT NOT NULL, id TEXT NOT NULL,
    PRIMARY KEY(user_id,project_id,id)
);
