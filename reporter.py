"""
Report generator — formats scanner output to terminal, JSON, HTML, or Markdown.
"""

import json
import logging
from datetime import datetime
from typing import Optional

logger = logging.getLogger(__name__)


TERMINAL_WIDTH = 100


def _bar(score: Optional[float], width: int = 20) -> str:
    if score is None:
        return "?" * width
    filled = int((score / 100) * width)
    return "█" * filled + "░" * (width - filled)


def _score_color(score: float) -> str:
    """Return ANSI color for terminal output."""
    if score >= 80:
        return "\033[92m"   # bright green
    if score >= 65:
        return "\033[93m"   # yellow
    return "\033[91m"       # red


RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
CYAN = "\033[96m"
WHITE = "\033[97m"


def print_terminal_report(results: list[dict], run_timestamp: str) -> None:
    sep = "─" * TERMINAL_WIDTH

    print(f"\n{BOLD}{'═' * TERMINAL_WIDTH}{RESET}")
    print(f"{BOLD}{CYAN}  EQUITY SCANNER — BUYING OPPORTUNITIES{RESET}")
    print(f"{DIM}  Run: {run_timestamp}  |  Top {len(results)} Qualifying Stocks{RESET}")
    print(f"{BOLD}{'═' * TERMINAL_WIDTH}{RESET}\n")

    for rank, stock in enumerate(results, 1):
        scores = stock["scores"]
        metrics = stock["metrics"]
        valuation = stock["valuation"]
        momentum = stock["momentum"]
        components = stock["moat_components"]

        final = scores["final"]
        color = _score_color(final)

        print(f"{BOLD}#{rank:02d}  {WHITE}{stock['ticker']:<6}{RESET}  {stock['name']}")
        print(f"     {DIM}{stock['sector']}  |  Market Cap: {stock['market_cap']}  |  Price: ${stock['current_price']}{RESET}")
        print()

        # Score bars
        print(f"     {BOLD}FINAL SCORE  {color}{final:5.1f}/100{RESET}   {color}{_bar(final, 30)}{RESET}")
        print(f"     Moat        {scores['moat']:5.1f}/100   {_bar(scores['moat'])}")
        print(f"     Valuation   {scores['valuation']:5.1f}/100   {_bar(scores['valuation'])}")
        print(f"     Momentum    {scores['momentum']:5.1f}/100   {_bar(scores['momentum'])}")
        print()

        # Metrics table
        print(f"     {BOLD}Fundamentals{RESET}")
        print(f"     {'ROIC':<25} {metrics['roic']:<12}  {'Gross Margin':<20} {metrics['gross_margin']}")
        print(f"     {'Revenue Growth (avg)':<25} {metrics['revenue_growth_3y_avg']:<12}  {'FCF Margin':<20} {metrics['fcf_margin']}")
        print(f"     {'Net Debt / EBITDA':<25} {metrics['net_debt_ebitda']}")
        print()

        print(f"     {BOLD}Valuation{RESET}")
        print(f"     {'FCF Yield':<25} {str(valuation['fcf_yield'])+'%' if valuation.get('fcf_yield') else 'N/A':<12}  {'PEG Ratio':<20} {valuation['peg_ratio'] or 'N/A'}")
        print(f"     {'EV/EBITDA':<25} {valuation['ev_ebitda']}")
        print()

        print(f"     {BOLD}Momentum{RESET}")
        print(f"     {'vs 200-day MA':<25} {momentum['price_vs_ma200_pct']:<12}  {'RS vs SPY 6m':<20} {momentum['rs_vs_spy_6m']}")
        print()

        print(f"     {BOLD}Moat Components{RESET}  (Financial {scores.get('financial')} /60  ·  Structural {scores.get('structural')} /40)")
        struct = stock.get("structural", {})
        if struct:
            parts = struct.get("parts") or {}
            print(f"     {DIM}Structural: dominance {parts.get('dominance')}/15 · switching {parts.get('switching')}/10 · "
                  f"scale {parts.get('scale')}/10 · intangibles {parts.get('intangibles')}/5 — {struct.get('basis','')}{RESET}")
            print(f"     {DIM}Note: structural scores are curated judgment, not computed from filings.{RESET}")
        print(f"     {BOLD}Financial Components{RESET}  (ROIC {components['roic_score']}  ·  GrossMargin {components['gross_margin_score']}  "
              f"·  Revenue {components['revenue_score']}  ·  FCF {components['fcf_score']}  ·  BS {components['balance_sheet_score']})")
        print(f"\n     {sep}\n")

    print(f"{DIM}  ⚠  Not investment advice. Data via yfinance. Always do your own due diligence.{RESET}\n")


def generate_json_report(results: list[dict], run_timestamp: str) -> str:
    output = {
        "generated_at": run_timestamp,
        "count": len(results),
        "disclaimer": "Not investment advice. For research purposes only.",
        "stocks": results,
    }
    return json.dumps(output, indent=2)


def generate_markdown_report(results: list[dict], run_timestamp: str) -> str:
    lines = [
        "# Equity Scanner — Buying Opportunities",
        f"**Generated:** {run_timestamp}  ",
        f"**Stocks:** {len(results)} qualifying  ",
        "",
        "> ⚠️ Not investment advice. For research purposes only.",
        "",
    ]

    for rank, s in enumerate(results, 1):
        scores = s["scores"]
        m = s["metrics"]
        v = s["valuation"]
        mo = s["momentum"]
        c = s["moat_components"]

        lines += [
            f"## #{rank} {s['ticker']} — {s['name']}",
            f"**{s['sector']}** | Market Cap: {s['market_cap']} | Price: ${s['current_price']}",
            "",
            f"| Score Type | Score |",
            f"|---|---|",
            f"| 🏆 Final | **{scores['final']}/100** |",
            f"| Moat | {scores['moat']}/100 |",
            f"| Valuation | {scores['valuation']}/100 |",
            f"| Momentum | {scores['momentum']}/100 |",
            "",
            f"**Fundamentals**",
            f"| Metric | Value |",
            f"|---|---|",
            f"| ROIC | {m['roic']} |",
            f"| Gross Margin | {m['gross_margin']} |",
            f"| Revenue Growth | {m['revenue_growth_3y_avg']} |",
            f"| FCF Margin | {m['fcf_margin']} |",
            f"| Net Debt/EBITDA | {m['net_debt_ebitda']} |",
            "",
            f"**Valuation:** FCF Yield {v['fcf_yield']}% · PEG {v['peg_ratio']} · EV/EBITDA {v['ev_ebitda']}",
            f"**Momentum:** vs 200MA {mo['price_vs_ma200_pct']} · RS vs SPY {mo['rs_vs_spy_6m']}",
            "",
            f"**Moat Breakdown:** ROIC {c['roic_score']} · GrossMargin {c['gross_margin_score']} · Revenue {c['revenue_score']} · FCF {c['fcf_score']} · BalanceSheet {c['balance_sheet_score']}",
            "",
            "---",
            "",
        ]

    return "\n".join(lines)


def generate_html_report(results: list[dict], run_timestamp: str) -> str:
    rows = ""
    for rank, s in enumerate(results, 1):
        sc = s["scores"]
        m = s["metrics"]
        v = s["valuation"]
        mo = s["momentum"]
        f = sc["final"]
        color = "#22c55e" if f >= 80 else "#eab308" if f >= 65 else "#ef4444"

        rows += f"""
        <tr>
          <td class="rank">#{rank}</td>
          <td><strong>{s['ticker']}</strong><br><small>{s['name']}</small></td>
          <td><small>{s['sector']}</small></td>
          <td>{s['market_cap']}</td>
          <td>${s['current_price']}</td>
          <td style="color:{color};font-weight:700">{f}</td>
          <td>{sc['moat']}</td>
          <td>{sc['valuation']}</td>
          <td>{sc['momentum']}</td>
          <td>{m['roic']}</td>
          <td>{m['gross_margin']}</td>
          <td>{m['revenue_growth_3y_avg']}</td>
          <td>{m['fcf_margin']}</td>
          <td>{v['fcf_yield']}%</td>
          <td>{v['peg_ratio'] or 'N/A'}</td>
          <td>{v['ev_ebitda']}</td>
          <td>{mo['price_vs_ma200_pct']}</td>
          <td>{mo['rs_vs_spy_6m']}</td>
        </tr>"""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<title>Equity Scanner Report — {run_timestamp}</title>
<style>
  body {{ font-family: -apple-system, sans-serif; background: #0f172a; color: #e2e8f0; padding: 2rem; }}
  h1 {{ color: #38bdf8; margin-bottom: 0.25rem; }}
  p.sub {{ color: #64748b; font-size: 0.85rem; margin-top: 0; }}
  .warn {{ background: #7c2d12; border-left: 3px solid #f97316; padding: 0.5rem 1rem; font-size: 0.8rem; margin-bottom: 1.5rem; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 0.8rem; }}
  th {{ background: #1e293b; color: #94a3b8; padding: 0.5rem 0.75rem; text-align: left; border-bottom: 1px solid #334155; white-space: nowrap; }}
  td {{ padding: 0.5rem 0.75rem; border-bottom: 1px solid #1e293b; vertical-align: top; }}
  tr:hover td {{ background: #1e293b; }}
  .rank {{ color: #64748b; font-weight: 700; }}
  small {{ color: #64748b; }}
</style>
</head>
<body>
<h1>📊 Equity Scanner — Buying Opportunities</h1>
<p class="sub">Generated: {run_timestamp} · {len(results)} qualifying stocks</p>
<div class="warn">⚠️ Not investment advice. For research use only. Data via yfinance.</div>
<table>
  <thead><tr>
    <th>Rank</th><th>Ticker</th><th>Sector</th><th>Mkt Cap</th><th>Price</th>
    <th>Final</th><th>Moat</th><th>Val</th><th>Mom</th>
    <th>ROIC</th><th>Gross Mgn</th><th>Rev Grwth</th><th>FCF Mgn</th>
    <th>FCF Yld</th><th>PEG</th><th>EV/EBITDA</th><th>vs MA200</th><th>RS SPY</th>
  </tr></thead>
  <tbody>{rows}</tbody>
</table>
</body>
</html>"""
