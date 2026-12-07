-- Hosted: which account each connected Stripe account belongs to (Stripe reports them all to one place).
CREATE TABLE stripe_accounts (
    connected_id TEXT PRIMARY KEY,
    account_id   TEXT NOT NULL REFERENCES accounts (id) ON DELETE CASCADE
);
