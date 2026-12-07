-- 0.9: courses ("programmes"). 0.10: live sessions. 0.11: the dashboard and certificates.

CREATE TABLE programmes (
    id          TEXT PRIMARY KEY,
    title       TEXT NOT NULL,
    summary     TEXT NOT NULL DEFAULT '',
    pacing      TEXT NOT NULL DEFAULT 'open' CHECK (pacing IN ('open', 'drip', 'sequential')),
    drip_days   INTEGER NOT NULL DEFAULT 7,   -- drip: a module every so many days
    group_url   TEXT NOT NULL DEFAULT '',     -- its group in Groups
    published   INTEGER NOT NULL DEFAULT 0,
    certificate INTEGER NOT NULL DEFAULT 0,
    cert_line   TEXT NOT NULL DEFAULT '',     -- an extra line on it, such as hours or CPD points
    created_at  TEXT NOT NULL
);
CREATE TABLE modules (
    id           TEXT PRIMARY KEY,
    programme_id TEXT NOT NULL REFERENCES programmes (id) ON DELETE CASCADE,
    title        TEXT NOT NULL,
    position     INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX modules_by_programme ON modules (programme_id, position);
CREATE TABLE lessons (
    id        TEXT PRIMARY KEY,
    module_id TEXT NOT NULL REFERENCES modules (id) ON DELETE CASCADE,
    title     TEXT NOT NULL,
    required  INTEGER NOT NULL DEFAULT 1,
    preview   INTEGER NOT NULL DEFAULT 0,
    position  INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX lessons_by_module ON lessons (module_id, position);
CREATE TABLE steps (
    id        TEXT PRIMARY KEY,
    lesson_id TEXT NOT NULL REFERENCES lessons (id) ON DELETE CASCADE,
    kind      TEXT NOT NULL CHECK (kind IN ('video', 'read', 'pdf', 'session')),
    title     TEXT NOT NULL DEFAULT '',
    body      TEXT NOT NULL DEFAULT '',
    url       TEXT NOT NULL DEFAULT '',
    file_id   TEXT,
    series_id TEXT,
    position  INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX steps_by_lesson ON steps (lesson_id, position);
CREATE INDEX steps_by_file ON steps (file_id);

CREATE TABLE step_done (
    member_id TEXT NOT NULL REFERENCES members (id) ON DELETE CASCADE,
    step_id   TEXT NOT NULL REFERENCES steps (id) ON DELETE CASCADE,
    at        TEXT NOT NULL,
    PRIMARY KEY (member_id, step_id)
);
CREATE TABLE lesson_seen (
    member_id TEXT NOT NULL REFERENCES members (id) ON DELETE CASCADE,
    lesson_id TEXT NOT NULL REFERENCES lessons (id) ON DELETE CASCADE,
    at        TEXT NOT NULL,
    PRIMARY KEY (member_id, lesson_id)
);
CREATE TABLE questions (
    id         TEXT PRIMARY KEY,
    member_id  TEXT NOT NULL REFERENCES members (id) ON DELETE CASCADE,
    lesson_id  TEXT NOT NULL REFERENCES lessons (id) ON DELETE CASCADE,
    body       TEXT NOT NULL,
    answered   INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE series (
    id          TEXT PRIMARY KEY,
    title       TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    starts      TEXT NOT NULL,              -- the first one, as a local time: 2026-12-09T19:00
    timezone    TEXT NOT NULL,              -- where that time is
    minutes     INTEGER NOT NULL DEFAULT 60,
    repeats     TEXT NOT NULL DEFAULT 'none' CHECK (repeats IN ('none', 'weekly', 'fortnightly', 'monthly')),
    until       TEXT,                       -- the last day it can repeat on
    join_url    TEXT NOT NULL DEFAULT '',
    remind_day  INTEGER NOT NULL DEFAULT 1,
    remind_hour INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL
);
CREATE TABLE occurrences (
    id            TEXT PRIMARY KEY,
    series_id     TEXT NOT NULL REFERENCES series (id) ON DELETE CASCADE,
    slot          TEXT NOT NULL,            -- the local time the repeat gave it
    starts_at     TEXT NOT NULL,            -- UTC
    ends_at       TEXT NOT NULL,
    moved         INTEGER NOT NULL DEFAULT 0, -- its time was changed by hand
    join_url      TEXT NOT NULL DEFAULT '', -- '' means the series'
    cancelled     INTEGER NOT NULL DEFAULT 0,
    recording_url TEXT NOT NULL DEFAULT '', -- Vimeo
    UNIQUE (series_id, slot)
);
CREATE INDEX occurrences_by_time ON occurrences (starts_at);
CREATE TABLE reminders (
    occurrence_id TEXT NOT NULL REFERENCES occurrences (id) ON DELETE CASCADE,
    member_id     TEXT NOT NULL REFERENCES members (id) ON DELETE CASCADE,
    kind          TEXT NOT NULL,
    PRIMARY KEY (occurrence_id, member_id, kind)
);
CREATE TABLE attendance (
    occurrence_id TEXT NOT NULL REFERENCES occurrences (id) ON DELETE CASCADE,
    member_id     TEXT NOT NULL REFERENCES members (id) ON DELETE CASCADE,
    PRIMARY KEY (occurrence_id, member_id)
);
ALTER TABLE members ADD COLUMN calendar_token TEXT NOT NULL DEFAULT '';
CREATE INDEX members_by_calendar ON members (calendar_token) WHERE calendar_token != '';

CREATE TABLE announcements (
    id         TEXT PRIMARY KEY,
    title      TEXT NOT NULL,
    body       TEXT NOT NULL DEFAULT '',
    products   TEXT NOT NULL DEFAULT '[]',  -- JSON: for people with any of these; [] means everyone
    starts_at  TEXT NOT NULL,
    ends_at    TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE dismissals (
    member_id       TEXT NOT NULL REFERENCES members (id) ON DELETE CASCADE,
    announcement_id TEXT NOT NULL REFERENCES announcements (id) ON DELETE CASCADE,
    PRIMARY KEY (member_id, announcement_id)
);

CREATE TABLE certificates (
    id           TEXT PRIMARY KEY,          -- public: it's on the certificate
    member_id    TEXT NOT NULL REFERENCES members (id) ON DELETE CASCADE,
    programme_id TEXT,
    name         TEXT NOT NULL,
    course       TEXT NOT NULL,
    extra        TEXT NOT NULL DEFAULT '',
    issued_at    TEXT NOT NULL,
    renamed      INTEGER NOT NULL DEFAULT 0, -- the member has corrected their name
    revoked_at   TEXT,
    reason       TEXT NOT NULL DEFAULT '',
    UNIQUE (member_id, programme_id)
);
