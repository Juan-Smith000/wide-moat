"""
SEC EDGAR company-facts — 10-year annual fundamentals.

Why this exists: yfinance only returns ~4 years of annual statements.
A 10-year average ROIC / margin / FCF margin is the whole point of a
"wide moat" score — 4 years makes Intuit look mediocre (its ROIC is
dragged down by the Credit Karma / Mailchimp acquisitions inflating
invested capital) and Adobe look ordinary. EDGAR company-facts is
free, needs no API key, and goes back decades.

Two gotchas baked into the extraction, both verified against live data:

1. The ``fy`` field in companyfacts is NOT the fiscal year of the
   period — for Adobe, an entry with ``fy=2025`` can carry the FY2023
   revenue ($19.4B, end 2023-12-01). The period-``end`` date is the
   reliable key: its calendar year is the fiscal year for every
   filer here (Adobe ends Nov/Dec, Intuit ends Jul 31, ASML/TSM end
   Dec 31). Annual entries are ``fp == "FY"``; when several filings
   report the same year (comparative columns in later 10-Ks), the
   latest-filed 10-K / 20-F wins, so restatements are picked up.

2. Tag names change across filers and across time. US GAAP filers
   report operating cash flow as ``NetCashProvidedByUsedInOperating
   Activities``; ASML (20-F) as ``...ContinuingOperations``; TSM
   (IFRS 20-F) as ``CashFlowsFromUsedInOperatingActivities``. Intuit
   reports cost of goods as ``CostOfGoodsAndServicesSold`` in early
   years and ``CostOfGoodsSold`` later, and has no ``GrossProfit``
   tag at all — gross profit is revenue minus cost of goods. Visa's
   equity is under ``StockholdersEquityIncludingPortionAttributable
   ToNoncontrollingInterest``. TSM's debt is ``LongtermBorrowings`` +
   current portion + ``ShorttermBorrowings``. All of these are handled
   by per-year tag merging: for each fiscal year, the first candidate
   tag that has a value for that year wins.

Currency: ratios (margins, ROIC, FCF margin, growth) are currency-
invariant, so no FX conversion is needed for the financial score.
Absolute FCF is only used for a >0 check and for FCF yield in the
valuation filter, where the scanner already converts with the live
FX rate.

SEC asks for a declared User-Agent; requests are rate-limited with
a small sleep between tickers in the scanner (EDGAR's fair-access
guideline is max 10 requests/second — we are far below that).
"""

import json
import logging
import time

import requests

logger = logging.getLogger(__name__)

# SEC fair-access rules require a User-Agent declaring who you are
# and a contact email, in "Name contact@example.com" form. A
# parenthetical UA ("WideMoat/1.0 (github.com/...)") is rejected
# with 403; this form is accepted (verified 2026-11-29). Replace
# the contact with your own email when you deploy this yourself.
USER_AGENT = "WideMoat research contact@example.com"
TICKERS_URL = "https://www.sec.gov/files/company_tickers.json"
COMPANYFACTS_URL = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json"

# Fallback if the SEC ticker list cannot be fetched (CIKs are public).
CIK_FALLBACK = {
    "ADBE": "0000796343", "INTU": "0000896878", "ASML": "0000937966",
    "TSM": "0001046179", "NVDA": "0001045810", "V": "0001403161",
    "AAPL": "0000320193", "MSFT": "0000789019", "GOOGL": "0001652044",
    "AMZN": "0001018724", "META": "0001326801",
}

# (taxonomy, tag) candidates, in preference order. Merged per year.
TAG_CANDIDATES = {
    "revenue": [
        ("us-gaap", "RevenueFromContractWithCustomerExcludingAssessedTax"),
        ("us-gaap", "Revenues"),
        ("ifrs-full", "RevenueFromContractsWithCustomers"),
        ("ifrs-full", "Revenue"),
    ],
    "gross": [
        ("us-gaap", "GrossProfit"),
        ("ifrs-full", "GrossProfit"),
    ],
    "cogs": [
        ("us-gaap", "CostOfGoodsAndServicesSold"),
        ("us-gaap", "CostOfGoodsSold"),
        ("us-gaap", "CostOfRevenue"),
        ("ifrs-full", "CostOfSales"),
    ],
    "opinc": [
        ("us-gaap", "OperatingIncomeLoss"),
        ("ifrs-full", "ProfitLossFromOperatingActivities"),
    ],
    "netinc": [
        ("us-gaap", "NetIncomeLoss"),
        ("ifrs-full", "ProfitLoss"),
    ],
    "assets": [
        ("us-gaap", "Assets"),
        ("ifrs-full", "Assets"),
    ],
    "currliab": [
        ("us-gaap", "LiabilitiesCurrent"),
        ("ifrs-full", "CurrentLiabilities"),
    ],
    "equity": [
        ("us-gaap", "StockholdersEquity"),
        ("us-gaap", "StockholdersEquityIncludingPortionAttributableToNoncontrollingInterest"),
        ("ifrs-full", "Equity"),
    ],
    "debt_lt": [
        ("us-gaap", "LongTermDebt"),
        ("us-gaap", "LongTermDebtAndCapitalLeaseObligations"),
        ("ifrs-full", "LongtermBorrowings"),
    ],
    "debt_curr": [
        ("us-gaap", "LongTermDebtCurrent"),
        ("us-gaap", "LongTermDebtAndCapitalLeaseObligationsCurrent"),
        ("ifrs-full", "CurrentPortionOfLongtermBorrowings"),
        ("ifrs-full", "ShorttermBorrowings"),
    ],
    "cash": [
        ("us-gaap", "CashAndCashEquivalentsAtCarryingValue"),
        ("ifrs-full", "CashAndCashEquivalents"),
    ],
    "ocf": [
        ("us-gaap", "NetCashProvidedByUsedInOperatingActivities"),
        ("us-gaap", "NetCashProvidedByUsedInOperatingActivitiesContinuingOperations"),
        ("ifrs-full", "CashFlowsFromUsedInOperatingActivities"),
    ],
    "capex": [
        ("us-gaap", "PaymentsToAcquirePropertyPlantAndEquipment"),
        ("us-gaap", "PaymentsToAcquireProductiveAssets"),
        ("ifrs-full", "PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"),
    ],
}

_cik_cache = None


def _fetch_json(url, attempts=3):
    last = None
    for attempt in range(1, attempts + 1):
        try:
            resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=30)
            resp.raise_for_status()
            return resp.json()
        except Exception as e:  # noqa: BLE001 - retry, then re-raise
            last = e
            if attempt < attempts:
                time.sleep(2.0 * attempt)
    raise last  # type: ignore[misc]


def get_cik(ticker):
    """CIK (10-digit, zero-padded) for a ticker, via the SEC ticker list."""
    global _cik_cache
    ticker = ticker.upper()
    if _cik_cache is None:
        try:
            _cik_cache = _fetch_json(TICKERS_URL)
        except Exception as e:
            logger.warning(f"SEC ticker list unavailable ({e}); using fallback CIKs")
            _cik_cache = {}
    for entry in _cik_cache.values():
        if entry.get("ticker") == ticker:
            return str(entry["cik_str"]).zfill(10)
    return CIK_FALLBACK.get(ticker)


def fetch_companyfacts(ticker):
    """Raw companyfacts JSON for a ticker (raises if unavailable)."""
    cik = get_cik(ticker)
    if not cik:
        raise ValueError(f"No CIK known for {ticker}")
    return _fetch_json(COMPANYFACTS_URL.format(cik=cik))


def annual_series(facts, taxonomy, tag, unit=None):
    """{fiscal year -> value} for one XBRL tag.

    Fiscal year = calendar year of the period-``end`` date (see module
    docstring: the ``fy`` field is unreliable). Only ``fp == "FY"``
    entries; latest-filed 10-K / 20-F wins per year.
    """
    meta = facts.get("facts", {}).get(taxonomy, {}).get(tag)
    if not meta:
        return {}
    units = meta.get("units", {})
    if unit is None:
        # Prefer the filer's reporting currency (first unit listed).
        unit = next(iter(units), None)
    entries = units.get(unit, []) if unit else []
    out = {}
    for e in entries:
        if e.get("fp") != "FY":
            continue
        end = e.get("end")
        if not end:
            continue
        try:
            year = int(end[:4])
        except ValueError:
            continue
        key = (1 if e.get("form") in ("10-K", "20-F") else 0, e.get("filed", ""))
        cur = out.get(year)
        if cur is None or key > cur[0]:
            out[year] = (key, float(e["val"]))
    return {year: tup[1] for year, tup in sorted(out.items())}


def merged_series(facts, candidates):
    """{fiscal year -> value}, first candidate tag with a value per year."""
    merged = {}
    for taxonomy, tag in candidates:
        meta = facts.get("facts", {}).get(taxonomy, {}).get(tag)
        if not meta:
            continue
        for unit in meta.get("units", {}):
            series = annual_series(facts, taxonomy, tag, unit)
            for year, val in series.items():
                merged.setdefault(year, val)
    return merged


def _sum_series(*series_list):
    out = {}
    for s in series_list:
        for year, val in s.items():
            out[year] = out.get(year, 0.0) + val
    return out


def extract_annuals(ticker, facts=None):
    """10-year annual fundamentals for a ticker from EDGAR.

    Returns a dict of {name: {fiscal year: value}} plus ``currency``
    (the reporting currency unit), or ``None`` if fewer than 5 years
    of revenue are available. Raises on network failure so the caller
    can fall back to yfinance.
    """
    if facts is None:
        facts = fetch_companyfacts(ticker)
    series = {name: merged_series(facts, cands)
              for name, cands in TAG_CANDIDATES.items()}
    # Gross profit fallback: revenue - cost of goods (Intuit, Visa-style
    # filers report no GrossProfit tag).
    if not series["gross"] and series["revenue"] and series["cogs"]:
        series["gross"] = {
            year: series["revenue"][year] - series["cogs"][year]
            for year in series["revenue"] if year in series["cogs"]
        }
    # Total debt = long-term + current portion / short-term borrowings.
    series["debt"] = _sum_series(series["debt_lt"], series["debt_curr"])
    revenue_years = sorted(series["revenue"])
    if len(revenue_years) < 5:
        return None
    # Last 10 fiscal years with revenue.
    keep = set(revenue_years[-10:])
    trimmed = {name: {y: v for y, v in s.items() if y in keep}
               for name, s in series.items()}
    # Reporting currency: the unit of the revenue tag.
    currency = None
    for taxonomy, tag in TAG_CANDIDATES["revenue"]:
        meta = facts.get("facts", {}).get(taxonomy, {}).get(tag)
        if meta and meta.get("units"):
            currency = next(iter(meta["units"]))
            break
    trimmed["currency"] = currency
    trimmed["years"] = sorted(keep)
    return trimmed
