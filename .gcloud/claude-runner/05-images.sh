#!/bin/bash
# Run by Charlie after 04-identity.sh. IT reviews: the build service account's
# 3 grants and the Artifact Registry repo.
# Builds run as claude-runner-build, never Cloud Build's default account.
# Roles for a user-specified account: logging.logWriter, storage.objectViewer
# on the source bucket, and iam.serviceAccountUser for whoever submits.
# https://docs.cloud.google.com/build/docs/securing-builds/configure-user-specified-service-accounts
# That page names no Artifact Registry role, so artifactregistry.writer is
# granted on the claude-runner repo only.
# gcloud uploads by .gcloudignore, not Dockerfile.dockerignore, so the build
# source is a git archive of HEAD: untracked local files never upload.
# https://docs.cloud.google.com/sdk/gcloud/reference/topic/gcloudignore

set -euo pipefail

pilot_project=REPLACE_ME_PILOT_PROJECT
region=us-central1
operator=REPLACE_ME_OPERATOR_EMAIL
repo=claude-runner
build_sa_name=claude-runner-build
build_sa_email="${build_sa_name}@${pilot_project}.iam.gserviceaccount.com"
build_sa="projects/${pilot_project}/serviceAccounts/${build_sa_email}"
bucket="${pilot_project}-claude-runner-build-src"
registry="${region}-docker.pkg.dev/${pilot_project}/${repo}"

# describe-or-create, so a re-run (any rebuild) does not fail on existing objects
gcloud artifacts repositories describe "${repo}" \
	--project="${pilot_project}" --location="${region}" >/dev/null 2>&1 ||
	gcloud artifacts repositories create "${repo}" \
		--project="${pilot_project}" --location="${region}" \
		--repository-format=docker
gcloud storage buckets describe "gs://${bucket}" >/dev/null 2>&1 ||
	gcloud storage buckets create "gs://${bucket}" \
		--project="${pilot_project}" --location="${region}" \
		--uniform-bucket-level-access
gcloud iam service-accounts describe "${build_sa_email}" \
	--project="${pilot_project}" >/dev/null 2>&1 ||
	gcloud iam service-accounts create "${build_sa_name}" --project="${pilot_project}"

gcloud artifacts repositories add-iam-policy-binding "${repo}" \
	--project="${pilot_project}" --location="${region}" \
	--member="serviceAccount:${build_sa_email}" --role=roles/artifactregistry.writer
gcloud projects add-iam-policy-binding "${pilot_project}" \
	--member="serviceAccount:${build_sa_email}" --role=roles/logging.logWriter
gcloud storage buckets add-iam-policy-binding "gs://${bucket}" \
	--member="serviceAccount:${build_sa_email}" --role=roles/storage.objectViewer
gcloud iam service-accounts add-iam-policy-binding "${build_sa_email}" \
	--project="${pilot_project}" \
	--member="user:${operator}" --role=roles/iam.serviceAccountUser

repo_root=$(git rev-parse --show-toplevel)
cd "${repo_root}"
tag=$(git rev-parse --short HEAD)
src_dir=$(mktemp -d)
trap 'rm -rf "${src_dir}"' EXIT
git archive HEAD | tar -x -C "${src_dir}"

# name:upload:dockerfile. Names are the ones the manifests pull. Each build
# uploads only its folder of the archive; runner and orchestrator copy files
# from across the repo, so they upload all of it.
builds="
runner:.:.k8s/claude-runner/runner/Dockerfile
orchestrator:.:.k8s/claude-runner/orchestrator/Dockerfile
claude-http-proxy:.k8s/claude-runner/http-proxy:Dockerfile
claude-ldap-proxy:.k8s/claude-runner/ldap-proxy:Dockerfile
claude-ps-tunnel:.k8s/claude-runner/ps-tunnel:Dockerfile
"
# --billing-project: billed to prod, the upload to the pilot's bucket would
# cross the VPC-SC perimeter.
for line in ${builds}; do
	IFS=: read -r name upload dockerfile <<<"${line}"
	gcloud builds submit "${src_dir}/${upload}" \
		--project="${pilot_project}" \
		--billing-project="${pilot_project}" \
		--region="${region}" \
		--service-account="${build_sa}" \
		--gcs-source-staging-dir="gs://${bucket}/source" \
		--config="${src_dir}/.gcloud/claude-runner/cloudbuild.yaml" \
		--substitutions="_IMAGE=${registry}/${name}:${tag},_DOCKERFILE=${dockerfile}"
done

echo "Digest-pinned references:"
for name in runner orchestrator claude-http-proxy claude-ldap-proxy claude-ps-tunnel; do
	digest=$(gcloud artifacts docker images describe "${registry}/${name}:${tag}" \
		--project="${pilot_project}" --format='value(image_summary.digest)')
	[[ -n ${digest} ]] || {
		echo "05-images.sh: no digest for ${name}" >&2
		exit 1
	}
	echo "${registry}/${name}@${digest}"
done
echo "Paste runner into REPLACE_ME_RUNNER_IMAGE (job template and admission"
echo "policy) and orchestrator into REPLACE_ME_ORCHESTRATOR_IMAGE."
