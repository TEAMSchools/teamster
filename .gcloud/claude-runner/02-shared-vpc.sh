#!/bin/bash
# Run by a member of the GCP network admins group (the Shared VPC admin).
# IT reviews: host status on teamster-332318, the pilot project attached as a
# service project, the new subnet and its ranges, and the 3 grants (subnet
# networkUser x2, host serviceAgentUser).
# https://cloud.google.com/kubernetes-engine/docs/how-to/cluster-shared-vpc

set -euo pipefail

pilot_project=REPLACE_ME_PILOT_PROJECT
host_project=teamster-332318
region=us-central1
network=REPLACE_ME_DAGSTER_VPC
subnet=claude-runner-pilot
# chosen with IT so they do not overlap the Dagster cluster's ranges
node_range=REPLACE_ME_NODE_RANGE
pod_range=REPLACE_ME_POD_RANGE
service_range=REPLACE_ME_SERVICE_RANGE

gcloud compute shared-vpc enable "${host_project}"
gcloud compute shared-vpc associated-projects add "${pilot_project}" \
	--host-project="${host_project}"

gcloud compute networks subnets create "${subnet}" \
	--project="${host_project}" \
	--network="${network}" \
	--region="${region}" \
	--range="${node_range}" \
	--secondary-range="pods=${pod_range},services=${service_range}" \
	--enable-private-ip-google-access

project_number=$(gcloud projects describe "${pilot_project}" \
	--format='value(projectNumber)')
gke_agent="service-${project_number}@container-engine-robot.iam.gserviceaccount.com"
cloud_services="${project_number}@cloudservices.gserviceaccount.com"

for member in "${gke_agent}" "${cloud_services}"; do
	gcloud compute networks subnets add-iam-policy-binding "${subnet}" \
		--project="${host_project}" \
		--region="${region}" \
		--member="serviceAccount:${member}" \
		--role=roles/compute.networkUser
done

gcloud projects add-iam-policy-binding "${host_project}" \
	--member="serviceAccount:${gke_agent}" \
	--role=roles/container.hostServiceAgentUser
