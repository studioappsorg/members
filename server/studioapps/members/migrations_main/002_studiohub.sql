-- Behind StudioHub (C2): people and accounts as the hub knows them.
--
-- A hub account is an account here with the hub's id (acc_...) and its username, which names
-- its folder (<data>/<username>/members/). A hub person is a login here with the hub's id,
-- one per hub account they belong to; they never have a password here. The same email can
-- belong to people in two hub accounts, so emails are only unique among the install's own
-- logins. The table is rebuilt for that (foreign keys are off while migrations run).

CREATE TABLE users_new (
    id              TEXT PRIMARY KEY,
    email           TEXT NOT NULL,         -- normalised to lower case
    name            TEXT NOT NULL DEFAULT '',
    password_hash   TEXT NOT NULL,         -- scrypt$<n>$<r>$<p>$<salt>$<hash>, or !studiohub
    is_admin        INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL,
    last_login_at   TEXT,
    last_account_id TEXT,
    hub_user_id     TEXT,
    active          INTEGER NOT NULL DEFAULT 1
);

INSERT INTO users_new (id, email, name, password_hash, is_admin, created_at, last_login_at, last_account_id)
SELECT id, email, name, password_hash, is_admin, created_at, last_login_at, last_account_id FROM users;

DROP TABLE users;
ALTER TABLE users_new RENAME TO users;

CREATE UNIQUE INDEX users_by_email ON users (email) WHERE hub_user_id IS NULL;
CREATE UNIQUE INDEX users_by_hub_id ON users (hub_user_id) WHERE hub_user_id IS NOT NULL;

ALTER TABLE accounts ADD COLUMN hub_name TEXT;
CREATE UNIQUE INDEX accounts_by_hub_name ON accounts (hub_name) WHERE hub_name IS NOT NULL;
