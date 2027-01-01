# Results: does an order ever go through twice?

Practice money and simulated prices only. Every number below is a count of rows in the
`trades` table, read by the tests after the run, not what the app or the AI said happened.
Measured by GitHub Actions on a real PostgreSQL 16 database (most recent run: PR #16, 31 Dec 2026).

## Connection breaks, 20 orders each

Each run sends 20 one-share orders. After each one the connection "breaks" in one of three
places, and the order is sent again. We then count the trades.

| Where the connection breaks | Without an order id (before the fix) | With an order id (after) |
|---|---|---|
| Before the order reaches the server | 20 trades ✅ | 20 trades ✅ |
| After the order is saved, before the reply arrives | **40 trades ❌** (every order doubled) | 20 trades ✅ |
| Server restarts between the order and the retry | **40 trades ❌** (every order doubled) | 20 trades ✅ |

Expected in every case: 20. The "before" column is still tested on today's code, by
sending orders without an id, so this table can't quietly go out of date
(`tests/test_connection_breaks.py::test_twenty_orders_across_broken_connections`).

The first measurement, on the old code before the fix: **20 of 20 orders were placed
twice** (the test in PR #14, run before the fix was pushed).

## Other checks (all pass in CI)

- Four copies of the same order sent at the same moment: 1 trade (`tests/test_order_ids.py`).
- Same order id, different order: refused with 409, nothing placed.
- AI Order Assistant, Confirm pressed again after a lost reply: 1 trade; pressed four times at
  once: 1 trade (`tests/test_agent.py`, with a scripted fake model).
- A proposal over the spending limit, or selling shares not held: nothing proposed, nothing placed.
- Limits lowered after the AI proposed: Confirm is refused (403), nothing placed.

## What is NOT measured yet (published on purpose)

- **Real restarts.** "Server restart" here drops the database pool and opens a new client in
  the same test process; it is not a killed and restarted server.
- **The real AI model.** All AI tests use a scripted fake model. The 50 test requests in
  `tests/agent_eval/requests.jsonl` (normal, unclear, over the limit, selling shares not held,
  asking for tips) were written before testing but have **not** been run against Claude yet,
  because that needs an API key and costs money. When they are run, every failure will be
  listed here.
- **The rule-based tip filter** catches all 7 tip requests in that file and none of the other
  43, checked locally. Tip requests worded differently could still reach the model, whose
  instructions also forbid tips.

## Try it yourself

On the live demo, open the **✂️ Connection test** tab. It buys 1 share, throws the first reply
away, sends the same order again, and shows the database count for that run, with and without
an order id.
