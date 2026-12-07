-- 0.1: products and prices, members, and their access ("grants").

CREATE TABLE settings (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,          -- JSON
    updated_at TEXT NOT NULL
);

CREATE TABLE idempotency_keys (
    api_key_id  TEXT NOT NULL,
    key         TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    status_code INTEGER NOT NULL,
    body        TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    PRIMARY KEY (api_key_id, key)
);

-- Who on the staff did what, and when.
CREATE TABLE audit_log (
    id          TEXT PRIMARY KEY,
    entity      TEXT NOT NULL,
    entity_id   TEXT NOT NULL,
    action      TEXT NOT NULL,
    changes     TEXT NOT NULL DEFAULT '{}',
    user_id     TEXT,
    user_name   TEXT NOT NULL DEFAULT '',
    at          TEXT NOT NULL
);
CREATE INDEX audit_by_entity ON audit_log (entity, entity_id, at);
CREATE INDEX audit_by_time ON audit_log (at);

CREATE TABLE products (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    slug        TEXT NOT NULL UNIQUE,
    type        TEXT NOT NULL CHECK (type IN ('membership', 'digital', 'bundle')),
    summary     TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',   -- Markdown
    image_url   TEXT NOT NULL DEFAULT '',
    status      TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'live', 'archived')),
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE prices (
    id           TEXT PRIMARY KEY,
    product_id   TEXT NOT NULL REFERENCES products (id) ON DELETE CASCADE,
    kind         TEXT NOT NULL CHECK (kind IN ('free', 'one_off', 'recurring', 'plan')),
    label        TEXT NOT NULL DEFAULT '',
    amount       INTEGER NOT NULL DEFAULT 0,  -- in cents; for a plan, each payment
    currency     TEXT NOT NULL DEFAULT 'AUD',
    access_days  INTEGER,                     -- free and one-off: NULL means for good
    interval     TEXT CHECK (interval IN ('month', 'year')),
    trial_days   INTEGER NOT NULL DEFAULT 0,
    payments     INTEGER,                     -- plan: how many payments
    active       INTEGER NOT NULL DEFAULT 1,
    position     INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL
);
CREATE INDEX prices_by_product ON prices (product_id);

-- Customers. Never staff, and never known to StudioHub.
CREATE TABLE members (
    id            TEXT PRIMARY KEY,
    email         TEXT NOT NULL UNIQUE,    -- lower case
    name          TEXT NOT NULL DEFAULT '',
    timezone      TEXT NOT NULL DEFAULT '', -- found by their browser; '' means the business's
    source        TEXT NOT NULL DEFAULT 'manual',
    notes         TEXT NOT NULL DEFAULT '',
    created_at    TEXT NOT NULL,
    last_seen_at  TEXT
);

-- Every right a member has. Access is any grant that's enabled, not removed, started and not past.
CREATE TABLE grants (
    id          TEXT PRIMARY KEY,
    member_id   TEXT NOT NULL REFERENCES members (id) ON DELETE CASCADE,
    product_id  TEXT NOT NULL REFERENCES products (id),
    source      TEXT NOT NULL CHECK (source IN ('manual', 'free', 'stripe', 'included', 'import', 'delivery')),
    starts_at   TEXT NOT NULL,
    ends_at     TEXT,                       -- NULL: for good
    enabled     INTEGER NOT NULL DEFAULT 1, -- staff can switch it off and on
    removed_at  TEXT,                       -- taken away (refund, or by staff); kept for the history
    parent_id   TEXT REFERENCES grants (id) ON DELETE SET NULL,  -- included with this one
    order_id    TEXT,
    note        TEXT NOT NULL DEFAULT '',
    end_noted   INTEGER NOT NULL DEFAULT 0, -- its ending is in the history
    created_at  TEXT NOT NULL
);
CREATE INDEX grants_by_member ON grants (member_id, product_id);
CREATE INDEX grants_by_product ON grants (product_id);

CREATE TABLE grant_events (
    id          TEXT PRIMARY KEY,
    grant_id    TEXT,
    member_id   TEXT NOT NULL REFERENCES members (id) ON DELETE CASCADE,
    product_id  TEXT NOT NULL REFERENCES products (id),
    action      TEXT NOT NULL,
    detail      TEXT NOT NULL DEFAULT '',
    by_name     TEXT NOT NULL DEFAULT '',
    at          TEXT NOT NULL
);
CREATE INDEX grant_events_by_member ON grant_events (member_id, at);

-- Business settings shared with StudioHub (studioapps.settings' tables), and its events and actions.
CREATE TABLE shared_settings (
    section    TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    source     TEXT NOT NULL DEFAULT 'app' CHECK (source IN ('app', 'hub')),
    updated_at TEXT NOT NULL
);
CREATE TABLE shared_settings_state (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE hub_events (
    id              TEXT PRIMARY KEY,
    type            TEXT NOT NULL,
    occurred_at     TEXT NOT NULL,
    data            TEXT NOT NULL,
    link            TEXT NOT NULL DEFAULT '',
    caused_by       TEXT,
    automation      TEXT,
    attempts        INTEGER NOT NULL DEFAULT 0,
    next_attempt_at TEXT NOT NULL
);
CREATE TABLE hub_actions (
    key         TEXT PRIMARY KEY,
    action      TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    reply       TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
CREATE INDEX hub_actions_by_age ON hub_actions (created_at);
