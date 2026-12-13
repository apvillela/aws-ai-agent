#!/usr/bin/env bash
#
# One-time bootstrap: lets the Sentinel stream-processor Lambda authenticate to GCP
# with no service account key, using Workload Identity Federation.
#
# The Lambda signs an sts:GetCallerIdentity request with the AWS credentials it
# already has; Google's STS validates that signature and issues a short-lived token
# for the sentinel-bq-writer service account.
#
# Run once, after `sam deploy` has created sentinel-stream-processor-role:
#   ./infra/gcp-wif/setup.sh
#
# Requires: gcloud, authenticated with owner/IAM-admin on the project.

set -euo pipefail

GCP_PROJECT_ID="sentinel-pipeline-152541"
AWS_ACCOUNT_ID="002259667831"
POOL_ID="sentinel-aws-pool"
PROVIDER_ID="sentinel-aws-provider"
SERVICE_ACCOUNT="sentinel-bq-writer@${GCP_PROJECT_ID}.iam.gserviceaccount.com"
LAMBDA_ROLE_NAME="sentinel-stream-processor-role"
OUTPUT_FILE="$(dirname "$0")/../../src/pipeline/wif-credentials.json"

PROJECT_NUMBER=$(gcloud projects describe "$GCP_PROJECT_ID" --format="value(projectNumber)")

echo "Project ${GCP_PROJECT_ID} (number ${PROJECT_NUMBER})"

# 0. Required APIs. Without iamcredentials the AWS→Google token exchange succeeds and
#    only the final service-account impersonation fails, which reads as a permissions
#    problem rather than a disabled API.
gcloud services enable iamcredentials.googleapis.com sts.googleapis.com \
  --project="$GCP_PROJECT_ID"

# 1. Workload identity pool
if gcloud iam workload-identity-pools describe "$POOL_ID" \
     --project="$GCP_PROJECT_ID" --location=global &>/dev/null; then
  echo "Pool '${POOL_ID}' already exists, skipping."
else
  gcloud iam workload-identity-pools create "$POOL_ID" \
    --project="$GCP_PROJECT_ID" --location=global \
    --display-name="Sentinel AWS pool"
fi

# 2. AWS provider, restricted to this one Lambda role.
#    Scoping on attribute.aws_account instead would let ANY principal in the AWS
#    account impersonate the service account.
if gcloud iam workload-identity-pools providers describe "$PROVIDER_ID" \
     --project="$GCP_PROJECT_ID" --location=global --workload-identity-pool="$POOL_ID" &>/dev/null; then
  echo "Provider '${PROVIDER_ID}' already exists, updating attribute condition."
  gcloud iam workload-identity-pools providers update-aws "$PROVIDER_ID" \
    --project="$GCP_PROJECT_ID" --location=global --workload-identity-pool="$POOL_ID" \
    --attribute-condition="attribute.aws_role == '${LAMBDA_ROLE_NAME}'"
else
  gcloud iam workload-identity-pools providers create-aws "$PROVIDER_ID" \
    --project="$GCP_PROJECT_ID" --location=global --workload-identity-pool="$POOL_ID" \
    --account-id="$AWS_ACCOUNT_ID" \
    --attribute-mapping="google.subject=assertion.arn,attribute.aws_role=assertion.arn.extract('assumed-role/{role}/')" \
    --attribute-condition="attribute.aws_role == '${LAMBDA_ROLE_NAME}'" \
    --display-name="Sentinel AWS provider"
fi

# 3. Let the federated identity impersonate the BigQuery writer service account
PRINCIPAL="principalSet://iam.googleapis.com/projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/${POOL_ID}/attribute.aws_role/${LAMBDA_ROLE_NAME}"

gcloud iam service-accounts add-iam-policy-binding "$SERVICE_ACCOUNT" \
  --project="$GCP_PROJECT_ID" \
  --role=roles/iam.workloadIdentityUser \
  --member="$PRINCIPAL"

# 4. Emit the credential config consumed by src/pipeline/stream_handler.py.
#    This file contains no secret material — it is committed to the repo.
gcloud iam workload-identity-pools create-cred-config \
  "projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/${POOL_ID}/providers/${PROVIDER_ID}" \
  --service-account="$SERVICE_ACCOUNT" \
  --aws \
  --output-file="$OUTPUT_FILE"

echo
echo "Wrote ${OUTPUT_FILE}"
echo "Next: sam build && sam deploy, then delete the old static key:"
echo "  aws ssm delete-parameter --name /sentinel/gcp_service_account_key"
echo "  gcloud iam service-accounts keys list --iam-account=${SERVICE_ACCOUNT}"
