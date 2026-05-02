# Equity Scanner

A production-grade service that continuously identifies high-quality stock buying opportunities using a rigorous 8-step moat-based screening system.

## What It Does

Screens a universe of large-cap U.S. stocks and ranks them by:

1. **Moat Score** — ROIC, gross margins, revenue consistency, FCF quality, balance sheet strength
2. **Valuation** — FCF yield, PEG ratio, EV/EBITDA vs. sector
3. **Momentum** — price vs. 200-day MA, relative strength vs. S&P 500

Only stocks that pass all three filters are ranked. No single metric dominates; consistency across all factors is required.

---

## Quick Start — Local

```bash
# 1. Clone / navigate to project
cd equity-scanner

# 2. Install dependencies
pip install -r requirements.txt

# 3. Run a scan (prints to terminal)
python main.py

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
  --output FORMAT       terminal | json | markdown | html (default: terminal)
  --save DIR            save all formats to directory
  --verbose, -v         debug logging
```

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
pip install aws-cdk-lib
python deploy/aws/deployment.py   # generates CDK stack
cdk deploy
```

**Option C — EC2 (simplest)**
```bash
# SSH into EC2, then:
git clone <your-repo>
cd equity-scanner
pip install -r requirements.txt
# Add to crontab:
# 30 12 * * 1-5 /usr/bin/python3 /home/ec2-user/equity-scanner/scheduler.py --once >> /var/log/scanner.log 2>&1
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

Use `--config config/default.json` to apply.

---

## Output Example

```
#01  AAPL   Apple Inc.
     Technology  |  Market Cap: $3,200B  |  Price: $213.50

     FINAL SCORE   87.3/100   ████████████████████████████░░
     Moat          91.0/100   ██████████████████░░
     Valuation     79.5/100   ███████████████░░░░░
     Momentum      88.2/100   █████████████████░░░

     Fundamentals
     ROIC                      34.2%        Gross Margin         43.5%
     Revenue Growth (avg)      8.2%         FCF Margin           26.1%
     Net Debt / EBITDA         -1.2x

     Valuation
     FCF Yield                 3.8%         PEG Ratio            1.4
     EV/EBITDA                 22.1x

     Momentum
     vs 200-day MA             +11.2%       RS vs SPY 6m         +4.8%
```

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

| Component | Weight | Key Metrics |
|---|---|---|
| ROIC | 30% | ≥15% preferred; sector-normalized |
| Gross Margin | 25% | Relative to sector benchmark |
| Revenue Consistency | 20% | Growth rate + stability |
| FCF Quality | 15% | FCF margin ≥ 8% preferred |
| Balance Sheet | 10% | Net Debt/EBITDA < 2–3x |

**Final Score = 40% Moat + 30% Valuation + 30% Momentum**

---

## Data Source

Uses **yfinance** — free, no API key required. For production use with higher reliability, consider replacing the data layer with:
- **Polygon.io** (paid, institutional-grade)
- **Alpha Vantage** (free tier available)
- **Tiingo** (affordable, good fundamentals)
- **Bloomberg / Refinitiv** (institutional)

---

> ⚠️ **Disclaimer**: Not investment advice. This tool is for research and educational purposes only. Always perform your own due diligence before making investment decisions.
