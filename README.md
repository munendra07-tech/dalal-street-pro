# 📈 Dalal Street Pro

> A **paper-trading portfolio tracker for Indian stocks**: FastAPI, PostgreSQL and React. Trades fill at market prices with real NSE charges, SIPs run on schedule, and the tax report matches lots FIFO under the current STCG/LTCG rules. Prices come from a simulated market; tax figures are estimates, not tax advice.

[![CI](https://github.com/munendra07-tech/dalal-street-pro/actions/workflows/ci.yml/badge.svg)](https://github.com/munendra07-tech/dalal-street-pro/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=flat&logo=python)](https://python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.111-009688?style=flat&logo=fastapi)](https://fastapi.tiangolo.com)
[![PostgreSQL](https://img.shields.io/badge/PostgreSQL-16-4169E1?style=flat&logo=postgresql)](https://www.postgresql.org)
[![React](https://img.shields.io/badge/React-18-61DAFB?style=flat&logo=react)](https://react.dev)

### 🔗 Live demo: **[dalal-street-pro.vercel.app](https://dalal-street-pro.vercel.app)**

**Try it:** open the site and pick a demo account (long-term investor, active trader or SIP investor). No sign-up needed; demo data resets every night. The API runs on a free plan, so if nobody has visited for a while the first load can take about a minute.

### 🎬 Demo video (90 seconds, with sound)





https://github.com/user-attachments/assets/fca32918-e418-4bdc-a699-3922be775d29




*A narrated tour of the live demo: the 3D market city, the demo portfolio, every charge shown before you buy, spending limits, SIP vs lump sum, P&L and tax, the cut-the-connection test, and the AI order assistant. Simulated prices, no real money, not investment advice.*

![Landing page: 50 NSE stocks as a 3D city, tower height = today's move](docs/screenshots/landing-3d.png)
*The landing page: every NSE stock is a tower; taller means a bigger move today, green up, red down.*

![Dashboard: summary cards, 3D portfolio skyline and holdings](docs/screenshots/dashboard.png)
*Dashboard of the long-term investor demo: invested amount, current value, P&L, a 3D skyline of the holdings (height = value) and the holdings table.*

![Order form with the full NSE charges breakdown before confirming](docs/screenshots/order-charges.png)
*Placing an order: every charge (STT, exchange, SEBI fee, stamp duty, GST, DP) is shown before you confirm.*

![SIP list with each SIP's XIRR, and the SIP vs lump sum comparison chart](docs/screenshots/sip-returns.png)
*The SIP investor demo: each SIP with its own XIRR, and "SIP vs lump sum: what if?" for ₹5,000 a month in RELIANCE over 5 years.*

### How the live demo is put together

```mermaid
flowchart LR
    U[Browser] -->|pages and /api| V[Vercel<br/>React site]
    V -->|/api rewrite| R[Render<br/>FastAPI + scheduler<br/>Docker]
    R -->|SQL, pooled| S[(Supabase<br/>PostgreSQL 16)]
    G[GitHub Actions] -->|tests, Docker build| C{{CI}}
    G -.->|keep-awake ping| R
```

The browser only ever talks to the Vercel site; `/api` is rewritten to the API, so session cookies stay first-party. The public demo always uses the simulated market (`DATA_PROVIDER=fake`).

---

## Features

| Area | What it does |
|---|---|
| Trading | Market and limit orders filled at the live price, whole shares, cash checked, every trade in one locked transaction |
| Charges | Brokerage, STT, NSE transaction charge, SEBI fee, stamp duty, GST and DP charge, shown before you confirm |
| Portfolio | Holdings, live and day P&L, sector allocation |
| SIPs | Daily, weekly, monthly or quarterly; run themselves, catch up missed instalments, skip when cash is short; pause and resume |
| Returns | XIRR for the portfolio and each SIP, compared with the same cash flows in the NIFTY 50 (alpha) |
| Tax | FIFO lot matching; STCG 20% and LTCG 12.5% above ₹1.25 lakh for sales from 23 July 2024 (15% and 10% before); loss set-off; CSV per financial year |
| Market data | One switch: a simulated NSE market (default), live Fyers data or Yahoo Finance for private use |
| Watchlist and alerts | 52-week range, P/E, dividend yield; price alerts shown in the app |
| Accounts | Secure sign-in with httpOnly cookie sessions, CSRF protection, lockout, sign out everywhere |
| Research demo | AI price prediction, AI screener and a research assistant, clearly labelled as experiments, not advice |

---

## Quick start (Docker)

```bash
git clone https://github.com/munendra07-tech/dalal-street-pro.git
cd dalal-street-pro
docker compose up --build
```

Open **http://localhost:8080** and pick a demo account. The first start creates the database, loads 5 years of simulated prices for 50 NSE stocks and builds the three demo accounts (about a minute). The API and its docs are at http://localhost:8000/docs.

## Setup without Docker

You need Python 3.11 or 3.12, Node 20 and PostgreSQL 14 or newer.

```bash
createdb dalal_street_pro         # or create it in your Postgres tool of choice

python -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r requirements-dev.txt

cp .env.example .env              # set the DB_* settings (or DATABASE_URL) and SECRET_KEY
python -m scripts.migrate --seed  # creates every table, then loads the demo market
uvicorn app.main:app --reload     # API on http://localhost:8000

cd frontend && npm install && npm run dev   # site on http://localhost:3000
```

`python -m scripts.migrate` is safe to run any time: it applies only the files in `sql/` that haven't run yet (tracked in `schema_migrations`), each in its own transaction. `--status` lists them. To change the schema, add the next numbered file, such as `sql/003_add_notes.sql`.

### Tests

```bash
pytest tests/test_tax.py tests/test_providers.py tests/test_demo.py tests/test_money.py   # 99 tests, no database
pytest                                                                                   # all 180, needs the database
```

#### Browser tests (Playwright)

Seven tests in `e2e/` drive the real site: signing in and out, the demo account, buying a share, and refusing orders you can't afford or don't own. Start the API and the site against a throwaway database (the tests create an account and place trades), then:

```bash
pip install -r requirements-e2e.txt
playwright install chromium
pytest e2e
```

GitHub Actions runs everything on every push: the unit tests, the migrations (twice, to prove they're repeatable), all 180 tests against PostgreSQL 16, the frontend build, the browser tests, and the full Docker stack.

## Deploying

The API runs from the `Dockerfile` (Railway, Render, Fly.io or any container host), the database is any PostgreSQL, and the site goes on [Vercel](https://vercel.com). The site reaches the API through Vercel's `/api` rewrite, so the browser sees one site and the session cookies stay first-party.

**1. Database.** Any PostgreSQL 14+ works. Copy its connection string:

| Host | Where to find it |
|---|---|
| Railway | Add a PostgreSQL service to the project; use `${{Postgres.DATABASE_URL}}` |
| Supabase | Project → Connect → connection string (either the direct or the pooler string) |
| Neon | Dashboard → Connection details |

Hosted databases need SSL: make sure the string ends with `?sslmode=require`. Put the password in without brackets, and use one made of letters and numbers only (or percent-encode symbols, for example `@` as `%40`): an `@`, `:` or `/` in the password breaks the string. On Supabase, use the **Session pooler** string if your API host can't reach IPv6 addresses. Pooled (transaction-mode) strings work too: the app turns off server-side prepared statements, and stores times through `app_now()`, which doesn't depend on per-session settings.

**2. API.** Deploy this repository with its `Dockerfile` and set:

```
APP_ENV=production
SECRET_KEY=<python -c "import secrets; print(secrets.token_hex(32))">
DATABASE_URL=<the connection string>
ALLOWED_ORIGINS=https://<your-site>.vercel.app
TRUST_PROXY=true
REFRESH_COOKIE_PATH=/api/auth
ENABLE_SCHEDULER=true
DATA_PROVIDER=fake
```

Set the health check path to `/health` and give the service a public domain. On every start the container brings the database up to date and loads the demo market if it's missing. Run one instance: the rate limits and the scheduler live in the process.

**3. Site.** In `frontend/vercel.json`, replace `YOUR-API-HOST` with the API's domain and commit. In Vercel, import the repository with **Root Directory** set to `frontend`. Don't set `VITE_API_URL` in Vercel's project settings: `frontend/.env.production` already sets it to `/api`, and a value in Vercel would override it.

**Keeping a free API awake (optional).** `.github/workflows/keep-awake.yml` pings `/health` every 10 minutes during the day and around the nightly reset, so visitors don't hit a cold start and the scheduled jobs run. Render's free plan shares 750 hours a month across the whole workspace, so the schedule deliberately leaves the API asleep for part of the night. Change the URL in that file if your API lives elsewhere.

**4. Check it.**

- `https://<your-site>.vercel.app/api/health` answers `{"status":"ok",...}`.
- A demo account signs in, and a trade goes through.
- `https://<api-domain>/docs` is hidden (404) in production.

The public site must stay on `DATA_PROVIDER=fake`: broker and Yahoo data are for personal use only.

## Market data

All prices go through one interface (`app/providers/`). The `DATA_PROVIDER` setting picks the source:

| Setting | Source | Use |
|---|---|---|
| `fake` (default) | Simulated NSE market: 50 stocks and the NIFTY 50, 2019 to today, moving during market hours | The public site. No key, no internet, the same numbers every run |
| `fyers` | Live NSE data from your own [Fyers](https://fyers.in) account (free API) | Your own machine only |
| `yahoo` | Yahoo Finance via `yfinance` | Private experiments only |

Broker and Yahoo data are for personal use and may not be shown to other users of a website, which is why the public demo runs on simulated prices and shows a "Simulated prices" badge.

### Using live Fyers data

1. Open a Fyers account and create an app at [myapi.fyers.in](https://myapi.fyers.in/dashboard).
2. Put `FYERS_APP_ID`, `FYERS_SECRET_KEY` and `FYERS_REDIRECT_URI` in `.env`, then `pip install fyers-apiv3`.
3. Each trading day, run `python -m scripts.fyers_login` (Fyers tokens last one day).
4. Start the API with `DATA_PROVIDER=fyers`. If the login has expired, price endpoints answer 503 with the command to run.

## Trading rules

The app behaves like a broker, with virtual cash:

- **Prices:** market orders fill at the live price from the data provider; the page can't choose the price. Limit orders fill now if the market is at or better than the limit; orders that would wait, and stop-loss orders, aren't supported yet.
- **Shares** are whole numbers. A buy needs enough cash for the value plus all charges; a sale needs the shares.
- **Charges** follow Zerodha's published equity schedule (checked 9 December 2026, `app/services/charges.py`): zero brokerage on delivery (0.03% up to ₹20 intraday), STT, NSE transaction charge, SEBI fee, stamp duty, 18% GST and the DP charge on delivery sales. The order form shows the full breakdown before you place the order.
- **One transaction per trade:** cash, holdings and the trade record change together, with the rows locked, so two requests at once can't spend the same cash or sell the same shares.
- **No double orders:** an order can carry a `client_order_id`, reused on every retry. If the reply is lost and the order is sent again, the first result comes back and nothing is bought twice (`"replayed": true`); the same id with a different order gets 409. The website sends one with every order (`sql/003_client_order_id.sql`, `tests/test_order_ids.py`).
- **Spending limits:** each buy, charges included, must fit a per-order limit (₹1,00,000 by default) and a daily limit (₹2,50,000), counted from the trades table under the same lock as the trade. Sells and SIP instalments don't count. You change them in Account & security with your password; lowering works at once, raising starts the next day (`app/services/limits.py`, `tests/test_spending_limits.py`).
- **Connection test:** a tab that buys 1 share, throws the reply away as if the connection dropped, sends the order again, and shows the database count: 1 trade with an order id, 2 without. Full numbers, including what isn't measured yet: [docs/results.md](docs/results.md).
- **Order Assistant (AI):** a chat tab that prepares practice orders. The AI (Claude, through the official Anthropic SDK) only uses read-only tools built on the app's own functions and `propose_order`; the order is placed when you press Confirm, through the same `place_trade()`, so spending limits and the no-double-order rule apply and a retried Confirm never places twice. No tool can change limits; tips and predictions get a fixed answer. Needs `ANTHROPIC_API_KEY` on the server (never in the website); `AGENT_DAILY_BUDGET_USD` (default 2) caps what it can cost per day, and without a key or past the cap the tab says so and the Research Assistant stays available (`app/services/agent.py`, `tests/test_agent.py`).
- **SIPs** run at 9:20 am and 3:35 pm on weekdays. Each instalment buys whole shares at that day's price; missed instalments are caught up at their own day's prices; a short balance skips the instalment, like a bounced SIP. Start dates can't be in the past.
- **Returns:** XIRR for the portfolio and each SIP, and the same cash flows invested in the NIFTY 50, which gives alpha (`/portfolio/{id}/returns`).
- **Tax report:** FIFO lots with all charges except STT as costs, downloadable as CSV per financial year (`/portfolio/{id}/tax-report.csv?fy=2026-27`).

Where each rate and formula comes from, and when it was last checked, is in **[docs/calculations.md](docs/calculations.md)**. The tax estimate's rules have not been re-checked against the Income-tax Act, 2025, which took effect on 1 April 2026.

## Security

| Area | What the app does |
|---|---|
| Passwords | bcrypt (12 rounds). At least 10 characters with three of lowercase, uppercase, numbers and symbols; common passwords and passwords containing the username or email are refused |
| Sessions | httpOnly cookies, so page scripts never see a token. 15-minute access token plus a 7-day refresh token that rotates on every use and is stored only as a SHA-256 hash. Reusing an old refresh token ends every session from that sign-in |
| Signing out | "Sign out" ends this session; "Sign out of all devices" and changing the password end every session at once |
| CSRF | Requests that change data must send `X-CSRF-Token` matching the `dsp_csrf` cookie; unknown `Origin` headers are refused; cookies are `SameSite=Lax` |
| Brute force | 5 wrong passwords lock the account for 15 minutes; sign-in, sign-up, guest login and the AI endpoints are rate-limited per IP address. A wrong username and a wrong password get the same message and take the same time |
| Access control | Every portfolio, trade, SIP, sector and dividend route checks that the data belongs to the signed-in user (someone else's ID gets 404). The leaderboard needs sign-in and masks other users' names |
| Input | Quantities, prices, amounts, tickers and text lengths are bounded; request bodies over 1 MB are refused |
| Headers | API: `Content-Security-Policy: default-src 'none'`, `X-Frame-Options: DENY`, `nosniff`, `no-referrer`, HSTS on HTTPS. Website: a strict CSP and the same headers through `frontend/vercel.json` |
| Errors | Internal errors are logged on the server; the browser gets a plain message, never a stack trace or exception text |
| Audit | Sign-ins, failures, lockouts, password changes and token reuse are written to `auth_events` (kept 90 days) |
| Demo accounts | Can't be signed into with a password, can't change the password or sign out other visitors; `demo_` usernames are reserved |

The rate limits are kept in the server's memory, which is right for one server process. If you run several, move them to Redis.

## Guest demo

The login page offers three demo accounts, no sign-up: a long-term investor, an active trader and a SIP investor. Their trades are built from the market's own prices and placed relative to today, so the tax report always shows the current financial year. A nightly job (00:30 IST) resets them. Set `ENABLE_GUEST_LOGIN=false` to turn this off.

---

## AI features: research demo

The AI prediction, AI screener and research assistant are experiments, kept to show ML work. Every screen that shows model output carries a "Research demo · Not advice" notice, and their API responses include an `X-Research-Disclaimer` header. They are not recommendations to buy or sell.

## SQL in this project

| Concept | Where |
|---|---|
| Foreign keys with `ON DELETE CASCADE` / `SET NULL` | portfolios → holdings, trades, SIPs; news → stocks |
| `CHECK` constraints | trade sides and order types, positive quantities and prices, cash never negative |
| Generated column | `trades.total_value` |
| Triggers | `updated_at` kept current on users, stocks, funds |
| SQL functions | `app_now()`, `app_today()`: India time whatever the connection's time zone |
| Partial and expression indexes | due SIPs (`WHERE is_active`), case-insensitive usernames (`LOWER(username)`) |
| Views | `v_portfolio_pnl`, `v_dividend_income`, `v_sip_performance` |
| Upserts | `INSERT ... ON CONFLICT DO UPDATE` for prices and fundamentals |
| `UPDATE ... FROM` | 52-week highs and lows from price history |
| Row locks | `SELECT ... FOR UPDATE` so concurrent trades can't overspend or oversell |
| Window functions | `RANK()` leaderboard, `NTILE()` quartiles, `LAG()` daily change, moving averages in the screener |
| CTEs | leaderboard, sector ranking, screener scores |
| Transactional migrations | each `sql/NNN_*.sql` file applies all-or-nothing |

`sql/practice_queries.sql` has 12 example queries against the schema.

## Project structure

```
dalal-street-pro/
├── app/
│   ├── main.py              # FastAPI app, security headers, CSRF and origin checks, /health
│   ├── auth.py              # sign-up, sign-in, refresh, sign-out, password change, guest demo
│   ├── security.py          # passwords, tokens, cookies, rate limits, audit log
│   ├── authz.py             # ownership checks (a portfolio must belong to you)
│   ├── database.py          # PostgreSQL pool (psycopg 3), query helpers, transactions
│   ├── demo.py              # the three demo accounts
│   ├── scheduler.py         # prices, SIPs, demo reset, cleanup
│   ├── providers/           # market data: base interface, simulated market, Fyers, Yahoo
│   ├── services/            # trading, charges, SIPs, returns (XIRR), tax, fundamentals, regime
│   ├── jobs/                # price refresh jobs
│   ├── ml/                  # research-demo models
│   └── routers/             # portfolio, stocks, analytics, watchlist, alerts, live, screener, ...
├── frontend/
│   ├── src/                 # React app: Login, Dashboard, AccountPanel, StockDetail, ...
│   ├── nginx.conf           # serves the site and proxies /api (Docker)
│   └── vercel.json          # /api rewrite and security headers (Vercel)
├── sql/
│   ├── 001_schema.sql       # tables, constraints, indexes, triggers, views
│   ├── 002_reference_data.sql
│   └── practice_queries.sql
├── scripts/
│   ├── migrate.py           # applies new sql/ files; --seed loads demo data
│   ├── seed_demo.py         # simulated market, dividends, demo accounts
│   └── fyers_login.py       # daily Fyers sign-in
├── tests/                   # 180 tests: tax, charges, XIRR, providers, demo, trading, security, API
├── Dockerfile               # API image
├── docker-compose.yml       # PostgreSQL + API + site
└── .github/workflows/ci.yml
```

## Tech stack

| Layer | Technology |
|---|---|
| API | FastAPI, Uvicorn, APScheduler |
| Database | PostgreSQL 16 (raw SQL, psycopg 3 connection pool) |
| Auth | JWT in httpOnly cookies (python-jose), bcrypt (passlib) |
| Market data | Simulated market (default) · Fyers API v3 · yfinance |
| Frontend | React 18, Vite, Recharts |
| Testing | pytest, FastAPI TestClient |
| Delivery | Docker, docker compose, GitHub Actions, Vercel |
