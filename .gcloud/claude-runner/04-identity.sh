#!/bin/bash
# Run by Charlie. Compliance and IT review: the service account's whole grant
# list. Project level it has only bigquery.jobUser; dataEditor sits on its own
# zz_claude_runner_* datasets; dataViewer on every prod dataset (wider than
# least privilege, accepted for the pilot; student PII included).

set -euo pipefail

pilot_project=REPLACE_ME_PILOT_PROJECT
host_project=teamster-332318
bq_location=REPLACE_ME_BQ_LOCATION
gsa_name=claude-runner
gsa="${gsa_name}@${pilot_project}.iam.gserviceaccount.com"
# GITHUB_USER=claude_runner in the runner, so dbt dev schemas are
# zz_claude_runner_<project> (.dbt/profiles.yml)
dbt_projects="kippnewark kippcamden kippmiami kipppaterson kipptaf deanslist overgrad powerschool amplify finalsite"

gcloud iam service-accounts create "${gsa_name}" --project="${pilot_project}"

gcloud projects add-iam-policy-binding "${host_project}" \
	--member="serviceAccount:${gsa}" \
	--role=roles/bigquery.jobUser

for p in ${dbt_projects}; do
	dev="zz_claude_runner_${p}"
	bq mk --dataset --force --location="${bq_location}" "${host_project}:${dev}"
	bq add-iam-policy-binding \
		--member="serviceAccount:${gsa}" \
		--role=roles/bigquery.dataEditor \
		"${host_project}:${dev}"
done

# Listed at run time; re-running picks up new datasets (the binding is idempotent).
bq ls --project_id="${host_project}" --max_results=1000 --format=json |
	jq -r '.[].datasetReference.datasetId' |
	while read -r dataset; do
		[[ ${dataset} == zz_* ]] && continue
		bq add-iam-policy-binding \
			--member="serviceAccount:${gsa}" \
			--role=roles/bigquery.dataViewer \
			"${host_project}:${dataset}"
	done

# Only the runner's Kubernetes service account; never the orchestrator's.
gcloud iam service-accounts add-iam-policy-binding "${gsa}" \
	--project="${pilot_project}" \
	--role=roles/iam.workloadIdentityUser \
	--member="serviceAccount:${pilot_project}.svc.id.goog[claude-runner/claude-runner]"
echo "Annotate the claude-runner KSA with iam.gke.io/gcp-service-account=${gsa}"
