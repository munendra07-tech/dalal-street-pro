-- An order sent again (for example after its reply was lost) must not be placed again.
--
-- The sender gives each order its own client_order_id and reuses it on every retry.
-- The unique index means one portfolio can hold at most one trade per id; NULLs don't
-- clash, so SIP instalments, demo trades and orders sent without an id work as before.
--
-- limit_price and cash_after are kept so a repeat can be compared with the first order
-- and answered with the first order's own result.

ALTER TABLE trades
    ADD COLUMN client_order_id VARCHAR(64),
    ADD COLUMN limit_price     NUMERIC(12,2),
    ADD COLUMN cash_after      NUMERIC(15,2);

CREATE UNIQUE INDEX uq_trades_client_order ON trades (portfolio_id, client_order_id);
