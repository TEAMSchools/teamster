#!/bin/bash
# Run by Charlie after 02-shared-vpc.sh. IT reviews: private nodes (public-IP
# nodes would leave from their own addresses, not the Cloud NAT, and vendors
# refuse them), no external control-plane endpoint, and the subnet it joins.

set -euo pipefail

pilot_project=REPLACE_ME_PILOT_PROJECT
host_project=teamster-332318
region=us-central1
network=REPLACE_ME_DAGSTER_VPC
subnet=claude-runner-pilot
cluster=claude-runner-pilot

# Nodes run as the Compute Engine default account, which Google creates with
# roles/editor on the project. Give it the GKE node role and image reads, then
# drop editor. The grants come first: a bad role name stops the script before
# the nodes lose access. Removing a binding that is not there can fail, so the
# removal runs only when editor is present (an org policy can withhold it, and
# a re-run finds it gone).
project_number="$(gcloud projects describe "${pilot_project}" --format='value(projectNumber)')"
node_sa="serviceAccount:${project_number}-compute@developer.gserviceaccount.com"
gcloud projects add-iam-policy-binding "${pilot_project}" \
	--member="${node_sa}" --role=roles/container.defaultNodeServiceAccount
gcloud projects add-iam-policy-binding "${pilot_project}" \
	--member="${node_sa}" --role=roles/artifactregistry.reader
editor="$(gcloud projects get-iam-policy "${pilot_project}" \
	--flatten='bindings[].members' \
	--filter="bindings.role=roles/editor AND bindings.members=${node_sa}" \
	--format='value(bindings.role)')"
if [[ -n ${editor} ]]; then
	gcloud projects remove-iam-policy-binding "${pilot_project}" \
		--member="${node_sa}" --role=roles/editor
fi

gcloud container clusters create-auto "${cluster}" \
	--project="${pilot_project}" \
	--region="${region}" \
	--network="projects/${host_project}/global/networks/${network}" \
	--subnetwork="projects/${host_project}/regions/${region}/subnetworks/${subnet}" \
	--cluster-secondary-range-name=pods \
	--services-secondary-range-name=services \
	--enable-private-nodes

# Needs Dataplane V2 (Autopilot default) and gcloud 462.0.0 or later.
gcloud container clusters update "${cluster}" \
	--project="${pilot_project}" \
	--region="${region}" \
	--enable-fqdn-network-policy

# The external IP endpoint accepts any source address by default. Close it:
# kubectl uses the IAM-gated DNS endpoint, and the orchestrator keeps the
# internal IP endpoint its egress allows. Move kubectl to DNS first, so it
# still works once the external IP closes.
gcloud container clusters update "${cluster}" \
	--project="${pilot_project}" \
	--region="${region}" \
	--enable-dns-access
gcloud container clusters get-credentials "${cluster}" \
	--project="${pilot_project}" \
	--region="${region}" \
	--dns-endpoint
# GKE rejects --enable-private-endpoint unless authorized networks are on. The
# empty list admits no outside address.
gcloud container clusters update "${cluster}" \
	--project="${pilot_project}" \
	--region="${region}" \
	--enable-private-endpoint \
	--enable-master-authorized-networks

# Goes into REPLACE_ME_CONTROL_PLANE_IP (as /32) in the orchestrator egress.
endpoint="$(gcloud container clusters describe "${cluster}" \
	--project="${pilot_project}" \
	--region="${region}" \
	--format='value(privateClusterConfig.privateEndpoint)')"
[[ -n ${endpoint} ]] || {
	echo "no private endpoint IP; read the control-plane address from the cluster page" >&2
	exit 1
}
echo "${endpoint}"

echo "Nodes restart over the next hours while the FQDN policy rolls out;"
echo "wait for them to settle before applying manifests."
