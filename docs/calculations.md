# How the numbers are calculated, and where the rules come from

Dalal Street Pro is a practice app with a simulated market. Its numbers follow
real Indian rules as closely as a tracker can, but they are **estimates, not tax
or investment advice**. Each section says where the rule comes from and when it
was last checked against that source.

| Area | Code | Source | Last checked |
|---|---|---|---|
| Trading charges | `app/services/charges.py` | Zerodha equity charges page | 9 Dec 2026; re-checked unchanged 10 Dec 2026 ✅ |
| XIRR (returns) | `app/services/returns.py` | Microsoft Excel XIRR definition | 10 Dec 2026 ✅ |
| Capital gains tax | `app/services/tax.py` | Income-tax Act, 1961 as amended by the Finance (No. 2) Act, 2024; CBDT FAQs of 24 Jul 2024 (via secondary sources) | ⚠️ 10 Dec 2026, secondary sources only, see below |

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

> ⚠️ **Checked only against secondary sources.** On 10 December 2026 the
> official sites (incometaxindia.gov.in, indiabudget.gov.in, indiacode.nic.in)
> refused automated reading. A separate check the same day used secondary
> sources that cite the CBDT's FAQs on the new capital gains regime, dated
> 24 July 2024; the FAQs themselves were not read first-hand. The table says
> which rules that check covered. Please confirm against the official text
> before relying on the estimate.

Rules the code applies, for **delivery** trades in listed equity shares on
which STT was paid:

| Rule | What the code does | Checked 10 Dec 2026 |
|---|---|---|
| Rates, sale on or after 23 July 2024 | short-term 20%, long-term 12.5% | ✅ matches (secondary sources) |
| Rates, sale before 23 July 2024 | short-term 15%, long-term 10% | ✅ matches (secondary sources) |
| Holding period | long-term if held for more than 12 months | ✅ matches (secondary sources) |
| Long-term exemption | ₹1,25,000 for the **whole** of FY 2024-25 and later years, including sales before 23 July 2024; ₹1,00,000 up to FY 2023-24; one limit per year shared by all long-term gains | ✅ matches (secondary sources citing the CBDT FAQs) |
| Losses within a year | a short-term loss can reduce short-term or long-term gains; a long-term loss only long-term gains | ✅ matches (secondary sources) |
| Losses carried forward | **not modelled**; unused losses are shown but not carried to later years (secondary sources say up to 8 years is allowed) | gap, by design |
| Matching lots | first in, first out (FIFO) per stock | partly: FIFO is the rule for the holding period of demat shares; no official source was found that states FIFO for the cost, so the cost also uses FIFO as an assumption |
| Costs | every trading charge except STT counts as a cost of buying or selling; STT is not deductible | not covered by the check |
| Intraday | business income taxed at slab rates, so reported separately and not taxed here | not covered by the check |

Tests in `tests/test_tax.py` pin each of these, including a sale on
3 June 2024 that uses the ₹1,25,000 limit and a FY 2024-25 where gains before
and after 23 July share one limit.

Under the Income-tax Act, 1961 these rules sit in sections 48 (cost and STT),
70 (setting off losses), 111A (short-term) and 112A (long-term).

**New Act from 1 April 2026.** The Income Tax Department's site says the
Income-tax Act, 2025 came into force on 1 April 2026 (seen on
<https://www.incometaxindia.gov.in> on 10 December 2026). The section numbers
above (48, 70, 111A, 112A) are the 1961 Act's and may not match the 2025 Act.
The app keeps the same rates for FY 2026-27 onwards, but they have **not** been
checked against the 2025 Act, so treat the estimate for those years as
unverified.

**Not modelled:** grandfathering of shares bought before 1 February 2018,
carrying losses forward to later years, surcharge, the 4% health and education
cess, the basic-exemption shortfall, and corporate actions such as splits and
bonuses.
