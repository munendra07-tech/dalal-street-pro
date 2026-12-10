# How the numbers are calculated, and where the rules come from

Dalal Street Pro is a practice app with a simulated market. Its numbers follow
real Indian rules as closely as a tracker can, but they are **estimates, not tax
or investment advice**. Each section says where the rule comes from and when it
was last checked against that source.

| Area | Code | Source | Last checked |
|---|---|---|---|
| Trading charges | `app/services/charges.py` | Zerodha equity charges page | 9 Dec 2026; re-checked unchanged 10 Dec 2026 ✅ |
| XIRR (returns) | `app/services/returns.py` | Microsoft Excel XIRR definition | 10 Dec 2026 ✅ |
| Capital gains tax | `app/services/tax.py` | Income-tax Act, 1961 as amended by the Finance (No. 2) Act, 2024 | ⚠️ not re-checked, see below |

## 1. Trading charges

Source: Zerodha's published charges for equity, <https://zerodha.com/charges>
(read on 9 December 2026 and again on 10 December 2026, unchanged; the page shows
no date of its own). The code records this as `RATES_SOURCE` and
`RATES_AS_OF = "2026-12-09"`, which the order form shows.

| Charge | Delivery (CNC) | Intraday (MIS) |
|---|---|---|
| Brokerage | 0 | 0.03% or ₹20 per order, whichever is lower |
| STT | 0.1% on buy and sell | 0.025% on sell |
| NSE transaction charge | 0.00307% | 0.00307% |
| SEBI fee | ₹10 per crore | ₹10 per crore |
| Stamp duty | 0.015% on buy | 0.003% on buy |
| GST | 18% of (brokerage + transaction charge + SEBI fee) | same |
| DP charge | ₹15.34 per stock sold, including GST | none |

Worked example (shown on the landing page and the order form): buying
10 RELIANCE at ₹3,906.75 costs ₹39,067.50 plus ₹46.39 of charges, so you pay
₹39,113.89.

Brokers, exchanges and SEBI change these rates. To update them, change `RATES`
and `RATES_AS_OF` together in `app/services/charges.py` and update this table.

## 2. XIRR

XIRR is the yearly rate `r` at which every cash flow, discounted to the first
one, adds up to zero:

    sum over i of  P_i / (1 + r) ^ ((d_i - d_1) / 365)  = 0

where `P_i` is the i-th payment (money in is negative, money out and today's
value are positive) and `d_i` its date. This is the same definition Microsoft
Excel uses, with a 365-day year:
<https://support.microsoft.com/en-us/office/xirr-function-de1242ec-6477-445b-b11b-a303ad9adc9d>
(read on 10 December 2026). The app solves it with Newton's method and shows no
XIRR until there are 90 days of history, because a yearly rate from a few
weeks of data swings wildly.

**NIFTY 50 comparison (alpha):** the same cash flows are invested in the
NIFTY 50 on the same days, and the difference between the two XIRRs is shown
as alpha. This is a public-market-equivalent comparison. In the demo, the
NIFTY 50 series is simulated like every other price.

## 3. Capital gains tax estimate

> ⚠️ **Not re-checked against an official source in this review.** On
> 10 December 2026 the official sites (incometaxindia.gov.in,
> indiabudget.gov.in, indiacode.nic.in) refused automated reading, so the
> rules below are as written in the code, not freshly confirmed. Please check
> them against the official text before relying on them.

Rules the code applies, for **delivery** trades in listed equity shares on
which STT was paid:

- **Matching:** first in, first out (FIFO) per stock.
- **Costs:** every trading charge except STT counts as a cost of buying or
  selling. STT is not deductible for capital gains.
- **Long or short term:** long-term if held for more than 12 months.
- **Rates by sale date:**
  - sold before 23 July 2024: short-term 15%, long-term 10%;
  - sold on or after 23 July 2024: short-term 20%, long-term 12.5%
    (the change made by the Finance (No. 2) Act, 2024).
- **Long-term exemption per financial year:** ₹1,00,000 up to FY 2023-24,
  ₹1,25,000 from FY 2024-25.
- **Losses within a year:** a short-term loss can reduce short-term or
  long-term gains; a long-term loss only long-term gains.
- **Intraday** trades are business income taxed at slab rates, so they are
  reported separately and not taxed here.

Under the Income-tax Act, 1961 these rules sit in sections 48 (cost and STT),
70 (setting off losses), 111A (short-term) and 112A (long-term).

**New Act from 1 April 2026.** The Income Tax Department's site says the
Income-tax Act, 2025 came into force on 1 April 2026 (seen on
<https://www.incometaxindia.gov.in> on 10 December 2026). Section numbers
changed, and the app's rules have **not** been checked against the 2025 Act.
Until they are, treat the estimate for FY 2026-27 onwards as unverified.

**Not modelled:** grandfathering of shares bought before 1 February 2018,
carrying losses forward to later years, surcharge, the 4% health and education
cess, the basic-exemption shortfall, and corporate actions such as splits and
bonuses.
