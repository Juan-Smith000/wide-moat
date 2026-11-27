"""Offline tests for reporter.py output formats.

No network access: the fixture is a cleaned stock dict (the shape
scanner._clean_output() returns), built directly in this file.
"""

import io
import json
import os
import sys
import unittest
from contextlib import redirect_stdout

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from reporter import (
    _bar,
    generate_html_report,
    generate_json_report,
    generate_markdown_report,
    print_terminal_report,
)


def _cleaned(ticker="AAPL", final=87.3):
    return {
        "ticker": ticker, "name": "Apple Inc.", "sector": "Technology",
        "market_cap": "$3,200.0B", "current_price": 213.5,
        "metrics": {"roic": "34.2%", "gross_margin": "43.5%",
                    "revenue_growth_3y_avg": "8.2%", "fcf_margin": "26.1%",
                    "net_debt_ebitda": "-1.2x"},
        # fcf_yield is a plain number here — reporters append "%".
        # (Regression: _clean_output once shipped "3.8%", so every
        # report rendered "3.8%%".)
        "valuation": {"fcf_yield": "3.8", "peg_ratio": 1.4,
                      "ev_ebitda": "22.1x"},
        "momentum": {"price_vs_ma200_pct": "+11.2%",
                     "rs_vs_spy_6m": "+4.8%"},
        "scores": {"moat": 91.0, "valuation": 79.5, "momentum": 88.2,
                   "final": final},
        "moat_components": {"roic_score": 100.0, "gross_margin_score": 70.0,
                            "revenue_score": 60.0, "fcf_score": 100.0,
                            "balance_sheet_score": 100.0},
    }


TS = "2026-11-27 12:00:00"


class TestBar(unittest.TestCase):
    def test_full_and_empty(self):
        self.assertEqual(_bar(100.0, 4), "████")
        self.assertEqual(_bar(0.0, 4), "░░░░")
        self.assertEqual(_bar(50.0, 4), "██░░")

    def test_none_is_question_marks(self):
        self.assertEqual(_bar(None, 4), "????")


class TestJsonReport(unittest.TestCase):
    def test_round_trips_and_counts(self):
        results = [_cleaned("AAPL"), _cleaned("MSFT", final=72.1)]
        parsed = json.loads(generate_json_report(results, TS))
        self.assertEqual(parsed["generated_at"], TS)
        self.assertEqual(parsed["count"], 2)
        self.assertEqual([s["ticker"] for s in parsed["stocks"]],
                         ["AAPL", "MSFT"])
        self.assertIn("Not investment advice", parsed["disclaimer"])

    def test_empty_results(self):
        parsed = json.loads(generate_json_report([], TS))
        self.assertEqual(parsed["count"], 0)
        self.assertEqual(parsed["stocks"], [])


class TestMarkdownReport(unittest.TestCase):
    def test_contains_rank_score_and_metrics(self):
        md = generate_markdown_report([_cleaned()], TS)
        self.assertIn("#1 AAPL — Apple Inc.", md)
        self.assertIn("**87.3/100**", md)
        self.assertIn("| ROIC | 34.2% |", md)
        self.assertIn("FCF Yield 3.8%", md)
        self.assertNotIn("%%", md)
        self.assertIn("Not investment advice", md)
        self.assertIn(TS, md)

    def test_empty_results_still_renders_header(self):
        md = generate_markdown_report([], TS)
        self.assertIn("**Stocks:** 0 qualifying", md)


class TestHtmlReport(unittest.TestCase):
    def test_is_a_table_with_all_rows(self):
        html = generate_html_report([_cleaned("AAPL"), _cleaned("MSFT")], TS)
        self.assertIn("<!DOCTYPE html>", html)
        self.assertIn("AAPL", html)
        self.assertIn("MSFT", html)
        self.assertIn("87.3", html)
        self.assertIn(TS, html)
        self.assertEqual(html.count("<tr>"), 3)  # header + 2 rows

    def test_high_score_is_green_low_is_red(self):
        green = generate_html_report([_cleaned(final=90.0)], TS)
        red = generate_html_report([_cleaned(final=50.0)], TS)
        self.assertIn("#22c55e", green)
        self.assertIn("#ef4444", red)


class TestTerminalReport(unittest.TestCase):
    def test_prints_ticker_scores_and_disclaimer(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            print_terminal_report([_cleaned()], TS)
        out = buf.getvalue()
        self.assertIn("AAPL", out)
        self.assertIn("87.3/100", out)
        self.assertIn("Apple Inc.", out)
        self.assertIn("Not investment advice", out)

    def test_empty_results_prints_header_only(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            print_terminal_report([], TS)
        self.assertIn("Top 0 Qualifying Stocks", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
