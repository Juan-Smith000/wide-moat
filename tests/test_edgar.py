"""Offline tests for the SEC EDGAR 10-year data source (edgar.py)
and the two scoring fixes it enables (standard ROIC, growth
durability as positive years).

No network access: every test builds its companyfacts dict in code.
"""

import os
import sys
import unittest

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import edgar
from edgar import annual_series, merged_series, extract_annuals
from scanner import EquityScanner


def _entry(val, end, fy=None, form="10-K", filed="2024-01-01", fp="FY"):
    return {"val": val, "end": end, "fy": fy if fy is not None else int(end[:4]),
            "form": form, "filed": filed, "fp": fp, "accn": "x", "start": end}


def _facts():
    """Minimal companyfacts for a fake filer, 2016-2025.

    Deliberately includes the Adobe trap: an entry whose ``fy`` field
    (2025) does not match its period end (2023-12-31). The fiscal
    year must come from ``end``, not ``fy``.
    """
    def series(tag_values):
        return {"units": {"USD": [
            _entry(v, f"{y}-12-31", fy=fy) for (y, v, fy) in tag_values]}}

    rev = [(2016, 100, 2016), (2017, 120, 2017), (2018, 110, 2018),
           (2019, 140, 2019), (2020, 170, 2020), (2021, 200, 2021),
           (2022, 240, 2022), (2023, 280, 2023), (2024, 320, 2024),
           (2025, 360, 2025)]
    # fy-shift trap: the 2023 value is also filed with fy=2025
    rev_trap = _entry(280, "2023-12-31", fy=2025, filed="2026-01-15")
    facts = {"facts": {"us-gaap": {
        "Revenues": series(rev),
        # No GrossProfit tag: gross must fall back to revenue - COGS.
        "CostOfGoodsSold": series([(y, round(v * 0.4), y) for y, v, _ in rev]),
        "OperatingIncomeLoss": series([(y, round(v * 0.3), y) for y, v, _ in rev]),
        "Assets": series([(y, 500 + 10 * y, y) for y, _, _ in rev]),
        "LiabilitiesCurrent": series([(y, 100, y) for y, _, _ in rev]),
        "StockholdersEquity": series([(y, 300, y) for y, _, _ in rev]),
        "LongTermDebt": series([(y, 50, y) for y, _, _ in rev]),
        "CashAndCashEquivalentsAtCarryingValue": series([(y, 40, y) for y, _, _ in rev]),
        "NetCashProvidedByUsedInOperatingActivities": series(
            [(y, round(v * 0.35), y) for y, v, _ in rev]),
        "PaymentsToAcquirePropertyPlantAndEquipment": series(
            [(y, round(v * 0.05), y) for y, v, _ in rev]),
    }}}
    facts["facts"]["us-gaap"]["Revenues"]["units"]["USD"].append(rev_trap)
    return facts


class TestAnnualSeries(unittest.TestCase):
    def test_fiscal_year_comes_from_end_date_not_fy_field(self):
        facts = _facts()
        s = annual_series(facts, "us-gaap", "Revenues")
        # The trap entry (fy=2025, end 2023-12-31, val 280) must land
        # in 2023, not overwrite 2025 (360).
        self.assertEqual(s[2023], 280)
        self.assertEqual(s[2025], 360)
        self.assertEqual(len(s), 10)

    def test_latest_filed_10k_wins_per_year(self):
        facts = _facts()
        # Restatement: a later-filed 10-K revises 2024 revenue to 330.
        facts["facts"]["us-gaap"]["Revenues"]["units"]["USD"].append(
            _entry(330, "2024-12-31", fy=2024, filed="2025-06-01"))
        s = annual_series(facts, "us-gaap", "Revenues")
        self.assertEqual(s[2024], 330)

    def test_quarterly_entries_ignored(self):
        facts = _facts()
        facts["facts"]["us-gaap"]["Revenues"]["units"]["USD"].append(
            _entry(999, "2024-03-31", fy=2024, form="10-Q", filed="2024-05-01", fp="Q1"))
        s = annual_series(facts, "us-gaap", "Revenues")
        self.assertEqual(s[2024], 320)


class TestExtractAnnuals(unittest.TestCase):
    def test_gross_profit_falls_back_to_revenue_minus_cogs(self):
        data = extract_annuals("TEST", facts=_facts())
        self.assertIsNotNone(data)
        # 2025: revenue 360 - COGS 144 = 216
        self.assertAlmostEqual(data["gross"][2025], 216)
        self.assertEqual(data["years"], list(range(2016, 2026)))

    def test_debt_sums_long_term_and_current(self):
        data = extract_annuals("TEST", facts=_facts())
        self.assertAlmostEqual(data["debt"][2025], 50)

    def test_fewer_than_five_revenue_years_returns_none(self):
        facts = _facts()
        facts["facts"]["us-gaap"]["Revenues"]["units"]["USD"] = \
            facts["facts"]["us-gaap"]["Revenues"]["units"]["USD"][:3]
        self.assertIsNone(extract_annuals("TEST", facts=facts))

    def test_tag_merge_prefers_first_candidate_per_year(self):
        facts = _facts()
        # Add a second revenue tag that only covers 2016.
        facts["facts"]["us-gaap"]["RevenueFromContractWithCustomerExcludingAssessedTax"] = {
            "units": {"USD": [_entry(100, "2016-12-31", fy=2016)]}}
        s = merged_series(facts, edgar.TAG_CANDIDATES["revenue"])
        self.assertEqual(s[2016], 100)
        self.assertEqual(s[2025], 360)


class TestStandardRoic(unittest.TestCase):
    def _scanner(self):
        return EquityScanner({"min_market_cap_b": 10, "min_avg_volume_m": 5,
                              "moat_threshold": 0, "top_n": 20})

    def test_roic_uses_equity_plus_debt_minus_cash(self):
        # One year: EBIT 100, tax 21% -> NOPAT 79.
        # Equity 200 + debt 50 - cash 40 = invested 210 -> ROIC 37.6%.
        # Old denominator (assets 500 - current liab 100 = 400) would
        # give 19.8% — the bug this fix addresses.
        s = self._scanner()
        fin = pd.DataFrame(
            [[100.0], [200.0], [50.0], [40.0]],
            index=["Operating Income", "Total Equity", "Total Debt", "Cash"])
        bs = pd.DataFrame([[500.0], [100.0]],
                          index=["Total Assets", "Current Liabilities"])
        self.assertAlmostEqual(s._calc_roic({}, fin, bs), 79 / 210, places=3)

    def test_roic_winsorized_at_100_percent(self):
        # Tiny invested capital (buyback-distorted equity) must not
        # produce a 241% ROIC that dominates the 10-year average.
        s = self._scanner()
        fin = pd.DataFrame(
            [[100.0, 100.0], [1.0, 200.0], [0.0, 50.0], [0.0, 40.0]],
            index=["Operating Income", "Total Equity", "Total Debt", "Cash"])
        bs = pd.DataFrame([[500.0, 500.0], [100.0, 100.0]],
                          index=["Total Assets", "Current Liabilities"])
        # Year 1 capped at 1.0, year 2 at 79/210; average ~0.688.
        self.assertAlmostEqual(s._calc_roic({}, fin, bs), (1.0 + 79 / 210) / 2, places=3)

    def test_roic_falls_back_without_invested_capital_rows(self):
        s = self._scanner()
        fin = pd.DataFrame([[100.0]], index=["Operating Income"])
        bs = pd.DataFrame([[500.0], [100.0]],
                          index=["Total Assets", "Current Liabilities"])
        self.assertAlmostEqual(s._calc_roic({}, fin, bs), 79 / 400, places=3)


class TestGrowthDurability(unittest.TestCase):
    def _scanner(self):
        return EquityScanner({"min_market_cap_b": 10, "min_avg_volume_m": 5,
                              "moat_threshold": 0, "top_n": 20})

    def test_consistency_is_fraction_of_positive_years(self):
        # Revenue: 100, 120, 110 (down), 140 — 2 of 3 years positive.
        s = self._scanner()
        df = pd.DataFrame([[140.0, 110.0, 120.0, 100.0]], index=["Total Revenue"])
        _, consistency = s._calc_revenue_metrics(df)
        self.assertAlmostEqual(consistency, 2 / 3, places=3)

    def test_cyclical_grower_is_not_scored_near_zero(self):
        # TSM-style: two down years among strong growth years.
        # Old std/mean consistency was ~0.05; positive-years is 7/9.
        s = self._scanner()
        revs = [100, 115, 130, 125, 145, 170, 210, 250, 240, 290]
        df = pd.DataFrame([list(reversed(revs))], index=["Total Revenue"])
        _, consistency = s._calc_revenue_metrics(df)
        self.assertAlmostEqual(consistency, 7 / 9, places=3)


if __name__ == "__main__":
    unittest.main()
