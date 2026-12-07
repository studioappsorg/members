-- 0.2: members signing in, and the email queue (studioapps.mail's table).

CREATE TABLE member_codes (
    id         INTEGER PRIMARY KEY,
    member_id  TEXT NOT NULL REFERENCES members (id) ON DELETE CASCADE,
    code_hash  TEXT NOT NULL,
    attempts   INTEGER NOT NULL DEFAULT 0,
    expires_at TEXT NOT NULL
);
CREATE TABLE member_links (
    token_hash TEXT PRIMARY KEY,
    member_id  TEXT NOT NULL REFERENCES members (id) ON DELETE CASCADE,
    kind       TEXT NOT NULL DEFAULT 'signin' CHECK (kind IN ('signin', 'view')),
    by_name    TEXT NOT NULL DEFAULT '',      -- view: who on the staff
    expires_at TEXT NOT NULL
);
CREATE TABLE member_sessions (
    token_hash TEXT PRIMARY KEY,
    member_id  TEXT NOT NULL REFERENCES members (id) ON DELETE CASCADE,
    csrf       TEXT NOT NULL,
    viewer     TEXT NOT NULL DEFAULT '',      -- a staff member looking, read-only
    expires_at TEXT NOT NULL
);
CREATE INDEX member_sessions_by_member ON member_sessions (member_id);

CREATE TABLE throttle (key TEXT NOT NULL, at TEXT NOT NULL);
CREATE INDEX throttle_by_key ON throttle (key, at);

CREATE TABLE mail_queue (
    id              TEXT PRIMARY KEY,
    message         TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting', 'sent', 'failed')),
    attempts        INTEGER NOT NULL DEFAULT 0,
    next_attempt_at TEXT NOT NULL,
    last_error      TEXT NOT NULL DEFAULT '',
    created_at      TEXT NOT NULL,
    sent_at         TEXT
);
CREATE INDEX mail_queue_due ON mail_queue (status, next_attempt_at);
