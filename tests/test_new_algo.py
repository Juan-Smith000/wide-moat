"""Offline tests for the new Wide Moat Score (Financial 60 + Structural 40).

No network access: these tests never call yfinance. They cover the
structural ratings table, the sector-relative margin score, the
CAGR revenue score, and the 20-F/IFRS cash-flow label fix.
"""

import json
import os
import sys
import unittest

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from scanner import EquityScanner, structural_score, STRUCTURAL_RATINGS


def _scanner():
    return EquityScanner({"min_market_cap_b": 10, "min_avg_volume_m": 5,
                          "moat_threshold": 70, "top_n": 20})


class TestStructuralRatings(unittest.TestCase):
    def test_approved_calibrations_exact(self):
        # Approved 2026-11-28: ASML 40/40, TSM 37, ADBE 20 (7/6/4/3),
        # INTU 22 (8/7/4/3), NVDA 32, V 35.
        cases = {
            "ASML": (40, {"dominance": 15, "switching": 10, "scale": 10, "intangibles": 5}),
            "TSM": (37, {"dominance": 14, "switching": 9, "scale": 10, "intangibles": 4}),
            "ADBE": (20, {"dominance": 7, "switching": 6, "scale": 4, "intangibles": 3}),
            "INTU": (22, {"dominance": 8, "switching": 7, "scale": 4, "intangibles": 3}),
            "NVDA": (32, {"dominance": 13, "switching": 8, "scale": 7, "intangibles": 4}),
            "V": (35, {"dominance": 13, "switching": 9, "scale": 9, "intangibles": 4}),
        }
        for ticker, (total, parts) in cases.items():
            got, got_parts, basis, rated = structural_score(ticker)
            self.assertEqual(got, total, ticker)
            self.assertEqual(got_parts, parts, ticker)
            self.assertTrue(rated, ticker)
            self.assertTrue(basis, ticker)

    def test_every_rating_is_in_range_and_sums(self):
        for ticker, r in STRUCTURAL_RATINGS.items():
            if ticker.startswith("_"):
                continue
            self.assertLessEqual(r["dominance"], 15, ticker)
            self.assertLessEqual(r["switching"], 10, ticker)
            self.assertLessEqual(r["scale"], 10, ticker)
            self.assertLessEqual(r["intangibles"], 5, ticker)
            self.assertEqual(
                r["dominance"] + r["switching"] + r["scale"] + r["intangibles"],
                structural_score(ticker)[0], ticker)
            self.assertTrue(r.get("basis"), ticker)

    def test_unrated_ticker_is_neutral_20(self):
        total, parts, basis, rated = structural_score("ZZZZ")
        self.assertEqual(total, 20)
        self.assertFalse(rated)
        self.assertIn("neutral", basis)

    def test_financial_plus_structural_is_100(self):
        # Weights: ROIC 15 + FCF 15 + Growth 10 + Fortress 10 + Margin 10 = 60,
        # structural max 40. A perfect company scores 100.
        s = _scanner()
        stock = {"ticker": "ASML", "info": {},
                 "roic_score": 100, "gm_score": 100, "rev_score": 100,
                 "fcf_score": 100, "bs_score": 100}
        # financial part via the same formula compute_moat_score uses
        fin = 100 * 0.15 + 100 * 0.15 + 100 * 0.10 + 100 * 0.10 + 100 * 0.10
        self.assertEqual(fin, 60.0)
        self.assertEqual(fin + structural_score("ASML")[0], 100.0)


class TestSectorRelativeMargin(unittest.TestCase):
    def test_hardware_is_not_punished_for_being_hardware(self):
        s = _scanner()
        # ASML ~54% gross margin is top-tier for semiconductor equipment
        self.assertGreaterEqual(
            s._score_gross_margin(0.54, "Technology",
                                  "Semiconductor Equipment & Materials"), 70.0)
        # TSM ~66% vs semiconductor benchmark
        self.assertGreaterEqual(
            s._score_gross_margin(0.66, "Technology", "Semiconductors"), 70.0)
        # Adobe ~89% still scores high, but not by beating hardware on absolutes
        self.assertGreaterEqual(
            s._score_gross_margin(0.89, "Technology",
                                  "Software - Application"), 85.0)

    def test_low_margin_scores_low(self):
        s = _scanner()
        self.assertLess(s._score_gross_margin(0.20, "Technology",
                                              "Semiconductors"), 50.0)


class TestCagrRevenue(unittest.TestCase):
    def test_cagr_from_revenue_series(self):
        s = _scanner()
        # Revenue doubling over 4 years = ~19% CAGR.
        # Columns are in yfinance order: most recent first.
        df = pd.DataFrame(
            [[200.0, 175.0, 145.0, 120.0, 100.0]],
            index=["Total Revenue"])
        growth, _ = s._calc_revenue_metrics(df)
        self.assertAlmostEqual(growth, 2.0 ** 0.25 - 1, places=3)

    def test_fast_growth_scores_high(self):
        s = _scanner()
        self.assertGreater(s._score_revenue(0.25, 0.8), 85.0)
        self.assertLess(s._score_revenue(0.05, 0.8), 50.0)


class TestForeignFilerCashFlow(unittest.TestCase):
    def test_asml_ocf_label_is_found(self):
        # 20-F/IFRS label: "Cash Flow From Continuing Operating Activities"
        s = _scanner()
        cf = pd.DataFrame(
            [[12_658_500_000.0], [-1_631_200_000.0]],
            index=["Cash Flow From Continuing Operating Activities",
                   "Capital Expenditure"])
        fin = pd.DataFrame([[32_667_300_000.0]], index=["Total Revenue"])
        fcf, margin = s._calc_fcf(cf, fin)
        self.assertIsNotNone(fcf)
        self.assertAlmostEqual(fcf, 12_658_500_000.0 - 1_631_200_000.0)
        self.assertIsNotNone(margin)

    def test_purchase_of_ppe_capex_label(self):
        s = _scanner()
        cf = pd.DataFrame(
            [[10_000_000.0], [-2_000_000.0]],
            index=["Operating Cash Flow", "Purchase Of PPE"])
        fin = pd.DataFrame([[20_000_000.0]], index=["Total Revenue"])
        fcf, _ = s._calc_fcf(cf, fin)
        self.assertAlmostEqual(fcf, 8_000_000.0)


class TestFxConversion(unittest.TestCase):
    def test_same_currency_is_1(self):
        self.assertEqual(_scanner()._fx_rate("USD", "USD"), 1.0)
        self.assertEqual(_scanner()._fx_rate(None, "USD"), 1.0)


if __name__ == "__main__":
    unittest.main()
