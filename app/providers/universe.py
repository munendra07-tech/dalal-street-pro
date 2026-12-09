"""The 50 stocks in the simulated market.

Symbols, company names and sectors are public facts. Everything else here is a
made-up starting point for the simulation: start_price is the simulated price
on SIM_START, drift and vol are the yearly trend and volatility used to
generate the path, and the ratios are round illustrative numbers. None of it
is real market data.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

SIM_START = date(2019, 1, 1)
INDEX_START = 10_800.0  # simulated NIFTY 50 level on SIM_START


@dataclass(frozen=True)
class SimStock:
    symbol: str
    company: str
    sector: str
    industry: str
    cap: str  # LARGE_CAP / MID_CAP / SMALL_CAP
    start_price: float
    drift: float  # yearly expected return, for example 0.12
    vol: float  # yearly volatility, for example 0.25
    pe: float
    pb: float
    div_yield: float  # percent
    face_value: float = 10.0
    fo: bool = True


def _s(symbol, company, sector, industry, price, drift, vol, pe, pb, dy, cap="LARGE_CAP", fv=10.0, fo=True):
    return SimStock(symbol, company, sector, industry, cap, price, drift, vol, pe, pb, dy, fv, fo)


UNIVERSE: list[SimStock] = [
    # Banking and financial services
    _s("HDFCBANK", "HDFC Bank Ltd", "Banking", "Private Bank", 1060, 0.10, 0.22, 19, 2.8, 1.1, fv=1),
    _s("ICICIBANK", "ICICI Bank Ltd", "Banking", "Private Bank", 360, 0.20, 0.26, 18, 3.1, 0.8, fv=2),
    _s("SBIN", "State Bank of India", "Banking", "Public Sector Bank", 300, 0.17, 0.30, 10, 1.6, 1.6, fv=1),
    _s("KOTAKBANK", "Kotak Mahindra Bank Ltd", "Banking", "Private Bank", 1240, 0.07, 0.24, 20, 2.9, 0.1, fv=5),
    _s("AXISBANK", "Axis Bank Ltd", "Banking", "Private Bank", 620, 0.12, 0.29, 14, 2.1, 0.1, fv=2),
    _s("INDUSINDBK", "IndusInd Bank Ltd", "Banking", "Private Bank", 1580, -0.02, 0.38, 11, 1.4, 1.2),
    _s("BAJFINANCE", "Bajaj Finance Ltd", "Financial Services", "NBFC", 2600, 0.20, 0.32, 30, 5.6, 0.5, fv=2),
    _s("BAJAJFINSV", "Bajaj Finserv Ltd", "Financial Services", "Holding Company", 650, 0.17, 0.30, 32, 4.4, 0.1, fv=1),
    _s("HDFCLIFE", "HDFC Life Insurance Co Ltd", "Financial Services", "Life Insurance", 380, 0.11, 0.27, 80, 9.0, 0.3),
    _s("SBILIFE", "SBI Life Insurance Co Ltd", "Financial Services", "Life Insurance", 600, 0.20, 0.25, 70, 10.0, 0.2),
    # IT
    _s("TCS", "Tata Consultancy Services Ltd", "IT", "IT Services", 1900, 0.13, 0.22, 30, 14.0, 1.4, fv=1),
    _s("INFY", "Infosys Ltd", "IT", "IT Services", 660, 0.17, 0.25, 27, 8.2, 2.3, fv=5),
    _s("HCLTECH", "HCL Technologies Ltd", "IT", "IT Services", 480, 0.22, 0.26, 25, 6.0, 3.3, fv=2),
    _s("WIPRO", "Wipro Ltd", "IT", "IT Services", 220, 0.07, 0.30, 22, 3.6, 0.2, fv=2),
    _s("TECHM", "Tech Mahindra Ltd", "IT", "IT Services", 700, 0.12, 0.30, 35, 4.6, 2.4, fv=5),
    _s("LTIM", "LTIMindtree Ltd", "IT", "IT Services", 1600, 0.25, 0.33, 33, 7.2, 1.1, fv=1),
    # Energy, oil and gas, power
    _s("RELIANCE", "Reliance Industries Ltd", "Energy", "Refining & Petrochemicals", 560, 0.18, 0.26, 25, 2.2, 0.4),
    _s("ONGC", "Oil & Natural Gas Corporation Ltd", "Energy", "Oil Exploration", 145, 0.12, 0.33, 7, 0.9, 4.5, fv=5),
    _s("BPCL", "Bharat Petroleum Corporation Ltd", "Energy", "Oil Marketing", 175, 0.10, 0.34, 9, 1.7, 4.1),
    _s("NTPC", "NTPC Ltd", "Power", "Power Generation", 140, 0.18, 0.25, 15, 1.9, 2.1),
    _s("POWERGRID", "Power Grid Corporation of India Ltd", "Power", "Power Transmission", 125, 0.20, 0.22, 17, 3.1, 3.5),
    _s("COALINDIA", "Coal India Ltd", "Energy", "Mining", 230, 0.13, 0.30, 7, 2.6, 6.0),
    _s("ADANIPORTS", "Adani Ports & SEZ Ltd", "Infrastructure", "Ports", 370, 0.25, 0.38, 28, 4.8, 0.5, fv=2),
    # Consumer and FMCG
    _s("HINDUNILVR", "Hindustan Unilever Ltd", "FMCG", "Personal Products", 1800, 0.05, 0.20, 55, 11.0, 1.7, fv=1),
    _s("ITC", "ITC Ltd", "FMCG", "Tobacco & FMCG", 280, 0.12, 0.23, 26, 7.3, 3.2, fv=1),
    _s("NESTLEIND", "Nestle India Ltd", "FMCG", "Packaged Foods", 1100, 0.11, 0.20, 70, 75.0, 1.2, fv=1),
    _s("BRITANNIA", "Britannia Industries Ltd", "FMCG", "Packaged Foods", 3100, 0.13, 0.22, 52, 30.0, 1.4, fv=1),
    _s("TATACONSUM", "Tata Consumer Products Ltd", "FMCG", "Tea & Beverages", 230, 0.30, 0.28, 85, 5.6, 0.7, fv=1),
    _s("ASIANPAINT", "Asian Paints Ltd", "Consumer Durables", "Paints", 1350, 0.12, 0.25, 55, 13.0, 1.0, fv=1),
    _s("TITAN", "Titan Company Ltd", "Consumer Durables", "Jewellery & Watches", 950, 0.25, 0.27, 85, 25.0, 0.3, fv=1),
    _s("TRENT", "Trent Ltd", "Retail", "Department Stores", 340, 0.55, 0.38, 140, 30.0, 0.1, cap="LARGE_CAP", fv=1),
    # Auto
    _s("MARUTI", "Maruti Suzuki India Ltd", "Auto", "Passenger Cars", 7500, 0.10, 0.27, 28, 4.5, 1.0, fv=5),
    _s("M&M", "Mahindra & Mahindra Ltd", "Auto", "Passenger & Utility Vehicles", 700, 0.30, 0.30, 27, 4.9, 0.8, fv=5),
    _s("TATAMOTORS", "Tata Motors Ltd", "Auto", "Passenger & Commercial Vehicles", 175, 0.30, 0.45, 9, 3.0, 0.8, fv=2),
    _s("BAJAJ-AUTO", "Bajaj Auto Ltd", "Auto", "Two Wheelers", 2650, 0.25, 0.25, 32, 9.0, 0.9),
    _s("EICHERMOT", "Eicher Motors Ltd", "Auto", "Two Wheelers", 2150, 0.18, 0.30, 32, 7.5, 1.0, fv=1),
    _s("HEROMOTOCO", "Hero MotoCorp Ltd", "Auto", "Two Wheelers", 3100, 0.11, 0.28, 22, 5.0, 3.0, fv=2),
    # Pharma and healthcare
    _s("SUNPHARMA", "Sun Pharmaceutical Industries Ltd", "Pharma", "Pharmaceuticals", 430, 0.28, 0.26, 36, 6.0, 0.8, fv=1),
    _s("DRREDDY", "Dr Reddy's Laboratories Ltd", "Pharma", "Pharmaceuticals", 520, 0.17, 0.25, 19, 3.6, 0.6, fv=1),
    _s("CIPLA", "Cipla Ltd", "Pharma", "Pharmaceuticals", 520, 0.18, 0.25, 27, 4.4, 0.9, fv=2),
    _s("APOLLOHOSP", "Apollo Hospitals Enterprise Ltd", "Healthcare", "Hospitals", 1200, 0.30, 0.32, 85, 13.0, 0.2, fv=5),
    # Metals, cement, materials
    _s("TATASTEEL", "Tata Steel Ltd", "Metals", "Steel", 50, 0.20, 0.40, 60, 2.1, 2.3, fv=1),
    _s("JSWSTEEL", "JSW Steel Ltd", "Metals", "Steel", 290, 0.22, 0.36, 50, 3.0, 0.8, fv=1),
    _s("HINDALCO", "Hindalco Industries Ltd", "Metals", "Aluminium", 220, 0.20, 0.38, 13, 1.6, 0.5, fv=1),
    _s("ULTRACEMCO", "UltraTech Cement Ltd", "Cement", "Cement", 3900, 0.20, 0.27, 45, 5.2, 0.6),
    _s("GRASIM", "Grasim Industries Ltd", "Cement", "Diversified", 830, 0.18, 0.30, 40, 2.5, 0.4, fv=2),
    # Telecom, infrastructure, others
    _s("BHARTIARTL", "Bharti Airtel Ltd", "Telecom", "Telecom Services", 310, 0.30, 0.27, 75, 10.0, 0.5, fv=5),
    _s("LT", "Larsen & Toubro Ltd", "Infrastructure", "Engineering & Construction", 1300, 0.18, 0.26, 33, 5.2, 0.9, fv=2),
    _s("BEL", "Bharat Electronics Ltd", "Defence", "Defence Electronics", 30, 0.45, 0.35, 45, 11.0, 0.8, fv=1),
    _s("SHRIRAMFIN", "Shriram Finance Ltd", "Financial Services", "NBFC", 230, 0.25, 0.38, 13, 2.1, 1.6, fv=2),
]

BY_SYMBOL: dict[str, SimStock] = {s.symbol: s for s in UNIVERSE}

assert len(UNIVERSE) == 50, len(UNIVERSE)
assert len(BY_SYMBOL) == 50, "duplicate symbol"
