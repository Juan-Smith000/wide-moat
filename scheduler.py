"""
scheduler.py — Runs the scanner on a schedule and optionally pushes results.

Deployment modes:
  Local:   python scheduler.py --interval 24h
  AWS:     Triggered by EventBridge → Lambda or ECS task (set RUN_ONCE=1)
  GCP:     Triggered by Cloud Scheduler → Cloud Run job (set RUN_ONCE=1)

Output destinations (configure via env vars):
  SAVE_DIR           local filesystem path
  S3_BUCKET          AWS S3 bucket name (requires boto3 + AWS credentials)
  GCS_BUCKET         GCP Cloud Storage bucket (requires google-cloud-storage)
  NOTIFY_EMAIL       send summary email via SES (AWS) or SendGrid
  WEBHOOK_URL        POST results to a Slack/Teams/custom webhook
"""

import json
import logging
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from scanner import EquityScanner
from reporter import generate_json_report, generate_html_report, generate_markdown_report
from main import load_config

logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(levelname)-7s  %(message)s")


def push_to_s3(content: str, key: str, bucket: str, content_type: str = "application/json") -> None:
    try:
        import boto3
        s3 = boto3.client("s3")
        s3.put_object(Body=content.encode(), Bucket=bucket, Key=key, ContentType=content_type)
        logger.info(f"Uploaded to s3://{bucket}/{key}")
    except ImportError:
        logger.warning("boto3 not installed — skipping S3 upload")
    except Exception as e:
        logger.error(f"S3 upload failed: {e}")


def push_to_gcs(content: str, blob_name: str, bucket: str, content_type: str = "application/json") -> None:
    try:
        from google.cloud import storage
        client = storage.Client()
        bucket_obj = client.bucket(bucket)
        blob = bucket_obj.blob(blob_name)
        blob.upload_from_string(content.encode(), content_type=content_type)
        logger.info(f"Uploaded to gs://{bucket}/{blob_name}")
    except ImportError:
        logger.warning("google-cloud-storage not installed — skipping GCS upload")
    except Exception as e:
        logger.error(f"GCS upload failed: {e}")


def send_webhook(results: list[dict], webhook_url: str) -> None:
    try:
        import urllib.request
        top3 = results[:3]
        text = f"📊 *Equity Scanner* found {len(results)} opportunities.\n"
        text += "\n".join([f"#{i+1} *{s['ticker']}* — Final Score: {s['scores']['final']}" for i, s in enumerate(top3)])
        payload = json.dumps({"text": text}).encode()
        req = urllib.request.Request(webhook_url, data=payload, headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=10)
        logger.info("Webhook notification sent")
    except Exception as e:
        logger.error(f"Webhook failed: {e}")


def run_once(config: dict) -> list[dict]:
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    slug = ts.replace(":", "-").replace(" ", "_")

    logger.info(f"Starting scan at {ts}")
    scanner = EquityScanner(config)
    results = scanner.run()
    logger.info(f"Scan complete — {len(results)} stocks passed all filters")

    if not results:
        return results

    json_out = generate_json_report(results, ts)
    html_out = generate_html_report(results, ts)
    md_out   = generate_markdown_report(results, ts)

    # Local save
    save_dir = os.getenv("SAVE_DIR", config.get("save_dir"))
    if save_dir:
        p = Path(save_dir)
        p.mkdir(parents=True, exist_ok=True)
        (p / f"report_{slug}.json").write_text(json_out)
        (p / f"report_{slug}.html").write_text(html_out)
        (p / f"report_{slug}.md").write_text(md_out)
        # Keep a "latest" symlink-style copy for easy access
        (p / "latest.json").write_text(json_out)
        (p / "latest.html").write_text(html_out)
        logger.info(f"Saved to {p}/report_{slug}.*")

    # AWS S3
    s3_bucket = os.getenv("S3_BUCKET")
    if s3_bucket:
        push_to_s3(json_out, f"equity-scanner/report_{slug}.json", s3_bucket)
        push_to_s3(html_out, f"equity-scanner/report_{slug}.html", s3_bucket, "text/html")
        push_to_s3(json_out, "equity-scanner/latest.json", s3_bucket)

    # GCP Cloud Storage
    gcs_bucket = os.getenv("GCS_BUCKET")
    if gcs_bucket:
        push_to_gcs(json_out, f"equity-scanner/report_{slug}.json", gcs_bucket)
        push_to_gcs(html_out, f"equity-scanner/report_{slug}.html", gcs_bucket, "text/html")
        push_to_gcs(json_out, "equity-scanner/latest.json", gcs_bucket)

    # Webhook notification
    webhook = os.getenv("WEBHOOK_URL")
    if webhook:
        send_webhook(results, webhook)

    return results


def run_on_schedule(config: dict, interval_hours: float) -> None:
    logger.info(f"Scheduler started — running every {interval_hours}h")
    while True:
        try:
            run_once(config)
        except Exception as e:
            logger.error(f"Scan failed: {e}", exc_info=True)
        logger.info(f"Sleeping {interval_hours}h until next run...")
        time.sleep(interval_hours * 3600)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Equity Scanner Scheduler")
    parser.add_argument("--config", help="Config JSON path")
    parser.add_argument("--tickers", metavar="AAPL,MSFT,...",
                        help="Comma-separated tickers to scan (overrides the "
                             "built-in universe and SCANNER_TICKERS)")
    parser.add_argument("--interval", type=float, default=24.0, help="Hours between runs (default 24)")
    parser.add_argument("--once", action="store_true", help="Run once and exit (for Lambda/Cloud Run)")
    args = parser.parse_args()

    cfg = load_config(args.config)
    if args.tickers:
        cfg["tickers"] = [t.strip().upper() for t in args.tickers.split(",") if t.strip()]

    if args.once or os.getenv("RUN_ONCE") == "1":
        results = run_once(cfg)
        print(generate_json_report(results, datetime.now().isoformat()))
    else:
        run_on_schedule(cfg, args.interval)
