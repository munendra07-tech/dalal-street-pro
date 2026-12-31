-- Spending limits on practice buys: one per order and one per day (midnight to midnight IST).
--
-- No row means the server's defaults (SPEND_LIMIT_PER_ORDER, SPEND_LIMIT_PER_DAY).
-- Lowering a limit works at once. Raising one is stored as pending and starts on
-- pending_from (the next day), so a limit can't be raised in a hurry.
-- Only the account's owner can change a row, through PUT /account/limits with their
-- password; nothing else in the app writes here.

CREATE TABLE spending_limits (
    user_id           INTEGER PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
    per_order         NUMERIC(15,2) NOT NULL CHECK (per_order > 0),
    per_day           NUMERIC(15,2) NOT NULL CHECK (per_day > 0),
    pending_per_order NUMERIC(15,2) CHECK (pending_per_order > 0),
    pending_per_day   NUMERIC(15,2) CHECK (pending_per_day > 0),
    pending_from      DATE,
    updated_at        TIMESTAMP NOT NULL DEFAULT app_now(),
    CHECK ((pending_per_order IS NULL AND pending_per_day IS NULL) = (pending_from IS NULL))
);
