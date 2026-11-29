"""
Equity Scanner — Core screening engine
Implements the moat-based stock screening system.
Wide Moat Score = Financial 60 + Structural 40. Financial: ROIC 15,
FCF 15, Growth 10, Fortress 10, Margin 10 (sector-relative). Structural:
dominance 15, switching costs 10, scale/capex barrier 10, intangibles 5
(curated judgment in structural_ratings.json).
Data source: SEC EDGAR company-facts (10 years, free, no API key)
first, yfinance as a fallback (only ~4 years of annual statements).
See edgar.py for the extraction rules.
"""

import logging
import json
import math
import time
from datetime import datetime, timedelta
from typing import Callable, Optional, TypeVar
import warnings
warnings.filterwarnings("ignore")

import yfinance as yf
import pandas as pd
import numpy as np

logger = logging.getLogger(__name__)

T = TypeVar("T")


def fetch_with_retry(fn: Callable[[], T], what: str, attempts: int = 3,
                     backoff_s: float = 2.0) -> T:
    """Call a yfinance fetch, retrying transient failures with backoff.

    yfinance is a free, rate-limited endpoint: a single dropped request
    should not kill a whole scan. Retries are bounded (default 3 attempts,
    2s / 4s backoff) and the last exception is re-raised so a real
    failure is still loud instead of silently returning empty data.
    """
    last_exc: Optional[Exception] = None
    for attempt in range(1, attempts + 1):
        try:
            return fn()
        except Exception as e:  # noqa: BLE001 - retry, then re-raise
            last_exc = e
            if attempt < attempts:
                wait = backoff_s * (2 ** (attempt - 1))
                logger.warning(f"{what}: attempt {attempt}/{attempts} failed "
                               f"({e}); retrying in {wait:.0f}s")
                time.sleep(wait)
    raise last_exc  # type: ignore[misc]


# ---------------------------------------------------------------------------
# Universe seed — S&P 500 + select large-cap Nasdaq names
# In production, replace with a dynamic fetch from a screening endpoint
# ---------------------------------------------------------------------------
UNIVERSE_TICKERS = [
    "AAPL", "MSFT", "GOOGL", "AMZN", "META", "NVDA", "BRK-B", "LLY", "JPM",
    "V", "XOM", "UNH", "MA", "JNJ", "AVGO", "PG", "HD", "COST", "ABBV", "MRK",
    "CVX", "KO", "PEP", "ADBE", "CRM", "TMO", "ACN", "MCD", "CSCO", "ABT",
    "TXN", "NKE", "PM", "NEE", "LIN", "DHR", "AMGN", "RTX", "INTU", "QCOM",
    "HON", "T", "UPS", "LOW", "DE", "SPGI", "BLK", "GS", "CAT", "AXP",
    "NOW", "SNOW", "HUBS", "PANW", "CRWD", "DDOG", "NET", "ZS", "MDB",
    "VEEV", "WDAY", "TEAM", "OKTA", "ESTC", "HCA", "CI", "MCO", "MSCI",
    "IDXX", "ISRG", "SHW", "ECL", "APH", "FICO", "FTNT", "ANSS", "TDG",
    "ROP", "CTAS", "VRSK", "CPRT", "FAST", "ODFL", "WST", "EW", "POOL",
    "PAYC", "MPWR", "ANET", "KLAC", "LRCX", "MCHP", "ADI", "SNPS", "CDNS",
    "ASML", "TSM", "ORCL", "SHOP", "UBER", "PLTR",
]

# ---------------------------------------------------------------------------
# Structural moat ratings — curated judgment, NOT computed from filings.
# Each entry: dominance (0-15), switching (0-10), scale/capex barrier
# (0-10), intangibles/IP/network (0-5). Total is out of 40.
# See structural_ratings.json for the full table with basis text.
# Unrated tickers get a neutral 20/40 pending review.
# ---------------------------------------------------------------------------
def load_structural_ratings(path=None):
    import os as _os
    if path is None:
        path = _os.path.join(_os.path.dirname(__file__), "structural_ratings.json")
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return {}


STRUCTURAL_RATINGS = load_structural_ratings()


def structural_score(ticker):
    """Return (total/40, parts dict, basis, rated bool) for a ticker."""
    r = STRUCTURAL_RATINGS.get(ticker)
    if not r:
        return 20, {"dominance": 10, "switching": 5, "scale": 3, "intangibles": 2}, \
            "Not yet rated — neutral 20/40 pending review.", False
    parts = {"dominance": r["dominance"], "switching": r["switching"],
             "scale": r["scale"], "intangibles": r["intangibles"]}
    total = sum(parts.values())
    return total, parts, r.get("basis", ""), True



class EquityScanner:
    """
    Main scanner class. Call `run()` to execute the full pipeline.
    """

    def __init__(self, config: dict):
        self.config = config
        self.min_market_cap = config.get("min_market_cap_b", 10) * 1e9
        self.min_volume = config.get("min_avg_volume_m", 5) * 1e6
        self.moat_threshold = config.get("moat_threshold", 70)
        self.top_n = config.get("top_n", 20)
        self.tickers = config.get("tickers", UNIVERSE_TICKERS)
        # Small in-memory cache for this run: one yf.Ticker object per
        # symbol, one SPY history fetch per run (previously SPY was
        # re-fetched for every ticker in passes_momentum), and one
        # price-history fetch per symbol. yfinance objects are cheap
        # to cache; the network calls behind them are not.
        self._ticker_cache: dict[str, yf.Ticker] = {}
        self._history_cache: dict[str, pd.DataFrame] = {}
        # NB: named *_cache, not _spy_history — that name is the method
        # below, and an instance attribute with the same name would
        # shadow it (this shipped once as exactly that bug: momentum
        # silently returned False for every ticker).
        self._spy_history_cache: Optional[pd.DataFrame] = None
        self._fx_cache: dict[str, float] = {}

    def _ticker(self, ticker: str) -> yf.Ticker:
        if ticker not in self._ticker_cache:
            self._ticker_cache[ticker] = yf.Ticker(ticker)
        return self._ticker_cache[ticker]

    def _history(self, ticker: str, period: str) -> pd.DataFrame:
        key = f"{ticker}:{period}"
        if key not in self._history_cache:
            self._history_cache[key] = fetch_with_retry(
                lambda: self._ticker(ticker).history(period=period),
                f"{ticker} history ({period})")
        return self._history_cache[key]

    def _spy_history(self, period: str = "6mo") -> pd.DataFrame:
        if self._spy_history_cache is None:
            self._spy_history_cache = fetch_with_retry(
                lambda: self._ticker("SPY").history(period=period),
                "SPY history (6mo)")
        return self._spy_history_cache

    def _fx_rate(self, from_ccy: str, to_ccy: str) -> float:
        """FX rate to convert 1 unit of from_ccy into to_ccy.

        Needed because some filers report in a different currency than
        the trading currency (TSM: financials in TWD, ADR trades in USD;
        ASML: financials in EUR, shares trade in USD). Without this,
        FCF / market-cap mixes currencies and the FCF yield is nonsense
        (TSM looked like a ~54% FCF yield). Ratios within one set of
        statements (margins, ROIC) are currency-invariant and need no
        conversion. Returns 1.0 on failure and logs a warning.
        """
        if not from_ccy or not to_ccy or from_ccy == to_ccy:
            return 1.0
        key = f"{from_ccy}->{to_ccy}"
        if key in self._fx_cache:
            return self._fx_cache[key]
        rate = 1.0
        try:
            fx = fetch_with_retry(
                lambda: yf.Ticker(f"{from_ccy}{to_ccy}=X").history(period="5d"),
                f"FX {from_ccy}{to_ccy}")
            if fx is not None and not fx.empty:
                rate = float(fx["Close"].iloc[-1])
        except Exception as e:
            logger.warning(f"FX {key} unavailable ({e}); using 1.0")
        self._fx_cache[key] = rate
        return rate

    @staticmethod
    def _value_at(df, labels, col=0):
        """First non-null value for any of labels in column col, or None."""
        if df is None or df.empty:
            return None
        for lab in labels:
            if lab in df.index:
                try:
                    v = df.loc[lab].iloc[col]
                    if v is not None and not (isinstance(v, float) and math.isnan(v)):
                        return float(v)
                except Exception:
                    continue
        return None

    # ------------------------------------------------------------------
    # Step 1: Universe Filter
    # ------------------------------------------------------------------
    def fetch_and_filter_universe(self) -> list[dict]:
        """Download basic info and filter by market cap + volume."""
        logger.info(f"Fetching data for {len(self.tickers)} tickers...")
        results = []

        for i, ticker in enumerate(self.tickers):
            try:
                t = self._ticker(ticker)
                info = fetch_with_retry(lambda: t.info, f"{ticker} info")

                market_cap = info.get("marketCap", 0) or 0
                avg_volume = info.get("averageVolume", 0) or 0
                exchange = info.get("exchange", "") or ""

                if market_cap < self.min_market_cap:
                    continue
                if avg_volume < self.min_volume:
                    continue
                if exchange not in ("NMS", "NYQ", "NGM", "NCM", "NYSEArca", "NASDAQ", "NYSE"):
                    pass  # yfinance exchange codes vary; keep and let data speak

                results.append({
                    "ticker": ticker,
                    "name": info.get("longName", ticker),
                    "sector": info.get("sector", "Unknown"),
                    "industry": info.get("industry", "Unknown"),
                    "market_cap": market_cap,
                    "avg_volume": avg_volume,
                    "info": info,
                })

                if (i + 1) % 10 == 0:
                    logger.info(f"  Processed {i+1}/{len(self.tickers)}...")

            except Exception as e:
                logger.debug(f"Skipping {ticker}: {e}")
                continue

        logger.info(f"Universe after Step 1 filter: {len(results)} stocks")
        return results

    def _edgar_frames(self, ticker):
        """10-year annual statements from SEC EDGAR, in yfinance format.

        Returns (financials, balance_sheet, cashflow, currency) with
        columns most-recent-first, or None if EDGAR has <5 years of
        revenue for this ticker (caller falls back to yfinance).
        """
        try:
            import edgar as _edgar
            data = _edgar.extract_annuals(ticker)
        except Exception as e:
            logger.debug(f"{ticker}: EDGAR unavailable ({e}); using yfinance")
            return None
        if not data:
            return None
        years = data["years"]
        cols = list(reversed(years))  # most recent first, like yfinance

        def df_for(pairs):
            rows = {}
            for label, key in pairs:
                rows[label] = [data[key].get(y) for y in cols]
            return pd.DataFrame(rows, index=cols).T

        financials = df_for([
            ("Total Revenue", "revenue"), ("Gross Profit", "gross"),
            ("Operating Income", "opinc"), ("Total Equity", "equity"),
            ("Total Debt", "debt"), ("Cash", "cash"),
        ])
        balance_sheet = df_for([
            ("Total Assets", "assets"), ("Current Liabilities", "currliab"),
            ("Total Equity", "equity"), ("Total Debt", "debt"),
            ("Cash", "cash"),
        ])
        cashflow = df_for([
            ("Operating Cash Flow", "ocf"), ("Capital Expenditure", "capex"),
        ])
        return financials, balance_sheet, cashflow, data.get("currency")

    # ------------------------------------------------------------------
    # Step 2 & 3: Moat Score
    # ------------------------------------------------------------------
    def compute_moat_score(self, stock: dict) -> dict:
        """
        Compute the Wide Moat Score 0-100 = Financial 60 + Structural 40.

        Financial 60 (computed from filings, multi-year averages where
        possible so one noisy year cannot dominate):
          ROIC durability 15, FCF quality 15, Growth 10,
          Fortress/balance sheet 10, Margin 10 (sector-relative).
        Structural 40 (curated judgment, see structural_ratings.json):
          Market dominance 15, Switching costs 10,
          Scale/capex barrier 10, Intangibles/IP/network 5.
        The structural half is judgment, not filings — it is what lets
        a capital-intensive monopoly (ASML, TSM) outrank an asset-light
        software company with prettier margins (ADBE, INTU).
        """
        info = stock["info"]
        ticker = stock["ticker"]

        # Primary source: 10 years from SEC EDGAR. Fallback: yfinance
        # (~4 years). EDGAR is what makes the 10-year averages real.
        financials = balance_sheet = cashflow = None
        data_source = "yfinance"
        edgar_frames = self._edgar_frames(ticker)
        if edgar_frames is not None:
            financials, balance_sheet, cashflow, fin_ccy = edgar_frames
            data_source = "SEC EDGAR (10-K/20-F)"
            stock["financial_currency"] = fin_ccy
            stock["data_years"] = len(financials.columns)
        if financials is None:
            try:
                t = self._ticker(ticker)
                financials = fetch_with_retry(lambda: t.financials,
                                              f"{ticker} financials")
                balance_sheet = fetch_with_retry(lambda: t.balance_sheet,
                                                 f"{ticker} balance sheet")
                cashflow = fetch_with_retry(lambda: t.cashflow,
                                            f"{ticker} cashflow")
            except Exception as e:
                logger.debug(f"{ticker}: could not fetch financials: {e}")
                stock["moat_score"] = 0
                stock["financial_score"] = 0
                stock["structural_score"] = 0
                return stock
        stock["data_source"] = data_source

        # --- Financial pillars (each _score_* returns 0-100) ---
        roic = self._calc_roic(info, financials, balance_sheet)
        roic_score = self._score_roic(roic)
        gross_margin = self._calc_gross_margin(financials)
        if gross_margin is None:
            gross_margin = info.get("grossMargins")
        gm_score = self._score_gross_margin(gross_margin, stock["sector"],
                                            stock.get("industry", ""))
        rev_growth, rev_consistency = self._calc_revenue_metrics(financials)
        rev_score = self._score_revenue(rev_growth, rev_consistency)
        fcf, fcf_margin = self._calc_fcf(cashflow, financials)
        fcf_score = self._score_fcf(fcf, fcf_margin)
        net_debt_ebitda = self._calc_leverage(info, balance_sheet, financials)
        bs_score = self._score_balance_sheet(net_debt_ebitda)

        # Convert FCF into the trading currency for the FCF yield.
        # TSM reports in TWD, ASML in EUR, both trade in USD.
        # EDGAR already set fin_ccy above; yfinance path uses info.
        if "fin_ccy" not in locals():
            fin_ccy = info.get("financialCurrency")
        trade_ccy = info.get("currency")
        fx = self._fx_rate(fin_ccy, trade_ccy) if fin_ccy and trade_ccy else 1.0
        stock["fx_rate"] = round(fx, 4) if fx != 1.0 else 1.0
        stock["financial_currency"] = fin_ccy
        if fcf is not None and fx != 1.0:
            fcf = fcf * fx

        financial_score = (
            roic_score * 0.15 +
            fcf_score * 0.15 +
            rev_score * 0.10 +
            bs_score * 0.10 +
            gm_score * 0.10
        )

        # --- Structural pillar (curated judgment) ---
        struct_total, struct_parts, struct_basis, struct_rated = structural_score(ticker)

        moat_score = financial_score + struct_total

        stock.update({
            "roic": roic,
            "gross_margin": gross_margin,
            "rev_growth": rev_growth,
            "rev_consistency": rev_consistency,
            "fcf": fcf,
            "fcf_margin": fcf_margin,
            "net_debt_ebitda": net_debt_ebitda,
            "roic_score": round(roic_score, 1),
            "gm_score": round(gm_score, 1),
            "rev_score": round(rev_score, 1),
            "fcf_score": round(fcf_score, 1),
            "bs_score": round(bs_score, 1),
            "financial_score": round(financial_score, 1),
            "structural_score": struct_total,
            "structural_parts": struct_parts,
            "structural_basis": struct_basis,
            "structural_rated": struct_rated,
            "moat_score": round(moat_score, 1),
        })
        return stock

    # ------------------------------------------------------------------
    # Step 4: Valuation Filter
    # ------------------------------------------------------------------
    def passes_valuation(self, stock: dict) -> bool:
        info = stock["info"]

        fcf_yield = self._fcf_yield(stock)
        peg = info.get("pegRatio", None)
        ev_ebitda = info.get("enterpriseToEbitda", None)

        stock["fcf_yield"] = round(fcf_yield * 100, 2) if fcf_yield else None
        stock["peg_ratio"] = round(peg, 2) if peg else None
        stock["ev_ebitda"] = round(ev_ebitda, 2) if ev_ebitda else None

        # At least one valuation gate must pass
        if fcf_yield and fcf_yield >= 0.03:
            return True
        if peg and 0 < peg < 2:
            return True
        if ev_ebitda and ev_ebitda > 0:
            # Sector-relative check — use broad cutoffs by type
            sector = stock.get("sector", "")
            threshold = 25 if "Technology" in sector else 18
            if ev_ebitda < threshold:
                return True
        return False

    # ------------------------------------------------------------------
    # Step 5: Momentum Filter
    # ------------------------------------------------------------------
    def passes_momentum(self, stock: dict) -> bool:
        ticker = stock["ticker"]
        try:
            hist = self._history(ticker, "1y")
            if hist.empty or len(hist) < 50:
                return False

            current_price = hist["Close"].iloc[-1]
            ma200 = hist["Close"].tail(200).mean() if len(hist) >= 200 else hist["Close"].mean()

            # Price vs S&P 500 over 6m (SPY fetched once per run, cached)
            spy = self._spy_history()
            spy_ret = (spy["Close"].iloc[-1] / spy["Close"].iloc[0]) - 1
            stock_6m = hist["Close"].tail(126)
            stock_ret = (stock_6m.iloc[-1] / stock_6m.iloc[0]) - 1 if len(stock_6m) > 0 else 0

            above_ma200 = current_price > ma200
            positive_rs = stock_ret > spy_ret

            stock["current_price"] = round(float(current_price), 2)
            stock["ma200"] = round(float(ma200), 2)
            stock["price_vs_ma200_pct"] = round((current_price / ma200 - 1) * 100, 1)
            stock["rs_vs_spy_6m"] = round((stock_ret - spy_ret) * 100, 1)
            stock["stock_6m_return"] = round(stock_ret * 100, 1)

            return above_ma200 and positive_rs

        except Exception as e:
            logger.debug(f"{ticker} momentum error: {e}")
            return False

    # ------------------------------------------------------------------
    # Step 6: Final Composite Score
    # ------------------------------------------------------------------
    def compute_final_score(self, stock: dict) -> dict:
        moat = stock.get("moat_score", 0)

        # Valuation score (higher FCF yield, lower PEG = better)
        v_score = 50.0
        fcf_yield = stock.get("fcf_yield") or 0
        peg = stock.get("peg_ratio") or 3
        ev = stock.get("ev_ebitda") or 30
        v_score = min(100, fcf_yield * 10 + max(0, (3 - peg) * 15) + max(0, (25 - ev)))

        # Momentum score
        rs = stock.get("rs_vs_spy_6m", 0)
        ma_delta = stock.get("price_vs_ma200_pct", 0)
        m_score = min(100, max(0, 50 + rs * 2 + ma_delta * 0.5))

        final = moat * 0.40 + v_score * 0.30 + m_score * 0.30

        stock["valuation_score"] = round(v_score, 1)
        stock["momentum_score"] = round(m_score, 1)
        stock["final_score"] = round(final, 1)
        return stock

    # ------------------------------------------------------------------
    # Main pipeline
    # ------------------------------------------------------------------
    def run(self) -> list[dict]:
        logger.info("=" * 60)
        logger.info("EQUITY SCANNER — Starting pipeline")
        logger.info("=" * 60)

        # Step 1
        universe = self.fetch_and_filter_universe()

        # Step 2 & 3
        logger.info("Computing moat scores...")
        scored = []
        for stock in universe:
            enriched = self.compute_moat_score(stock)
            if enriched.get("moat_score", 0) >= self.moat_threshold:
                scored.append(enriched)
        logger.info(f"After moat filter (≥{self.moat_threshold}): {len(scored)} stocks")

        # Step 4
        logger.info("Applying valuation filter...")
        valued = [s for s in scored if self.passes_valuation(s)]
        logger.info(f"After valuation filter: {len(valued)} stocks")

        # Step 5
        logger.info("Applying momentum filter...")
        momentum_passed = [s for s in valued if self.passes_momentum(s)]
        logger.info(f"After momentum filter: {len(momentum_passed)} stocks")

        # Step 6
        final_ranked = [self.compute_final_score(s) for s in momentum_passed]
        final_ranked.sort(key=lambda x: x.get("final_score", 0), reverse=True)

        # Step 7: top N, clean output
        top = final_ranked[:self.top_n]
        return [self._clean_output(s) for s in top]

    # ------------------------------------------------------------------
    # Helper calculations
    # ------------------------------------------------------------------
    def _calc_roic(self, info, financials, balance_sheet) -> Optional[float]:
        """Average ROIC over up to the last 10 reported years.

        Standard definition: NOPAT / invested capital, where invested
        capital = equity + interest-bearing debt - cash. The old
        denominator (total assets - current liabilities) punished
        companies with large operating liabilities: ASML's customer
        deposits and Intuit's deferred revenue inflated it, so their
        ROIC came out at ~21% / ~14% on 4-year data while the standard
        definition gives ~46% / ~41% over 10 years. Per-year ROIC is
        winsorized at 100%: a buyback-distorted year with a tiny
        equity base (Intuit 2019: 241%) must not dominate the average.
        Falls back to the old denominator when the EDGAR equity/debt/
        cash rows are not present (yfinance path).
        """
        try:
            if financials is None or financials.empty or balance_sheet is None or balance_sheet.empty:
                return info.get("returnOnEquity", None)
            tax_rate = info.get("effectiveTaxRate", 0.21) or 0.21
            vals = []
            ncols = min(10, financials.shape[1], balance_sheet.shape[1])
            has_invested_rows = (
                "Total Equity" in financials.index
                and "Total Debt" in financials.index
                and "Cash" in financials.index
            )
            for col in range(ncols):
                ebit = self._value_at(financials, ["EBIT", "Operating Income"], col)
                if ebit is None:
                    continue
                nopat = ebit * (1 - tax_rate)
                if has_invested_rows:
                    equity = self._value_at(financials, ["Total Equity"], col)
                    debt = self._value_at(financials, ["Total Debt"], col) or 0
                    cash = self._value_at(financials, ["Cash"], col) or 0
                    if equity is None:
                        continue
                    invested = equity + debt - cash
                else:
                    total_assets = self._value_at(balance_sheet, ["Total Assets"], col)
                    current_liab = self._value_at(
                        balance_sheet, ["Current Liabilities", "Total Current Liabilities"], col)
                    if total_assets is None or current_liab is None:
                        continue
                    invested = total_assets - current_liab
                if invested and invested > 0:
                    vals.append(min(nopat / invested, 1.0))
            if vals:
                return float(sum(vals) / len(vals))
            return info.get("returnOnEquity", None)
        except Exception:
            return None

    def _score_roic(self, roic: Optional[float]) -> float:
        if roic is None:
            return 30.0
        if roic >= 0.30:
            return 100.0
        if roic >= 0.20:
            return 85.0
        if roic >= 0.15:
            return 70.0
        if roic >= 0.10:
            return 50.0
        if roic >= 0.05:
            return 30.0
        return 10.0

    def _calc_gross_margin(self, financials) -> Optional[float]:
        """Average gross margin over up to the last 10 reported years."""
        try:
            if financials is None or financials.empty:
                return None
            vals = []
            for col in range(min(10, financials.shape[1])):
                revenue = self._value_at(financials, ["Total Revenue", "Revenue"], col)
                gross = self._value_at(financials, ["Gross Profit"], col)
                if revenue and gross and revenue > 0:
                    vals.append(float(gross / revenue))
            return float(sum(vals) / len(vals)) if vals else None
        except Exception:
            return None

    def _score_gross_margin(self, gm: Optional[float], sector: str,
                          industry: str = "") -> float:
        """Gross margin scored against its sector/industry benchmark.

        Absolute margins punish capital-intensive businesses: ASML at
        ~54% and TSM at ~66% would lose to Adobe at ~89% even though
        54% is top-tier for semiconductor equipment. Scoring against
        the benchmark (ratio = gm / benchmark) fixes that.
        """
        if gm is None:
            return 40.0
        industry = industry or ""
        if "Semiconductor" in industry:
            benchmark = 0.50
        elif "Software" in industry:
            benchmark = 0.60
        else:
            benchmarks = {
                "Technology": 0.55,
                "Healthcare": 0.55,
                "Financial Services": 0.45,
                "Consumer Defensive": 0.40,
                "Industrials": 0.35,
                "Energy": 0.25,
                "Utilities": 0.30,
            }
            benchmark = next((v for k, v in benchmarks.items() if k in (sector or "")), 0.40)
        ratio = gm / benchmark
        if ratio >= 1.5:
            return 100.0
        if ratio >= 1.25:
            return 85.0
        if ratio >= 1.0:
            return 70.0
        if ratio >= 0.75:
            return 50.0
        return 25.0

    def _calc_revenue_metrics(self, financials) -> tuple[Optional[float], Optional[float]]:
        """Revenue CAGR over the reported series + growth durability.

        CAGR (first -> last revenue) is the rate measure. Durability
        is the fraction of years revenue grew: a cyclical grower whose
        revenue rises 9 years out of 10 is durable even if the growth
        rates vary (ASML: 9/9, TSM: 8/9). The old consistency measure
        (1 - std/mean of YoY growth) scored TSM at 0.05 — effectively
        zero — because one down year (2023, -4.5%) made the variance
        large relative to the mean. Variance is not fragility; a
        revenue decline is. Durability is therefore measured by
        positive years, not by low variance.
        """
        try:
            if financials is None or financials.empty:
                return None, None
            for label in ["Total Revenue", "Revenue"]:
                if label in financials.index:
                    rev_series = financials.loc[label].dropna()
                    if len(rev_series) >= 2:
                        rev_vals = rev_series.values[::-1]  # oldest first
                        first, last = float(rev_vals[0]), float(rev_vals[-1])
                        n = len(rev_vals) - 1
                        cagr = (last / first) ** (1 / n) - 1 if first > 0 and last > 0 else None
                        growth_rates = [(rev_vals[i] - rev_vals[i-1]) / abs(rev_vals[i-1])
                                        for i in range(1, len(rev_vals)) if rev_vals[i-1] != 0]
                        consistency = (sum(1 for g in growth_rates if g > 0) / len(growth_rates)
                                       if growth_rates else None)
                        return cagr, consistency
            return None, None
        except Exception:
            return None, None

    def _score_revenue(self, growth: Optional[float], consistency: Optional[float]) -> float:
        if growth is None:
            return 40.0
        g_score = min(100, max(0, growth * 400))  # 25% CAGR = 100
        c_score = min(100, max(0, (consistency or 0.5) * 100)) if consistency else 50
        return g_score * 0.6 + c_score * 0.4

    def _calc_fcf(self, cashflow, financials) -> tuple[Optional[float], Optional[float]]:
        """FCF (latest year) + average FCF margin over up to 4 years.

        Label fix: ASML's cash-flow statement has no "Operating Cash
        Flow" row — it is "Cash Flow From Continuing Operating
        Activities" (20-F/IFRS style, same for TSM). The old code
        returned FCF=None for ASML. Capex also accepts "Purchase Of PPE".
        """
        try:
            if cashflow is None or cashflow.empty:
                return None, None
            ocf_labels = ["Operating Cash Flow", "Total Cash From Operating Activities",
                          "Cash Flow From Continuing Operating Activities"]
            capex_labels = ["Capital Expenditure", "Capital Expenditures",
                            "Purchase Of PPE", "Purchase Of Property Plant And Equipment"]
            operating_cf = self._value_at(cashflow, ocf_labels, 0)
            capex = self._value_at(cashflow, capex_labels, 0)
            if operating_cf is None:
                return None, None
            capex = capex or 0
            fcf = float(operating_cf - abs(capex))
            # Average FCF margin across years (currency-invariant ratio)
            margins = []
            for col in range(min(10, cashflow.shape[1])):
                ocf = self._value_at(cashflow, ocf_labels, col)
                cx = self._value_at(cashflow, capex_labels, col) or 0
                rev = self._value_at(financials, ["Total Revenue", "Revenue"], col) \
                    if financials is not None else None
                if ocf is not None and rev and rev > 0:
                    margins.append(float(ocf - abs(cx)) / float(rev))
            fcf_margin = float(sum(margins) / len(margins)) if margins else None
            return fcf, fcf_margin
        except Exception:
            return None, None

    def _score_fcf(self, fcf: Optional[float], fcf_margin: Optional[float]) -> float:
        if fcf is None:
            return 30.0
        if fcf <= 0:
            return 10.0
        if fcf_margin is None:
            return 50.0
        if fcf_margin >= 0.25:
            return 100.0
        if fcf_margin >= 0.15:
            return 80.0
        if fcf_margin >= 0.08:
            return 60.0
        if fcf_margin >= 0.03:
            return 40.0
        return 20.0

    def _calc_leverage(self, info, balance_sheet, financials) -> Optional[float]:
        try:
            total_debt = info.get("totalDebt", 0) or 0
            cash = info.get("totalCash", 0) or 0
            net_debt = total_debt - cash
            ebitda = info.get("ebitda", None)
            if ebitda and ebitda > 0:
                return float(net_debt / ebitda)
            return None
        except:
            return None

    def _score_balance_sheet(self, net_debt_ebitda: Optional[float]) -> float:
        if net_debt_ebitda is None:
            return 50.0
        if net_debt_ebitda <= 0:
            return 100.0  # net cash
        if net_debt_ebitda <= 1:
            return 85.0
        if net_debt_ebitda <= 2:
            return 70.0
        if net_debt_ebitda <= 3:
            return 50.0
        return 20.0

    def _fcf_yield(self, stock: dict) -> Optional[float]:
        fcf = stock.get("fcf")
        market_cap = stock.get("market_cap")
        if fcf and market_cap and market_cap > 0 and fcf > 0:
            return fcf / market_cap
        return None

    def _clean_output(self, stock: dict) -> dict:
        """Strip internal fields, format for output."""
        def fmt_pct(v):
            return f"{v*100:.1f}%" if v is not None else "N/A"
        def fmt_b(v):
            return f"${v/1e9:.1f}B" if v else "N/A"
        def fmt_x(v):
            return f"{v:.1f}x" if v is not None else "N/A"

        return {
            "ticker": stock["ticker"],
            "name": stock["name"],
            "sector": stock["sector"],
            "market_cap": fmt_b(stock.get("market_cap")),
            "current_price": stock.get("current_price"),
            "metrics": {
                "roic": fmt_pct(stock.get("roic")),
                "gross_margin": fmt_pct(stock.get("gross_margin")),
                "revenue_growth_3y_avg": fmt_pct(stock.get("rev_growth")),
                "fcf_margin": fmt_pct(stock.get("fcf_margin")),
                "net_debt_ebitda": fmt_x(stock.get("net_debt_ebitda")),
            },
            "valuation": {
                # Plain number, no "%" — every reporter appends its own
                # "%". (This shipped once as "2.8%%": the "%" here plus
                # the reporter's "%".)
                "fcf_yield": f"{stock.get('fcf_yield', 0) or 0:.1f}",
                "peg_ratio": stock.get("peg_ratio"),
                "ev_ebitda": fmt_x(stock.get("ev_ebitda")),
            },
            "momentum": {
                "price_vs_ma200_pct": f"{stock.get('price_vs_ma200_pct') or 0:+.1f}%",
                "rs_vs_spy_6m": f"{stock.get('rs_vs_spy_6m') or 0:+.1f}%",
            },
            "scores": {
                "moat": stock.get("moat_score"),
                "financial": stock.get("financial_score"),
                "structural": stock.get("structural_score"),
                "valuation": stock.get("valuation_score"),
                "momentum": stock.get("momentum_score"),
                "final": stock.get("final_score"),
            },
            "moat_components": {
                "roic_score": stock.get("roic_score"),
                "gross_margin_score": stock.get("gm_score"),
                "revenue_score": stock.get("rev_score"),
                "fcf_score": stock.get("fcf_score"),
                "balance_sheet_score": stock.get("bs_score"),
            },
            "structural": {
                "parts": stock.get("structural_parts"),
                "basis": stock.get("structural_basis"),
                "rated": stock.get("structural_rated"),
                "note": "Structural scores are curated judgment, not computed from filings.",
            },
            "currency": {
                "financial": stock.get("financial_currency"),
                "fx_rate_to_trading": stock.get("fx_rate"),
            },
            "data_source": stock.get("data_source"),
            "data_years": stock.get("data_years"),
        }
