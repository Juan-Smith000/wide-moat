# Sample Scan — 27 November 2026

A real run of the scanner, on 5 tickers, so you can see what the output
looks like without running a full scan. Data via yfinance, generated
2026-11-27 23:43 UTC. Not investment advice.

## Command

```bash
python main.py --tickers AAPL,MSFT,V,MA,NOW --output markdown
```

Run time: ~9 seconds.

## How the 5 tickers flowed through the filters

| Stage | Stocks left | Dropped |
|---|---|---|
| Universe (market cap ≥ $10B, avg volume ≥ 5M) | 4 | MA — avg volume below 5M |
| Moat score ≥ 70 | 4 | — |
| Valuation (FCF yield ≥ 3%, or PEG < 2, or EV/EBITDA below sector cutoff) | 3 | AAPL — FCF yield 2.61%, PEG 3.94, EV/EBITDA 30.6x |
| Momentum (above 200-day MA and beating SPY over 6m) | 2 | NOW — price 17.9% below its 200-day MA, RS vs SPY −28.7% |
| **Qualifying** | **2** | |

## Result

# Equity Scanner — Buying Opportunities
**Generated:** 2026-11-27 23:43:02  
**Stocks:** 2 qualifying  

> ⚠️ Not investment advice. For research purposes only.

## #1 V — Visa Inc.
**Financial Services** | Market Cap: $801.5B | Price: $429.56

| Score Type | Score |
|---|---|
| 🏆 Final | **78.7/100** |
| Moat | 89.5/100 |
| Valuation | 43.1/100 |
| Momentum | 100/100 |

**Fundamentals**
| Metric | Value |
|---|---|
| ROIC | 36.3% |
| Gross Margin | 97.7% |
| Revenue Growth | 12.0% |
| FCF Margin | 48.1% |
| Net Debt/EBITDA | 0.3x |

**Valuation:** FCF Yield 2.8% · PEG 1.96 · EV/EBITDA 25.0x
**Momentum:** vs 200MA +22.8% · RS vs SPY +36.6%

**Moat Breakdown:** ROIC 100.0 · GrossMargin 100.0 · Revenue 55.0 · FCF 100.0 · BalanceSheet 85.0

---

## #2 MSFT — Microsoft Corporation
**Technology** | Market Cap: $3660.0B | Price: $492.85

| Score Type | Score |
|---|---|
| 🏆 Final | **67.6/100** |
| Moat | 76.7/100 |
| Valuation | 46.8/100 |
| Momentum | 76.4/100 |

**Fundamentals**
| Metric | Value |
|---|---|
| ROIC | 22.6% |
| Gross Margin | 67.7% |
| Revenue Growth | 16.1% |
| FCF Margin | 20.2% |
| Net Debt/EBITDA | 0.3x |

**Valuation:** FCF Yield 1.8% · PEG 1.56 · EV/EBITDA 18.1x
**Momentum:** vs 200MA +11.1% · RS vs SPY +10.4%

**Moat Breakdown:** ROIC 85.0 · GrossMargin 70.0 · Revenue 66.0 · FCF 80.0 · BalanceSheet 85.0

---

## Notes

- The same 5-ticker run was repeated twice (23:42 and 23:43 UTC) and
  produced identical rankings and scores.
- The first run of the day took 2m16s because yfinance's `info`
  endpoint timed out twice (30s each) and the retry logic kicked in;
  subsequent runs took 7–9s. The retry + in-memory cache added in
  this update is what keeps a transient timeout from killing a scan.
- A full scan over the built-in 95-ticker universe was also run the
  same evening (23:43 UTC, ~75s): 95 → 38 → 11 → 8 → 4 qualifying
  (V, META, MSFT, ANET). See
  [`full-scan-2026-11-27.md`](full-scan-2026-11-27.md).
