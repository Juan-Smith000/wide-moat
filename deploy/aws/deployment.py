# ============================================================
# AWS Deployment — Three options:
#   A) Lambda (serverless, event-driven)
#   B) ECS Fargate (containerized, scheduled)
#   C) EC2 (simple, persistent)
# ============================================================

# ============================================================
# Option A: Lambda Handler
# ============================================================
# lambda_handler.py — drop this in the root alongside main.py

"""
AWS Lambda handler.
Deploy with:
  - Runtime: Python 3.11 (container image recommended for dependencies)
  - Memory: 512 MB
  - Timeout: 900s (15 min) — yfinance fetches take time
  - Trigger: EventBridge Scheduler (see schedule below)

Environment variables to set in Lambda console or CDK:
  SCANNER_TOP_N          (e.g. 20)
  SCANNER_MOAT_THRESHOLD (e.g. 70)
  S3_BUCKET              your-results-bucket
  WEBHOOK_URL            optional Slack webhook
  RUN_ONCE               1
"""

# lambda_handler.py content:
LAMBDA_HANDLER = '''
import json
import os
from datetime import datetime

# Ensure /tmp is writable (Lambda constraint)
os.environ.setdefault("SAVE_DIR", "/tmp/results")
os.environ.setdefault("RUN_ONCE", "1")

from scheduler import run_once
from main import load_config

def handler(event, context):
    config = load_config(None)
    results = run_once(config)
    return {
        "statusCode": 200,
        "body": json.dumps({
            "scanned_at": datetime.utcnow().isoformat(),
            "count": len(results),
            "top_tickers": [r["ticker"] for r in results[:5]],
        })
    }
'''

# ============================================================
# Option B: CDK Stack (Python) — ECS Fargate scheduled task
# ============================================================
CDK_STACK = '''
# install: pip install aws-cdk-lib constructs
# deploy:  cdk deploy

import aws_cdk as cdk
from aws_cdk import (
    aws_ecs as ecs,
    aws_ecs_patterns as ecs_patterns,
    aws_ec2 as ec2,
    aws_s3 as s3,
    aws_events as events,
    aws_events_targets as targets,
    aws_ecr_assets as ecr_assets,
    aws_iam as iam,
)
from constructs import Construct


class EquityScannerStack(cdk.Stack):
    def __init__(self, scope: Construct, id: str, **kwargs):
        super().__init__(scope, id, **kwargs)

        # S3 bucket for results
        results_bucket = s3.Bucket(
            self, "ResultsBucket",
            bucket_name=f"equity-scanner-results-{self.account}",
            versioned=True,
            lifecycle_rules=[s3.LifecycleRule(expiration=cdk.Duration.days(365))],
        )

        # VPC
        vpc = ec2.Vpc(self, "Vpc", max_azs=2, nat_gateways=1)

        # ECS Cluster
        cluster = ecs.Cluster(self, "Cluster", vpc=vpc)

        # Docker image from local Dockerfile
        image = ecs.ContainerImage.from_asset(".")  # build from local Dockerfile

        # Task definition
        task_def = ecs.FargateTaskDefinition(
            self, "TaskDef",
            memory_limit_mib=1024,
            cpu=512,
        )
        results_bucket.grant_read_write(task_def.task_role)

        task_def.add_container(
            "ScannerContainer",
            image=image,
            logging=ecs.LogDrivers.aws_logs(stream_prefix="equity-scanner"),
            environment={
                "RUN_ONCE": "1",
                "S3_BUCKET": results_bucket.bucket_name,
                "SCANNER_TOP_N": "20",
                "SCANNER_MOAT_THRESHOLD": "70",
            },
        )

        # Fargate service (run-to-completion pattern)
        fargate_task = ecs_patterns.ScheduledFargateTask(
            self, "ScheduledTask",
            cluster=cluster,
            scheduled_fargate_task_image_options=ecs_patterns.ScheduledFargateTaskImageOptions(
                image=image,
                memory_limit_mib=1024,
                cpu=512,
                environment={
                    "RUN_ONCE": "1",
                    "S3_BUCKET": results_bucket.bucket_name,
                },
            ),
            schedule=events.Schedule.cron(hour="6", minute="30"),  # 6:30 AM UTC daily
            subnet_selection=ec2.SubnetSelection(subnet_type=ec2.SubnetType.PRIVATE_WITH_EGRESS),
        )

        cdk.CfnOutput(self, "ResultsBucketName", value=results_bucket.bucket_name)


app = cdk.App()
EquityScannerStack(app, "EquityScannerStack",
    env=cdk.Environment(account=app.node.try_get_context("account"),
                        region=app.node.try_get_context("region") or "us-east-1")
)
app.synth()
'''

# ============================================================
# EventBridge rule (Terraform HCL — alternative to CDK)
# ============================================================
TERRAFORM_AWS = '''
# terraform/main.tf
resource "aws_cloudwatch_event_rule" "daily_scan" {
  name                = "equity-scanner-daily"
  description         = "Trigger equity scanner every weekday at 7 AM ET"
  schedule_expression = "cron(0 12 ? * MON-FRI *)"  # 12 UTC = 7 AM ET
}

resource "aws_cloudwatch_event_target" "ecs_task" {
  rule      = aws_cloudwatch_event_rule.daily_scan.name
  target_id = "EquityScannerTask"
  arn       = aws_ecs_cluster.main.arn
  role_arn  = aws_iam_role.events_role.arn

  ecs_target {
    task_count          = 1
    task_definition_arn = aws_ecs_task_definition.scanner.arn
    launch_type         = "FARGATE"
    network_configuration {
      subnets          = var.private_subnet_ids
      assign_public_ip = false
    }
  }
}
'''

if __name__ == "__main__":
    # Write the Lambda handler
    with open("lambda_handler.py", "w") as f:
        f.write(LAMBDA_HANDLER.strip())
    print("Generated lambda_handler.py")
    print("\nFor CDK/Terraform, see the strings in this file.")
