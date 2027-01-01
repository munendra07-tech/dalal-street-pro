-- The chat assistant (app/services/agent.py). The AI only proposes orders; a proposal
-- becomes a trade only when its owner presses Confirm, through place_trade() with the
-- proposal's own client_order_id, so spending limits and the no-double-order rule apply.

CREATE TABLE agent_conversations (
    conversation_id UUID PRIMARY KEY,
    user_id         INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    portfolio_id    INTEGER NOT NULL REFERENCES portfolios(portfolio_id) ON DELETE CASCADE,
    messages        JSONB NOT NULL DEFAULT '[]'::jsonb,  -- append-only, as the API returned them
    created_at      TIMESTAMP NOT NULL DEFAULT app_now(),
    updated_at      TIMESTAMP NOT NULL DEFAULT app_now()
);
CREATE INDEX idx_agent_conversations_user ON agent_conversations (user_id, updated_at);

CREATE TABLE agent_proposals (
    proposal_id     UUID PRIMARY KEY,
    conversation_id UUID REFERENCES agent_conversations(conversation_id) ON DELETE SET NULL,
    user_id         INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    portfolio_id    INTEGER NOT NULL REFERENCES portfolios(portfolio_id) ON DELETE CASCADE,
    ticker          VARCHAR(20) NOT NULL,
    side            VARCHAR(4) NOT NULL CHECK (side IN ('BUY','SELL')),
    quantity        INTEGER NOT NULL CHECK (quantity > 0),
    product         VARCHAR(3) NOT NULL CHECK (product IN ('CNC','MIS')),
    est_price       NUMERIC(12,2) NOT NULL,
    est_net_amount  NUMERIC(15,2) NOT NULL,
    client_order_id VARCHAR(64) NOT NULL UNIQUE,  -- reused on every confirm retry
    status          VARCHAR(10) NOT NULL DEFAULT 'PENDING'
                    CHECK (status IN ('PENDING','PLACED','CANCELLED','EXPIRED')),
    trade_id        INTEGER,
    created_at      TIMESTAMP NOT NULL DEFAULT app_now(),
    expires_at      TIMESTAMP NOT NULL,
    decided_at      TIMESTAMP
);
CREATE INDEX idx_agent_proposals_user ON agent_proposals (user_id, created_at);

-- Preferences the user asked the assistant to remember. Plain text, shown to the model
-- as context only; nothing here is read by the order or limit code.
CREATE TABLE agent_memory (
    user_id    INTEGER PRIMARY KEY REFERENCES users(user_id) ON DELETE CASCADE,
    notes      TEXT NOT NULL DEFAULT '',
    updated_at TIMESTAMP NOT NULL DEFAULT app_now()
);

-- What the AI has cost today, for the site-wide daily spending cap.
CREATE TABLE agent_usage (
    day           DATE PRIMARY KEY,
    requests      INTEGER NOT NULL DEFAULT 0,
    input_tokens  BIGINT NOT NULL DEFAULT 0,
    output_tokens BIGINT NOT NULL DEFAULT 0,
    cost_usd      NUMERIC(10,4) NOT NULL DEFAULT 0
);
