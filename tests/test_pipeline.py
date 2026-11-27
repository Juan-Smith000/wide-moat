"""Offline tests for the ranking / filtering pipeline in scanner.py.

No network access: yfinance is never called. Where the pipeline would
fetch data, the fetch methods are replaced with canned returns, or the
history helpers are stubbed with synthetic pandas DataFrames.
"""

import os
import sys
import unittest

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from scanner import EquityScanner, fetch_with_retry


def _scanner(top_n=20, moat_threshold=70):
    return EquityScanner({"min_market_cap_b": 10, "min_avg_volume_m": 5,
                          "moat_threshold": moat_threshold, "top_n": top_n})


def _stock(ticker, moat=80, fcf_yield=4.0, peg=1.0, ev=20.0,
           rs=5.0, ma_delta=10.0):
    """A stock dict as it looks after moat + valuation + momentum."""
    return {"ticker": ticker, "name": f"{ticker} Inc.", "sector": "Technology",
            "industry": "Software", "market_cap": 100_000_000_000,
            "avg_volume": 10_000_000, "info": {},
            "moat_score": moat, "fcf": 4_000_000_000, "fcf_yield": fcf_yield,
            "peg_ratio": peg, "ev_ebitda": ev,
            "rs_vs_spy_6m": rs, "price_vs_ma200_pct": ma_delta,
            "current_price": 100.0, "ma200": 90.0,
            "roic": 0.2, "gross_margin": 0.6, "rev_growth": 0.1,
            "rev_consistency": 0.9, "fcf_margin": 0.25,
            "net_debt_ebitda": 1.0,
            "roic_score": 85.0, "gm_score": 70.0, "rev_score": 70.0,
            "fcf_score": 80.0, "bs_score": 85.0}


class TestFetchWithRetry(unittest.TestCase):
    def test_succeeds_after_transient_failure(self):
        calls = {"n": 0}

        def flaky():
            calls["n"] += 1
            if calls["n"] < 3:
                raise ConnectionError("dropped")
            return "ok"

        self.assertEqual(fetch_with_retry(flaky, "test", backoff_s=0), "ok")
        self.assertEqual(calls["n"], 3)

    def test_gives_up_and_reraises(self):
        with self.assertRaises(ValueError):
            fetch_with_retry(lambda: (_ for _ in ()).throw(ValueError("bad")),
                             "test", attempts=2, backoff_s=0)

    def test_first_try_success_calls_once(self):
        calls = {"n": 0}

        def ok():
            calls["n"] += 1
            return 42

        self.assertEqual(fetch_with_retry(ok, "test"), 42)
        self.assertEqual(calls["n"], 1)


class TestRunPipeline(unittest.TestCase):
    def _run_with(self, stocks, top_n=20, moat_threshold=70):
        s = _scanner(top_n=top_n, moat_threshold=moat_threshold)
        # Stub the network stages; keep the real filters/scoring/sort.
        s.fetch_and_filter_universe = lambda: list(stocks)
        s.compute_moat_score = lambda stock: stock  # moat_score already set
        s.passes_momentum = lambda stock: True
        return s.run()

    def test_ranks_by_final_score_descending(self):
        out = self._run_with([_stock("AAA", moat=70),
                              _stock("BBB", moat=90),
                              _stock("CCC", moat=75)])
        self.assertEqual([r["ticker"] for r in out], ["BBB", "CCC", "AAA"])
        finals = [r["scores"]["final"] for r in out]
        self.assertEqual(finals, sorted(finals, reverse=True))

    def test_moat_threshold_filters(self):
        out = self._run_with([_stock("AAA", moat=90), _stock("BBB", moat=50)],
                             moat_threshold=70)
        self.assertEqual([r["ticker"] for r in out], ["AAA"])

    def test_top_n_is_respected(self):
        stocks = [_stock(f"T{i:02d}", moat=80 + i) for i in range(5)]
        out = self._run_with(stocks, top_n=3)
        self.assertEqual(len(out), 3)
        self.assertEqual(out[0]["ticker"], "T04")  # highest moat wins

    def test_valuation_filter_applies_in_run(self):
        # BBB fails every valuation gate (1% FCF yield, PEG 5, EV/EBITDA 40)
        bad = _stock("BBB", fcf_yield=1.0, peg=5.0, ev=40.0)
        bad["fcf"] = 100_000_000  # 0.1% yield on $100B cap
        out = self._run_with([_stock("AAA"), bad])
        self.assertEqual([r["ticker"] for r in out], ["AAA"])

    def test_empty_universe_returns_empty(self):
        self.assertEqual(self._run_with([]), [])


class TestMomentum(unittest.TestCase):
    def _history(self, start, end, n=250):
        idx = pd.date_range("2025-01-01", periods=n, freq="D")
        # Linearly rising price from start to end
        closes = [start + (end - start) * i / (n - 1) for i in range(n)]
        return pd.DataFrame({"Close": closes}, index=idx)

    def test_passes_when_above_ma_and_beating_spy(self):
        s = _scanner()
        s._history = lambda ticker, period: self._history(100, 130)
        s._spy_history = lambda: self._history(100, 105)
        stock = _stock("AAA")
        self.assertTrue(s.passes_momentum(stock))
        self.assertIn("current_price", stock)
        self.assertIn("rs_vs_spy_6m", stock)

    def test_fails_when_below_ma(self):
        s = _scanner()
        s._history = lambda ticker, period: self._history(130, 100)
        s._spy_history = lambda: self._history(100, 105)
        self.assertFalse(s.passes_momentum(_stock("AAA")))

    def test_fails_on_too_little_history(self):
        s = _scanner()
        s._history = lambda ticker, period: self._history(100, 130, n=10)
        s._spy_history = lambda: self._history(100, 105)
        self.assertFalse(s.passes_momentum(_stock("AAA")))


class TestSpyHistoryCache(unittest.TestCase):
    def test_spy_history_method_is_callable_and_cached(self):
        # Regression: an instance attribute named _spy_history once
        # shadowed this method, so every momentum check raised
        # TypeError and silently returned False.
        s = _scanner()
        calls = {"n": 0}

        class FakeTicker:
            def history(self, period):
                calls["n"] += 1
                idx = pd.date_range("2026-01-01", periods=10, freq="D")
                return pd.DataFrame({"Close": [100.0] * 10}, index=idx)

        s._ticker = lambda ticker: FakeTicker()
        first = s._spy_history()
        second = s._spy_history()
        self.assertEqual(len(first), 10)
        self.assertIs(first, second)  # cached, not re-fetched
        self.assertEqual(calls["n"], 1)


class TestValuationGates(unittest.TestCase):
    def test_passes_on_peg_alone(self):
        s = _scanner()
        stock = {"info": {"pegRatio": 1.5, "enterpriseToEbitda": 40},
                 "fcf": 0, "market_cap": 10_000_000_000}
        self.assertTrue(s.passes_valuation(stock))

    def test_passes_on_cheap_ev_ebitda(self):
        s = _scanner()
        stock = {"info": {"pegRatio": 5, "enterpriseToEbitda": 12},
                 "fcf": 0, "market_cap": 10_000_000_000, "sector": "Technology"}
        self.assertTrue(s.passes_valuation(stock))

    def test_clean_output_keeps_reporter_fields(self):
        s = _scanner()
        out = s._clean_output(_stock("AAA"))
        self.assertEqual(out["ticker"], "AAA")
        self.assertEqual(out["scores"]["moat"], 80)
        self.assertEqual(out["metrics"]["roic"], "20.0%")
        self.assertEqual(out["market_cap"], "$100.0B")
        self.assertEqual(out["valuation"]["ev_ebitda"], "20.0x")


if __name__ == "__main__":
    unittest.main()
