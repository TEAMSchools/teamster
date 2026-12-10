#!/bin/bash
# VPC Service Controls rules for the teamster_data perimeter around
# teamster-332318. Run by a person with Access Context Manager rights; the
# files here are the source of truth for the perimeter's dry-run spec.
# https://docs.cloud.google.com/vpc-service-controls/docs/dry-run-mode

set -euo pipefail
cd "$(dirname "$0")"

policy=879547694886
perimeter=teamster_data

# Access levels already exist; to change one, swap `create` for `update`.
# gcloud access-context-manager levels create dbt_cloud_us1 --policy="${policy}" \
#   --title="dbt Cloud US1" --basic-level-spec=level-dbt-cloud-us1.yaml
# gcloud access-context-manager levels create tableau_server --policy="${policy}" \
#   --title="Tableau Server (KIPP Foundation)" --basic-level-spec=level-tableau-server.yaml

# Each flag replaces its whole list, so the files must hold every rule.
gcloud access-context-manager perimeters dry-run update "${perimeter}" \
	--policy="${policy}" --set-ingress-policies=ingress.yaml
gcloud access-context-manager perimeters dry-run update "${perimeter}" \
	--policy="${policy}" --set-egress-policies=egress.yaml

gcloud access-context-manager perimeters dry-run describe "${perimeter}" \
	--policy="${policy}"
