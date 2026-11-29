#!/usr/bin/env python3
"""Generate app/data/scan.json — moat-ranked stocks for the web app.

Moat-only ranking (no valuation/momentum filters): the app is a
research tool, not a buy list. Run:
  python scripts/generate_app_data.py --tickers ASML,TSM,ADBE,INTU,V,NVDA
  python scripts/generate_app_data.py   # full top-100 universe (slow)
"""
import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import yfinance as yf
from scanner import EquityScanner, UNIVERSE_TICKERS


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tickers", help="comma-separated tickers (default: full universe)")
    ap.add_argument("--out", default="app/data/scan.json")
    args = ap.parse_args()

    tickers = [t.strip().upper() for t in args.tickers.split(",")] if args.tickers else list(UNIVERSE_TICKERS)
    s = EquityScanner({"min_market_cap_b": 10, "min_avg_volume_m": 5, "moat_threshold": 0, "top_n": 200})
    rows = []
    for sym in tickers:
        try:
            t = yf.Ticker(sym)
            info = t.info
            stock = {"ticker": sym, "name": info.get("longName", sym),
                     "sector": info.get("sector", "Unknown"),
                     "industry": info.get("industry", "Unknown"),
                     "market_cap": info.get("marketCap", 0),
                     "avg_volume": info.get("averageVolume", 0), "info": info}
            out = s.compute_moat_score(stock)
            # price for the app hero
            try:
                hist = t.history(period="1y")
                closes = [round(float(c), 2) for c in hist["Close"].tolist()]
                dates = [d.strftime("%Y-%m-%d") for d in hist.index]
            except Exception:
                closes, dates = [], []
            clean = s._clean_output({**out, "current_price": closes[-1] if closes else None,
                                     "valuation_score": None, "momentum_score": None,
                                     "final_score": out.get("moat_score"),
                                     "fcf_yield": None, "peg_ratio": None, "ev_ebitda": None,
                                     "price_vs_ma200_pct": None, "rs_vs_spy_6m": None})
            clean["price_history"] = {"dates": dates, "closes": closes}
            clean["dividends"] = []
            try:
                divs = t.dividends
                if divs is not None and not divs.empty:
                    clean["dividends"] = [{"date": d.strftime("%Y-%m-%d"), "amount": round(float(v), 4)}
                                          for d, v in divs.tail(12).items()]
            except Exception:
                pass
            rows.append(clean)
            print(f"{sym}: moat {out.get('moat_score')} (fin {out.get('financial_score')} + struct {out.get('structural_score')})")
        except Exception as e:
            print(f"{sym}: FAILED {e}")
    rows.sort(key=lambda r: (r["scores"]["moat"] or 0), reverse=True)
    payload = {"generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
               "count": len(rows),
               "method": "Wide Moat Score = Financial 60 (ROIC 15, FCF 15, Growth 10, Fortress 10, Margin 10 sector-relative) + Structural 40 (dominance 15, switching 10, scale 10, intangibles 5, curated judgment).",
               "disclaimer": "Not investment advice. For research purposes only.",
               "stocks": rows}
    out_path = Path(__file__).resolve().parent.parent / args.out
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2))
    print(f"Wrote {out_path} ({len(rows)} stocks)")


if __name__ == "__main__":
    main()
