#!/bin/bash
# Run by Charlie. IT reviews: the new project's folder and billing link, and
# the APIs enabled below (admin.googleapis.com reaches Workspace directory data).
# --billing-project avoids the shared-default-project 429 (gcloud-project-ops).
# Cloud Build writes CLOUD_LOGGING_ONLY build logs through the Logging API.

set -euo pipefail

pilot_project=REPLACE_ME_PILOT_PROJECT
billing_account=REPLACE_ME_BILLING_ACCOUNT_ID
quota_project=teamster-332318
folder=REPLACE_ME_FOLDER_ID

gcloud projects create "${pilot_project}" \
	--folder="${folder}" \
	--billing-project="${quota_project}"

gcloud billing projects link "${pilot_project}" \
	--billing-account="${billing_account}" \
	--billing-project="${quota_project}"

gcloud services enable \
	container.googleapis.com \
	artifactregistry.googleapis.com \
	cloudbuild.googleapis.com \
	iamcredentials.googleapis.com \
	admin.googleapis.com \
	logging.googleapis.com \
	--project="${pilot_project}" \
	--billing-project="${quota_project}"
