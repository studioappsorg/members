-- 0.4: PayPal, for paying once.

ALTER TABLE orders ADD COLUMN provider TEXT NOT NULL DEFAULT 'stripe';  -- who took the money: stripe or paypal

-- Someone sent to PayPal to pay, from then until it's paid.
CREATE TABLE paypal_sales (
    id         TEXT PRIMARY KEY,          -- ours, and unguessable: it's in the address they come back to
    paypal_id  TEXT NOT NULL DEFAULT '',  -- PayPal's order
    price_id   TEXT NOT NULL,
    member_id  TEXT,                      -- if they were signed in
    ref        TEXT NOT NULL DEFAULT '',
    amount     INTEGER NOT NULL,
    currency   TEXT NOT NULL,
    status     TEXT NOT NULL DEFAULT 'started'
               CHECK (status IN ('started', 'pending', 'paid', 'failed')),  -- pending: PayPal's still checking it
    order_id   TEXT,
    created_at TEXT NOT NULL
);
CREATE INDEX paypal_sales_by_paypal_id ON paypal_sales (paypal_id);
CREATE INDEX paypal_sales_by_status ON paypal_sales (status, created_at);
