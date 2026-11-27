# ============================================================
# GCP Deployment — Cloud Run Jobs + Cloud Scheduler
# ============================================================
#
# Architecture:
#   Cloud Scheduler → Cloud Run Job → (GCS bucket for results)
#
# Prerequisites:
#   gcloud CLI installed and authenticated
#   Docker installed
#   PROJECT_ID set
#
# One-time setup:
#   gcloud services enable run.googleapis.com \
#       cloudscheduler.googleapis.com \
#       artifactregistry.googleapis.com \
#       storage.googleapis.com

# ============================================================
# cloudbuild.yaml — CI/CD pipeline (submit with gcloud builds)
# ============================================================
CLOUDBUILD_YAML = """
steps:
  - name: 'gcr.io/cloud-builders/docker'
    args:
      - build
      - -t
      - '$_REGION-docker.pkg.dev/$PROJECT_ID/equity-scanner/scanner:$COMMIT_SHA'
      - -t
      - '$_REGION-docker.pkg.dev/$PROJECT_ID/equity-scanner/scanner:latest'
      - .

  - name: 'gcr.io/cloud-builders/docker'
    args:
      - push
      - --all-tags
      - '$_REGION-docker.pkg.dev/$PROJECT_ID/equity-scanner/scanner'

images:
  - '$_REGION-docker.pkg.dev/$PROJECT_ID/equity-scanner/scanner:$COMMIT_SHA'
  - '$_REGION-docker.pkg.dev/$PROJECT_ID/equity-scanner/scanner:latest'

substitutions:
  _REGION: us-central1
"""

# ============================================================
# Deployment shell script
# ============================================================
DEPLOY_SHELL = """#!/usr/bin/env bash
set -euo pipefail

PROJECT_ID="${PROJECT_ID:?Set PROJECT_ID env var}"
REGION="${REGION:-us-central1}"
JOB_NAME="equity-scanner"
IMAGE="$REGION-docker.pkg.dev/$PROJECT_ID/equity-scanner/scanner:latest"
BUCKET="gs://$PROJECT_ID-equity-scanner-results"
SA_NAME="equity-scanner-sa"
SA_EMAIL="$SA_NAME@$PROJECT_ID.iam.gserviceaccount.com"

echo "==> Creating Artifact Registry repo..."
gcloud artifacts repositories create equity-scanner \\
    --repository-format=docker \\
    --location=$REGION \\
    --project=$PROJECT_ID 2>/dev/null || true

echo "==> Building and pushing image..."
gcloud builds submit . \\
    --tag "$IMAGE" \\
    --project=$PROJECT_ID

echo "==> Creating GCS bucket..."
gcloud storage buckets create "$BUCKET" \\
    --location=$REGION \\
    --project=$PROJECT_ID 2>/dev/null || true

echo "==> Creating service account..."
gcloud iam service-accounts create $SA_NAME \\
    --display-name="Equity Scanner SA" \\
    --project=$PROJECT_ID 2>/dev/null || true

gcloud storage buckets add-iam-policy-binding "$BUCKET" \\
    --member="serviceAccount:$SA_EMAIL" \\
    --role="roles/storage.objectAdmin"

echo "==> Deploying Cloud Run Job..."
gcloud run jobs create $JOB_NAME \\
    --image="$IMAGE" \\
    --region=$REGION \\
    --service-account=$SA_EMAIL \\
    --memory=1Gi \\
    --cpu=1 \\
    --task-timeout=900 \\
    --max-retries=1 \\
    --set-env-vars="RUN_ONCE=1,GCS_BUCKET=${PROJECT_ID}-equity-scanner-results,SCANNER_TOP_N=20,SCANNER_MOAT_THRESHOLD=70" \\
    --project=$PROJECT_ID 2>/dev/null || \\
gcloud run jobs update $JOB_NAME \\
    --image="$IMAGE" \\
    --region=$REGION \\
    --project=$PROJECT_ID

echo "==> Creating Cloud Scheduler trigger..."
# Run at 7:30 AM ET (12:30 UTC) Mon-Fri
gcloud scheduler jobs create http equity-scanner-daily \\
    --location=$REGION \\
    --schedule="30 12 * * 1-5" \\
    --uri="https://$REGION-run.googleapis.com/apis/run.googleapis.com/v1/namespaces/$PROJECT_ID/jobs/$JOB_NAME:run" \\
    --http-method=POST \\
    --oauth-service-account-email=$SA_EMAIL \\
    --project=$PROJECT_ID 2>/dev/null || \\
gcloud scheduler jobs update http equity-scanner-daily \\
    --location=$REGION \\
    --schedule="30 12 * * 1-5" \\
    --project=$PROJECT_ID

echo ""
echo "✅ Deployed! Cloud Run Job: $JOB_NAME"
echo "   Bucket: $BUCKET"
echo "   Schedule: 12:30 UTC Mon-Fri (7:30 AM ET)"
echo ""
echo "Run manually with:"
echo "   gcloud run jobs execute $JOB_NAME --region=$REGION --project=$PROJECT_ID"
echo ""
echo "View results:"
echo "   gcloud storage ls $BUCKET/equity-scanner/"
"""

# ============================================================
# Terraform HCL alternative
# ============================================================
TERRAFORM_GCP = """
# terraform/gcp/main.tf

variable "project_id" {}
variable "region" { default = "us-central1" }

resource "google_storage_bucket" "results" {
  name          = "${var.project_id}-equity-scanner-results"
  location      = var.region
  force_destroy = false

  lifecycle_rule {
    condition { age = 365 }
    action    { type = "Delete" }
  }
}

resource "google_cloud_run_v2_job" "scanner" {
  name     = "equity-scanner"
  location = var.region

  template {
    template {
      containers {
        image = "${var.region}-docker.pkg.dev/${var.project_id}/equity-scanner/scanner:latest"
        resources { limits = { memory = "1Gi", cpu = "1" } }

        env { name = "RUN_ONCE"                value = "1" }
        env { name = "GCS_BUCKET"              value = google_storage_bucket.results.name }
        env { name = "SCANNER_TOP_N"           value = "20" }
        env { name = "SCANNER_MOAT_THRESHOLD"  value = "70" }
      }
      timeout     = "900s"
      max_retries = 1
    }
  }
}

resource "google_cloud_scheduler_job" "daily" {
  name      = "equity-scanner-daily"
  region    = var.region
  schedule  = "30 12 * * 1-5"
  time_zone = "America/New_York"

  http_target {
    http_method = "POST"
    uri         = "https://${var.region}-run.googleapis.com/apis/run.googleapis.com/v1/namespaces/${var.project_id}/jobs/equity-scanner:run"

    oauth_token {
      service_account_email = google_service_account.scanner.email
    }
  }
}

resource "google_service_account" "scanner" {
  account_id   = "equity-scanner-sa"
  display_name = "Equity Scanner Service Account"
}
"""

if __name__ == "__main__":
    import os
    with open("cloudbuild.yaml", "w") as f:
        f.write(CLOUDBUILD_YAML.strip())
    with open("deploy_gcp.sh", "w") as f:
        f.write(DEPLOY_SHELL.strip())
    os.chmod("deploy_gcp.sh", 0o755)
    print("Generated cloudbuild.yaml and deploy_gcp.sh")
