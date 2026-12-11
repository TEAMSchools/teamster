#!/bin/bash
# VPC Service Controls rules for the teamster_data perimeter around
# teamster-332318. Run by a person with Access Context Manager rights; the
# files here are the source of truth for the perimeter's dry-run spec.
# https://docs.cloud.google.com/vpc-service-controls/docs/dry-run-mode

set -euo pipefail
cd "$(dirname "$0")"

policy=879547694886
perimeter=teamster_data

# The access levels were made once with `levels create` and the same flags
# plus --title; update keeps them in step with the IP files.
gcloud access-context-manager levels update dbt_cloud_us1 \
	--policy="${policy}" --basic-level-spec=level-dbt-cloud-us1.yaml
gcloud access-context-manager levels update tableau_server \
	--policy="${policy}" --basic-level-spec=level-tableau-server.yaml

# Each flag replaces its whole list, so the files must hold every rule.
gcloud access-context-manager perimeters dry-run update "${perimeter}" \
	--policy="${policy}" \
	--set-ingress-policies=ingress.yaml \
	--set-egress-policies=egress.yaml

gcloud access-context-manager perimeters dry-run describe "${perimeter}" \
	--policy="${policy}"

# This changes only the dry-run spec. Once the perimeter is enforced, check the
# dry-run violation logs, then promote the spec with:
#   gcloud access-context-manager perimeters dry-run enforce teamster_data \
#     --policy=879547694886
