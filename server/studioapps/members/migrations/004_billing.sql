-- 0.6: buying once. 0.7: subscriptions and payment plans. 0.8: promotional packs.

ALTER TABLE members ADD COLUMN stripe_customer TEXT NOT NULL DEFAULT '';
ALTER TABLE grants ADD COLUMN removed_by TEXT NOT NULL DEFAULT '';  -- refund, dispute or staff

CREATE TABLE orders (
    id              TEXT PRIMARY KEY,
    member_id       TEXT NOT NULL REFERENCES members (id) ON DELETE CASCADE,
    product_id      TEXT NOT NULL REFERENCES products (id),
    price_id        TEXT NOT NULL,
    subscription_id TEXT,
    amount          INTEGER NOT NULL,
    currency        TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'paid' CHECK (status IN ('paid', 'refunded', 'part_refunded', 'disputed')),
    refunded        INTEGER NOT NULL DEFAULT 0,
    keep_included   INTEGER NOT NULL DEFAULT 0,  -- a refund leaves the bonus with them
    stripe_ref      TEXT NOT NULL UNIQUE,        -- the Checkout session, or the invoice
    payment_intent  TEXT NOT NULL DEFAULT '',
    invoice_url     TEXT NOT NULL DEFAULT '',    -- a tax invoice, from the accounting app
    created_at      TEXT NOT NULL
);
CREATE INDEX orders_by_member ON orders (member_id, created_at);
CREATE INDEX orders_by_time ON orders (created_at);
CREATE INDEX orders_by_payment ON orders (payment_intent);

CREATE TABLE subscriptions (
    id             TEXT PRIMARY KEY,
    stripe_id      TEXT NOT NULL UNIQUE,
    member_id      TEXT NOT NULL REFERENCES members (id) ON DELETE CASCADE,
    product_id     TEXT NOT NULL REFERENCES products (id),
    price_id       TEXT NOT NULL,
    grant_id       TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'active'
                   CHECK (status IN ('active', 'problem', 'ending', 'cancelled', 'completed')),
    paid_until     TEXT NOT NULL,
    payments       INTEGER NOT NULL DEFAULT 0,   -- made so far
    of_payments    INTEGER,                      -- a plan: how many there are
    must_cancel    INTEGER NOT NULL DEFAULT 0,   -- Stripe still has to be told to stop charging
    capped         INTEGER NOT NULL DEFAULT 0,   -- a plan: Stripe knows when it ends
    created_at     TEXT NOT NULL
);
CREATE INDEX subscriptions_by_member ON subscriptions (member_id, product_id);

CREATE TABLE stripe_events (id TEXT PRIMARY KEY, at TEXT NOT NULL);

-- "Buy A, also get B."
CREATE TABLE includes (
    product_id  TEXT NOT NULL REFERENCES products (id) ON DELETE CASCADE,
    included_id TEXT NOT NULL REFERENCES products (id) ON DELETE CASCADE,
    days        INTEGER,           -- how long they get it; NULL days and months: for good
    months      INTEGER,
    from_date   TEXT,              -- only for purchases between these dates
    to_date     TEXT,
    PRIMARY KEY (product_id, included_id)
);
