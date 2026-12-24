CREATE TABLE IF NOT EXISTS backup_workers (
 owner TEXT NOT NULL REFERENCES users(id), worker TEXT NOT NULL,
 digest TEXT NOT NULL UNIQUE, roots TEXT NOT NULL, expires INTEGER NOT NULL,
 PRIMARY KEY(owner,worker));
