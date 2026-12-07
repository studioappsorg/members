-- 0.12: things made for one member (reports). 0.13: telling other apps. 0.14: hosted Stripe.

ALTER TABLE files ADD COLUMN member_id TEXT;            -- made for one member: not in the list of files
ALTER TABLE products ADD COLUMN maker_url TEXT NOT NULL DEFAULT '';  -- asked to make one each time it's bought
ALTER TABLE orders ADD COLUMN ref TEXT NOT NULL DEFAULT '';          -- the seller's own reference, if the link had one

CREATE TABLE deliveries (
    id         TEXT PRIMARY KEY,
    order_ref  TEXT NOT NULL UNIQUE,
    member_id  TEXT NOT NULL REFERENCES members (id) ON DELETE CASCADE,
    product_id TEXT NOT NULL REFERENCES products (id),
    grant_id   TEXT NOT NULL,
    file_id    TEXT NOT NULL,
    title      TEXT NOT NULL,
    made_at    TEXT NOT NULL,             -- this copy; it's kept for so long after
    warned     INTEGER NOT NULL DEFAULT 0,
    gone_at    TEXT,                      -- the copy's been deleted
    asked_at   TEXT,                      -- they've asked for another
    created_at TEXT NOT NULL
);
CREATE INDEX deliveries_by_member ON deliveries (member_id);
CREATE INDEX deliveries_by_file ON deliveries (file_id);

CREATE TABLE webhooks (
    id         TEXT PRIMARY KEY,
    url        TEXT NOT NULL,
    events     TEXT NOT NULL,             -- JSON list; ["*"] for all
    secret     TEXT NOT NULL,
    active     INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE TABLE outgoing (
    id              TEXT PRIMARY KEY,
    webhook_id      TEXT REFERENCES webhooks (id) ON DELETE CASCADE,
    url             TEXT NOT NULL,
    secret          TEXT NOT NULL,
    event           TEXT NOT NULL,
    payload         TEXT NOT NULL,
    order_id        TEXT,                 -- a sale: the answer may carry its tax invoice
    status          TEXT NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting', 'sent', 'failed')),
    attempts        INTEGER NOT NULL DEFAULT 0,
    last_error      TEXT NOT NULL DEFAULT '',
    next_attempt_at TEXT NOT NULL,
    created_at      TEXT NOT NULL
);
CREATE INDEX outgoing_due ON outgoing (status, next_attempt_at);
