#!/usr/bin/env bash
# Copy everything the Lambda collected in S3 into ./data/raw (only new/changed files).
# PowerShell equivalent: aws s3 sync "s3://$env:RAW_BUCKET/raw" data/raw
set -euo pipefail
BUCKET="${RAW_BUCKET:-$(cd infrastructure && terraform output -raw raw_bucket)}"
aws s3 sync "s3://${BUCKET}/raw" data/raw
