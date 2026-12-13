-- 0.7: credits. A class pack gives "10 classes", a membership "8 classes" each month, an unlimited
-- membership as many as they like. Members keeps them; Bookings asks for one to book.

ALTER TABLE products ADD COLUMN credits INTEGER;                          -- how many each purchase (or each paid period) gives; NULL: none
ALTER TABLE products ADD COLUMN credit_kind TEXT NOT NULL DEFAULT 'class'; -- what they're for
ALTER TABLE products ADD COLUMN credits_unlimited INTEGER NOT NULL DEFAULT 0;

-- A batch of credits: from a purchase, a paid period of a membership, or staff.
CREATE TABLE credit_batches (
    id          TEXT PRIMARY KEY,
    member_id   TEXT NOT NULL REFERENCES members (id) ON DELETE CASCADE,
    kind        TEXT NOT NULL,
    total       INTEGER,                   -- NULL: unlimited
    product_id  TEXT REFERENCES products (id),
    grant_id    TEXT REFERENCES grants (id) ON DELETE SET NULL,
    source      TEXT NOT NULL CHECK (source IN ('product', 'renewal', 'staff')),
    starts_at   TEXT NOT NULL,
    expires_at  TEXT,                      -- NULL: never
    removed_at  TEXT,                      -- the purchase was refunded or taken away
    note        TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL
);
CREATE INDEX credit_batches_by_member ON credit_batches (member_id, kind);
CREATE INDEX credit_batches_by_grant ON credit_batches (grant_id);

-- Every change, so a member can always see why they have what they have.
-- held: -1 against a booking (ref); used: the held one is spent (0); returned: +1 back;
-- restored: +1 for a used one staff gave back; given / taken: staff adding or removing some.
CREATE TABLE credit_moves (
    id          TEXT PRIMARY KEY,
    batch_id    TEXT NOT NULL REFERENCES credit_batches (id) ON DELETE CASCADE,
    member_id   TEXT NOT NULL REFERENCES members (id) ON DELETE CASCADE,
    action      TEXT NOT NULL CHECK (action IN ('held', 'used', 'returned', 'restored', 'given', 'taken')),
    change      INTEGER NOT NULL,
    ref         TEXT NOT NULL DEFAULT '',   -- the booking, as the app that asked names it
    detail      TEXT NOT NULL DEFAULT '',   -- e.g. "Vinyasa, Thu 18 Dec 5:30 pm"
    note        TEXT NOT NULL DEFAULT '',
    by_name     TEXT NOT NULL DEFAULT '',
    at          TEXT NOT NULL
);
CREATE INDEX credit_moves_by_batch ON credit_moves (batch_id);
CREATE INDEX credit_moves_by_ref ON credit_moves (ref);
CREATE INDEX credit_moves_by_member ON credit_moves (member_id, at);
