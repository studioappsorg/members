-- 0.4: pages in collections, and what each product unlocks. 0.5: files.

CREATE TABLE collections (
    id         TEXT PRIMARY KEY,
    title      TEXT NOT NULL,
    summary    TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE items (
    id            TEXT PRIMARY KEY,
    collection_id TEXT NOT NULL REFERENCES collections (id) ON DELETE CASCADE,
    title         TEXT NOT NULL,
    body          TEXT NOT NULL DEFAULT '',   -- Markdown
    video_url     TEXT NOT NULL DEFAULT '',
    preview       INTEGER NOT NULL DEFAULT 0, -- anyone may read it
    status        TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'published')),
    position      INTEGER NOT NULL DEFAULT 0,
    updated_at    TEXT NOT NULL
);
CREATE INDEX items_by_collection ON items (collection_id, position);

-- What having a product opens.
CREATE TABLE unlocks (
    product_id TEXT NOT NULL REFERENCES products (id) ON DELETE CASCADE,
    kind       TEXT NOT NULL CHECK (kind IN ('collection', 'file', 'programme', 'series')),
    target_id  TEXT NOT NULL,
    position   INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (product_id, kind, target_id)
);
CREATE INDEX unlocks_by_target ON unlocks (kind, target_id);

ALTER TABLE products ADD COLUMN max_downloads INTEGER;  -- of each file; NULL: no limit
ALTER TABLE products ADD COLUMN download_days INTEGER;  -- after getting it; NULL: no limit

CREATE TABLE files (
    id          TEXT PRIMARY KEY,
    title       TEXT NOT NULL,
    public      INTEGER NOT NULL DEFAULT 0,  -- a picture in a page, which anyone may see
    version_id  TEXT,                        -- the current one; NULL until it's uploaded
    deleted_at  TEXT,
    created_at  TEXT NOT NULL
);
CREATE TABLE file_versions (
    id           TEXT PRIMARY KEY,
    file_id      TEXT NOT NULL REFERENCES files (id) ON DELETE CASCADE,
    filename     TEXT NOT NULL,
    content_type TEXT NOT NULL,
    size         INTEGER NOT NULL DEFAULT 0,
    storage      TEXT NOT NULL CHECK (storage IN ('local', 's3')),
    key          TEXT NOT NULL,
    ready        INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL
);
CREATE INDEX file_versions_by_file ON file_versions (file_id);

CREATE TABLE item_files (
    item_id TEXT NOT NULL REFERENCES items (id) ON DELETE CASCADE,
    file_id TEXT NOT NULL REFERENCES files (id) ON DELETE CASCADE,
    PRIMARY KEY (item_id, file_id)
);

CREATE TABLE downloads (
    id         INTEGER PRIMARY KEY,
    member_id  TEXT NOT NULL REFERENCES members (id) ON DELETE CASCADE,
    file_id    TEXT NOT NULL,
    version_id TEXT NOT NULL,
    at         TEXT NOT NULL
);
CREATE INDEX downloads_by_member ON downloads (member_id, file_id);
CREATE INDEX downloads_by_file ON downloads (file_id, at);
