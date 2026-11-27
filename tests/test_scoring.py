"""Offline tests for the pure scoring functions in scanner.py.

No network access: these tests never call yfinance. They cover the
score bands and the valuation / final-score gates only. A live end-to-end
scan (scanner.run()) still requires network access to yfinance.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from scanner import EquityScanner


def _scanner():
    return EquityScanner({"min_market_cap_b": 10, "min_avg_volume_m": 5,
                          "moat_threshold": 70, "top_n": 20})


class TestScoreBands(unittest.TestCase):
    def test_roic_bands(self):
        s = _scanner()
        self.assertEqual(s._score_roic(0.35), 100.0)
        self.assertEqual(s._score_roic(0.20), 85.0)
        self.assertEqual(s._score_roic(0.15), 70.0)
        self.assertEqual(s._score_roic(0.04), 10.0)
        self.assertEqual(s._score_roic(None), 30.0)

    def test_gross_margin_is_sector_adjusted(self):
        s = _scanner()
        # 0.60 gross margin beats the 0.60 Technology benchmark at ratio 1.0
        self.assertEqual(s._score_gross_margin(0.60, "Technology"), 70.0)
        self.assertEqual(s._score_gross_margin(None, "Technology"), 40.0)

    def test_fcf_bands(self):
        s = _scanner()
        self.assertEqual(s._score_fcf(1_000_000, 0.30), 100.0)
        self.assertEqual(s._score_fcf(1_000_000, 0.10), 60.0)
        self.assertEqual(s._score_fcf(-1, 0.10), 10.0)
        self.assertEqual(s._score_fcf(None, None), 30.0)

    def test_balance_sheet_bands(self):
        s = _scanner()
        self.assertEqual(s._score_balance_sheet(-0.5), 100.0)  # net cash
        self.assertEqual(s._score_balance_sheet(1.5), 70.0)
        self.assertEqual(s._score_balance_sheet(5.0), 20.0)
        self.assertEqual(s._score_balance_sheet(None), 50.0)


class TestValuationAndFinalScore(unittest.TestCase):
    def test_passes_valuation_on_fcf_yield(self):
        s = _scanner()
        stock = {"info": {}, "fcf": 400_000_000, "market_cap": 10_000_000_000}
        self.assertTrue(s.passes_valuation(stock))  # 4% FCF yield >= 3%

    def test_fails_valuation_when_nothing_passes(self):
        s = _scanner()
        stock = {"info": {"pegRatio": 5, "enterpriseToEbitda": 40},
                 "fcf": 100_000_000, "market_cap": 10_000_000_000}
        self.assertFalse(s.passes_valuation(stock))

    def test_final_score_is_weighted_moat_valuation_momentum(self):
        s = _scanner()
        stock = {"moat_score": 80, "fcf_yield": 4.0, "peg_ratio": 1.0,
                 "ev_ebitda": 20, "rs_vs_spy_6m": 5.0,
                 "price_vs_ma200_pct": 10.0}
        out = s.compute_final_score(stock)
        self.assertTrue(0 <= out["final_score"] <= 100)
        # Higher moat must raise the final score, all else equal
        higher = s.compute_final_score(dict(stock, moat_score=90))
        self.assertGreater(higher["final_score"], out["final_score"])


if __name__ == "__main__":
    unittest.main()
