#!/bin/bash
# Run by Charlie from the repo root. Compliance and IT review: the service
# account's whole grant list. Project level it has only bigquery.jobUser and
# bigquery.readSessionUser (Storage Read API sessions, no data access);
# dataEditor sits on its own zz_claude_runner_* datasets; dataViewer on prod
# datasets (kipp* and dagster_*), wider than least privilege, accepted for the
# pilot; student PII included. Safe to re-run. Grants are additive: a re-run
# never revokes one, so removing a grant is a manual step.

set -euo pipefail

pilot_project=REPLACE_ME_PILOT_PROJECT
host_project=teamster-332318
bq_location=REPLACE_ME_BQ_LOCATION
gsa_name=claude-runner
gsa="${gsa_name}@${pilot_project}.iam.gserviceaccount.com"
# a dbt project with a profile in .dbt/profiles.yml and a folder in src/dbt.
# Not powerschool: it parses only inside a district, whose parse covers it.
dbt_projects="kippnewark kippcamden kippmiami kipppaterson kipptaf deanslist overgrad amplify finalsite"

repo_root=$(git rev-parse --show-toplevel)
cd "${repo_root}"

gcloud iam service-accounts describe "${gsa}" \
	--project="${pilot_project}" >/dev/null 2>&1 ||
	gcloud iam service-accounts create "${gsa_name}" --project="${pilot_project}"

gcloud projects add-iam-policy-binding "${host_project}" \
	--member="serviceAccount:${gsa}" \
	--role=roles/bigquery.jobUser

# dbt's BigQuery driver reads results through the Storage Read API, which
# checks for this role on the project that runs the query.
gcloud projects add-iam-policy-binding "${host_project}" \
	--member="serviceAccount:${gsa}" \
	--role=roles/bigquery.readSessionUser

# The bq IAM-binding command does not support datasets, so grants use the
# BigQuery GRANT statement (a dataset is a SCHEMA). It runs in the dataset's
# own location.
# https://cloud.google.com/bigquery/docs/reference/standard-sql/data-control-language
grant() {
	local role=$1 dataset=$2 location=$3
	bq query --nouse_legacy_sql --location="${location}" \
		"GRANT \`roles/${role}\` ON SCHEMA \`${host_project}.${dataset}\` TO \"serviceAccount:${gsa}\""
}

# dbt custom schemas (+schema) write to zz_claude_runner_<project>_<custom>
# datasets, and jobUser cannot create datasets. So list every schema dbt would
# write to: parse each project as the runner would (GITHUB_USER=claude_runner)
# and read the resolved schema of its models, seeds, snapshots, tests (their
# store_failures dataset), and sources. Re-running this script picks up new
# custom schemas. dbt parse does not connect to the warehouse; its own target
# path keeps the codespace's manifests untouched.
dev_datasets=$(
	for p in ${dbt_projects}; do
		GITHUB_USER=claude_runner DBT_PROFILES_DIR="${repo_root}/.dbt" \
			uv run dbt parse --target dev --project-dir "src/dbt/${p}" \
			--target-path target/claude-runner >&2 || exit 1
		jq -r '[(.nodes[] | select(.resource_type | IN("model", "seed", "snapshot", "test"))), .sources[]] | .[] | .schema' \
			"src/dbt/${p}/target/claude-runner/manifest.json"
	done | grep '^zz_claude_runner_' | sort -u
)

for dev in ${dev_datasets}; do
	bq mk --dataset --force --location="${bq_location}" "${host_project}:${dev}"
	grant bigquery.dataEditor "${dev}" "${bq_location}"
done

# Listed at run time; re-running picks up new datasets.
bq ls --project_id="${host_project}" --max_results=10000 --format=json |
	jq -r '.[].datasetReference.datasetId' |
	while read -r dataset; do
		# Prod is dbt output (kipp*) and loader output (dagster_*). Everything
		# else is CI leftovers, archives, logs, or someone's personal scratch.
		[[ ${dataset} == kipp* || ${dataset} == dagster_* ]] || continue
		location=$(bq show --format=prettyjson "${host_project}:${dataset}" | jq -r '.location')
		grant bigquery.dataViewer "${dataset}" "${location}"
	done

# Only the runner's Kubernetes service account; never the orchestrator's.
gcloud iam service-accounts add-iam-policy-binding "${gsa}" \
	--project="${pilot_project}" \
	--role=roles/iam.workloadIdentityUser \
	--member="serviceAccount:${pilot_project}.svc.id.goog[claude-runner/claude-runner]"
echo "Annotate the claude-runner KSA with iam.gke.io/gcp-service-account=${gsa}"
