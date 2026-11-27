#!/usr/bin/env python3
"""
equity-scanner — CLI entrypoint

Usage:
  python main.py                          # run with defaults, print to terminal
  python main.py --output json            # output JSON
  python main.py --output markdown        # output Markdown
  python main.py --output html > out.html # output HTML
  python main.py --config config/custom.json
  python main.py --tickers AAPL,MSFT,V   # quick run on a few tickers
  python main.py --save results/          # auto-save all formats to directory

Environment variables (override config):
  SCANNER_TOP_N          number of top stocks to return (default 20)
  SCANNER_MOAT_THRESHOLD minimum moat score 0-100 (default 70)
  SCANNER_TICKERS        comma-separated ticker list (overrides default universe)
  SCANNER_OUTPUT_FORMAT  terminal|json|markdown|html
  SCANNER_SAVE_DIR       directory to save output files
"""

import argparse
import json
import logging
import os
import sys
from datetime import datetime
from pathlib import Path

from scanner import EquityScanner
from reporter import (
    print_terminal_report,
    generate_json_report,
    generate_markdown_report,
    generate_html_report,
)


def setup_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s  %(levelname)-7s  %(message)s",
        datefmt="%H:%M:%S",
    )


def load_config(config_path: str | None) -> dict:
    defaults = {
        "min_market_cap_b": 10,
        "min_avg_volume_m": 5,
        "moat_threshold": 70,
        "top_n": 20,
    }

    if config_path and Path(config_path).exists():
        with open(config_path) as f:
            user_config = json.load(f)
        defaults.update(user_config)

    # Environment variable overrides
    if os.getenv("SCANNER_TOP_N"):
        defaults["top_n"] = int(os.getenv("SCANNER_TOP_N"))
    if os.getenv("SCANNER_MOAT_THRESHOLD"):
        defaults["moat_threshold"] = float(os.getenv("SCANNER_MOAT_THRESHOLD"))
    if os.getenv("SCANNER_TICKERS"):
        defaults["tickers"] = [t.strip() for t in os.getenv("SCANNER_TICKERS").split(",")]

    return defaults


def save_outputs(results: list[dict], ts: str, save_dir: str) -> None:
    path = Path(save_dir)
    path.mkdir(parents=True, exist_ok=True)
    slug = ts.replace(":", "-").replace(" ", "_")

    (path / f"report_{slug}.json").write_text(generate_json_report(results, ts))
    (path / f"report_{slug}.md").write_text(generate_markdown_report(results, ts))
    (path / f"report_{slug}.html").write_text(generate_html_report(results, ts))

    print(f"\nSaved reports to {path}/report_{slug}.[json|md|html]")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Equity Scanner — find high-quality stock buying opportunities"
    )
    parser.add_argument("--config", help="Path to JSON config file")
    parser.add_argument("--tickers", metavar="AAPL,MSFT,...",
                        help="Comma-separated tickers to scan (overrides the "
                             "built-in universe and SCANNER_TICKERS)")
    parser.add_argument(
        "--output",
        choices=["terminal", "json", "markdown", "html"],
        default=os.getenv("SCANNER_OUTPUT_FORMAT", "terminal"),
        help="Output format (default: terminal)",
    )
    parser.add_argument("--save", metavar="DIR", default=os.getenv("SCANNER_SAVE_DIR"),
                        help="Directory to save all output formats")
    parser.add_argument("--verbose", "-v", action="store_true", help="Debug logging")
    args = parser.parse_args()

    setup_logging(args.verbose)

    config = load_config(args.config)
    if args.tickers:
        config["tickers"] = [t.strip().upper() for t in args.tickers.split(",") if t.strip()]
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    scanner = EquityScanner(config)
    results = scanner.run()

    if not results:
        print("No stocks passed all filters. Try lowering --moat-threshold or expanding the universe.")
        sys.exit(0)

    if args.save:
        save_outputs(results, ts, args.save)

    if args.output == "terminal":
        print_terminal_report(results, ts)
    elif args.output == "json":
        print(generate_json_report(results, ts))
    elif args.output == "markdown":
        print(generate_markdown_report(results, ts))
    elif args.output == "html":
        print(generate_html_report(results, ts))


if __name__ == "__main__":
    main()
