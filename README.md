# Wide Moat

A stock screening service + web app that identifies high-quality stock buying opportunities using a moat-based screening system. Fundamentals come from SEC EDGAR company-facts (10 years, free, no API key), with yfinance as a fallback; a full scan needs network access, and the scoring functions are covered by offline tests in `tests/`.

**Web app:** `app/index.html` (Robinhood-style UI, Qualtrim-style depth) reads `app/data/scan.json`. Generate it with `python scripts/generate_app_data.py --tickers ASML,TSM,ADBE,INTU,V,NVDA`, then serve the `app/` folder (`python -m http.server 8000`). Full deploy steps for macOS and Windows 11: [`DEPLOY.md`](DEPLOY.md).

## Top 3 Suggestions — 3 December 2026

Prices are intraday, as of 1:53 PM ET on 3 December 2026 — the market was still open, so these are not closing prices.

| Rank | Ticker | Name | Price (Dec 3, intraday) | Prev. close (Dec 2) | Day change | Wide Moat |
|---|---|---|---|---|---|---|
| 1 | TSM | Taiwan Semiconductor | $375.43 | $370.61 | +$4.82 (+1.30%) | 88.1 (51.1 financial / 37 structural) |
| 2 | AMZN | Amazon.com | $258.40 | $262.47 | −$4.07 (−1.55%) | Structural 32/40; full moat score not in the latest 6-ticker run |
| 3 | GOOGL | Alphabet (Class A) | $291.23 | $291.63 | −$0.40 (−0.14%) | Structural 33/40; full moat score not in the latest 6-ticker run |

Why these three, in one line each (from `structural_ratings.json`):

- **TSM** — Makes ~90% of leading-edge chips and a majority of all foundry output. Customers cannot move a leading-edge design to another fab quickly; fabs cost tens of billions.
- **AMZN** — AWS scale + Prime/logistics network; retail is low-margin and competitive, cloud is the moat.
- **GOOGL** — Search monopoly-scale share + YouTube + Android distribution; AI search is the open threat.

> ⚠️ Not investment advice. Scores are a screening signal, not a recommendation — always do your own due diligence.

## What It Does

Screens the top ~100 companies by market cap and ranks them by the
**Wide Moat Score** (0–100):

1. **Financial moat (60)** — ROIC 15, FCF quality 15, growth 10, balance sheet 10, gross margin 10 scored *sector-relative* (a 54% margin is top-tier for semiconductor equipment; it should not lose to Adobe's 89% just for being hardware). Financials are multi-year averages where the data allows.
2. **Structural moat (40)** — market dominance 15, switching costs 10, scale/capex barrier 10, intangibles/IP 5. This half is **curated judgment** in [`structural_ratings.json`](structural_ratings.json), with a basis for every rating — it is what lets a monopoly like ASML (100% of EUV) outrank an asset-light software company with prettier margins. Unrated tickers get a neutral 20/40 pending review.

The full pipeline then also applies valuation (FCF yield, PEG, EV/EBITDA) and momentum (vs 200-day MA, relative strength vs SPY) filters; only stocks passing all three are ranked in the CLI report. The web app shows the moat ranking directly.

---

## Quick Start — Local

```bash
# 1. Clone / navigate to project
cd wide-moat

# 2. Install dependencies
pip install -r requirements.txt

# 3. Run a scan (prints to terminal)
python main.py

# 3b. Quick smoke test on 5 tickers (~10s once yfinance is warm)
python main.py --tickers AAPL,MSFT,V,MA,NOW

# 4. Save all formats (JSON + HTML + Markdown)
python main.py --save results/

# 5. Output JSON for downstream use
python main.py --output json > results/scan.json

# 6. Output HTML report
python main.py --output html > results/report.html
```

### CLI Options

```
python main.py [OPTIONS]

Options:
  --config PATH         JSON config file (default: built-in defaults)
  --tickers AAPL,MSFT  Comma-separated tickers (overrides the built-in universe)
  --output FORMAT       terminal | json | markdown | html (default: terminal)
  --save DIR            save all formats to directory
  --verbose, -v         debug logging
```

### Tests and common commands

```bash
make test    # 55 offline tests (no network, no yfinance/EDGAR calls)
make quick   # 5-ticker smoke test
make scan    # full scan over the built-in universe
bash run.sh test|scan|quick|help
```

### Web app data

```bash
python scripts/generate_app_data.py --tickers ASML,TSM,ADBE,INTU,V,NVDA  # sample
python scripts/generate_app_data.py                                        # full top-100 universe
cd app && python -m http.server 8000   # open http://localhost:8000
```

CI (`.github/workflows/ci.yml`) runs the same offline tests on every
push / PR. A full scan is verified manually, not in CI, because it
needs live network access to yfinance.

### Reliability

yfinance is a free, rate-limited endpoint, so fetches go through a
bounded retry (3 attempts, exponential backoff) instead of failing a
whole scan on one dropped request. Within a run, each ticker object,
price history, and the SPY benchmark history are fetched once and
cached in memory — SPY used to be re-fetched for every ticker.

### Environment Variables

| Variable | Default | Description |
|---|---|---|
| `SCANNER_TOP_N` | 20 | Number of top stocks to return |
| `SCANNER_MOAT_THRESHOLD` | 70 | Minimum moat score (0–100) |
| `SCANNER_TICKERS` | built-in | Comma-separated ticker list |
| `SCANNER_OUTPUT_FORMAT` | terminal | Output format |
| `SCANNER_SAVE_DIR` | — | Auto-save directory |

---

## Scheduled Runs

```bash
# Run on a schedule (every 24h by default)
python scheduler.py --interval 24

# Run once and exit (for Lambda / Cloud Run)
python scheduler.py --once
```

### With Docker

```bash
# Build image
docker build -t equity-scanner .

# One scan
docker compose --profile scan up

# Continuous 24h schedule
docker compose --profile schedule up -d

# View results
ls results/
```

---

## Cloud Deployment

### AWS

**Option A — Lambda (serverless)**
```bash
# Build container image for Lambda
docker build -t equity-scanner .

# Push to ECR
aws ecr create-repository --repository-name equity-scanner
docker tag equity-scanner:latest <account>.dkr.ecr.<region>.amazonaws.com/equity-scanner
aws ecr get-login-password | docker login --username AWS --password-stdin <account>.dkr.ecr.<region>.amazonaws.com
docker push <account>.dkr.ecr.<region>.amazonaws.com/equity-scanner

# Create Lambda function from container image in AWS Console
# Set: Timeout = 900s, Memory = 512MB
# Add EventBridge trigger: cron(30 12 ? * MON-FRI *)

# Environment variables to set:
#   S3_BUCKET = your-results-bucket
#   RUN_ONCE = 1
```

**Option B — ECS Fargate (CDK)**
```bash
python deploy/aws/deployment.py   # writes lambda_handler.py; CDK and Terraform
                                  # stacks are templates inside that file, not
                                  # generated by running it
# cdk deploy   # only after adapting the CDK template in deploy/aws/deployment.py
```

**Option C — EC2 (simplest)**
```bash
# SSH into EC2, then:
git clone <your-repo>
cd wide-moat
pip install -r requirements.txt
# Add to crontab:
# 30 12 * * 1-5 /usr/bin/python3 /home/ec2-user/wide-moat/scheduler.py --once >> /var/log/scanner.log 2>&1
```

---

### GCP

```bash
# Set your project
export PROJECT_ID=your-gcp-project
export REGION=us-central1

# Deploy everything (Cloud Run Job + Cloud Scheduler + GCS)
python deploy/gcp/deployment.py    # generates deploy_gcp.sh
bash deploy_gcp.sh

# Run manually
gcloud run jobs execute equity-scanner --region=$REGION

# View results
gcloud storage ls gs://$PROJECT_ID-equity-scanner-results/equity-scanner/
```

---

## Config File

```json
{
  "min_market_cap_b": 10,
  "min_avg_volume_m": 5,
  "moat_threshold": 70,
  "top_n": 20,
  "save_dir": "./results"
}
```

Use `--config default.json` to apply.

---

## Sample Output — real runs, 27 November 2026

Full universe (`python main.py`, 95 tickers, ~75s): 95 → 38 after the
universe filter → 11 after moat ≥ 70 → 8 after valuation → **4 qualifying**.
Full report: [`examples/full-scan-2026-11-27.md`](examples/full-scan-2026-11-27.md)

| Rank | Ticker | Name | Final | Moat | Valuation | Momentum | Price | FCF Yield | PEG | EV/EBITDA |
|---|---|---|---|---|---|---|---|---|---|---|
| 1 | V | Visa Inc. | 78.7 | 89.5 | 43.1 | 100.0 | $429.56 | 2.8% | 1.96 | 25.0x |
| 2 | META | Meta Platforms | 73.4 | 85.0 | 65.4 | 66.0 | $628.96 | 2.9% | 1.28 | 14.1x |
| 3 | MSFT | Microsoft Corp. | 67.6 | 76.7 | 46.8 | 76.4 | $492.85 | 1.8% | 1.56 | 18.1x |
| 4 | ANET | Arista Networks | 66.7 | 84.1 | 47.8 | 62.4 | $174.73 | 1.9% | 1.10 | 38.9x |

A 5-ticker smoke test (`--tickers AAPL,MSFT,V,MA,NOW`, ~9s) produced
the same V / MSFT results: MA dropped at the universe filter (avg volume
below 5M), AAPL at valuation (FCF yield 2.61%, PEG 3.94, EV/EBITDA 30.6x),
NOW at momentum (17.9% below its 200-day MA, RS vs SPY −28.7%).
Write-up: [`examples/sample-scan-2026-11-27.md`](examples/sample-scan-2026-11-27.md)

## Sample Output — new algo, 29 November 2026

Moat-only ranking on 6 tickers (10 years of SEC EDGAR data — see the
note below). Full data: [`app/data/scan.json`](app/data/scan.json).

| Rank | Ticker | Moat | Financial /60 | Structural /40 |
|---|---|---|---|---|
| 1 | ASML | 93.5 | 53.5 | 40 |
| 2 | NVDA | 90.1 | 58.1 | 32 |
| 3 | V | 89.6 | 54.6 | 35 |
| 4 | TSM | 88.1 | 51.1 | 37 |
| 5 | INTU | 78.6 | 56.6 | 22 |
| 6 | ADBE | 75.0 | 55.0 | 20 |

> **Honest result — the 95s were not reached:** the target was ASML
> and TSM both in the 95s, ADBE ~77–78, INTU 80. On 10-year EDGAR
> data with the standard ROIC definition and growth durability as
> positive years, ASML lands at 93.5 and TSM at 88.1. The shortfall
> is in the financial pillars, not the data: TSM's FCF margin
> averages 22.8% (capex-heavy fabs), its revenue CAGR is 14.7%, and
> its gross margin averages 51.8% — none of those is top-decile on
> the absolute bands, so its financial half caps at ~51/60 even with
> a perfect ROIC score. Its moat is structural (a near-monopoly on
> leading-edge foundry), and structural is only 40 points of the
> score. Reaching 95 for TSM would require weighting structural
> more heavily or scoring growth/FCF sector-relative too — a design
> change, not a data fix. No formula was tuned to hit the targets.

> ⚠️ Not investment advice. Scores are a screening signal, not a
> recommendation — always do your own due diligence.

---

## Output Destinations

| Destination | Env Var | Notes |
|---|---|---|
| Local files | `SAVE_DIR` | JSON + HTML + Markdown |
| AWS S3 | `S3_BUCKET` | Requires `boto3` |
| GCP Cloud Storage | `GCS_BUCKET` | Requires `google-cloud-storage` |
| Slack/webhook | `WEBHOOK_URL` | Posts top 3 with score |

---

## Scoring System

**Wide Moat Score = Financial 60 + Structural 40**

| Component | Weight | Key Metrics |
|---|---|---|
| ROIC durability | 15 | 10-yr avg ROIC, NOPAT / (equity + debt − cash), per-year winsorized at 100%; ≥30% = 100 |
| FCF quality | 15 | FCF margin ≥ 25% = 100 |
| Growth durability | 10 | Revenue CAGR (25% = 100) × durability = share of years revenue grew |
| Balance sheet / fortress | 10 | Net Debt/EBITDA < 0 = 100 |
| Gross margin (sector-relative) | 10 | Margin vs sector/industry benchmark |
| Market dominance | 15 | Share; sole supplier? (judgment) |
| Switching costs | 10 | Cost of leaving (judgment) |
| Scale / capex barrier | 10 | Cost to replicate (judgment) |
| Intangibles / IP / network | 5 | Patents, brand, network (judgment) |

CLI final score (separate from the moat score) = 40% Moat + 30% Valuation + 30% Momentum.

**Foreign filers:** TSM reports in TWD and ASML in EUR while both trade in USD. FCF is converted to the trading currency at the live FX rate before computing FCF yield; margins and ROIC are currency-invariant ratios and need no conversion. ASML's cash-flow statement uses the 20-F label "Cash Flow From Continuing Operating Activities" (no "Operating Cash Flow" row) — the scanner accepts both.

---

## Data Source

**Primary: SEC EDGAR company-facts** (`edgar.py`) — 10 years of annual
fundamentals (10-K / 20-F), free, no API key. The SEC requires a
User-Agent in "Name contact@example.com" form; a parenthetical UA is
rejected with 403 (verified 2026-11-29). Extraction rules: fiscal
year comes from the period-`end` date, not the unreliable `fy` field
(Adobe's companyfacts carry FY2023 revenue under `fy=2025`); only
`fp == "FY"` entries; latest-filed 10-K / 20-F wins per year so
restatements are picked up; tags are merged per year across filer
variants (US GAAP / IFRS, 20-F labels, Intuit's changing COGS tag,
Visa's noncontrolling-interest equity tag, TSM's borrowings tags);
gross profit falls back to revenue − cost of goods where a filer
reports no GrossProfit tag. **Fallback: yfinance** (~4 years) when
EDGAR has fewer than 5 years of revenue for a ticker or is
unreachable; the data source per ticker is recorded in the output
(`data_source`, `data_years`). Prices, market cap, volume, leverage
inputs and momentum still come from yfinance. For higher reliability,
consider replacing the data layer with:
- **Polygon.io** (paid, institutional-grade)
- **Alpha Vantage** (free tier available)
- **Tiingo** (affordable, good fundamentals)
- **Bloomberg / Refinitiv** (institutional)

---

> ⚠️ **Disclaimer**: Not investment advice. This tool is for research and educational purposes only. Always perform your own due diligence before making investment decisions.
