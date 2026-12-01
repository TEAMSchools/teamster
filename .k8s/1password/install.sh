#!/bin/bash

set -euo pipefail

helm repo add 1password https://1password.github.io/connect-helm-charts/
helm repo update

helm show values 1password/connect >.k8s/1password/values.yaml

# Secrets come from 1Password the same way tests/conftest.py fetches file
# secrets: the service account token postStart.sh saves, then op read.
token_file=/etc/secret-volume/.op-token
op_token=""
[[ -r ${token_file} ]] && op_token=$(<"${token_file}")
if [[ -z ${op_token} || ${op_token} == "revoked-after-injection" ]]; then
	echo "1Password token not available. Restart the Codespace so postStart.sh saves it." >&2
	exit 1
fi
export OP_SERVICE_ACCOUNT_TOKEN="${op_token}"

# Item "1Password Access Token: GKE dagster-cloud". The chart deletes the
# onepassword-token secret on any upgrade without this value.
op_connect_token=$(op read "op://Data Team/hltg4twkgkf6xc23n6pc7dqvee/credential")

# Write to a private temp file first so a failed read never leaves a partial
# credentials file that later runs would skip refetching.
credentials_file=/etc/secret-volume/1password-credentials.json
if [[ ! -s ${credentials_file} ]]; then
	tmp_file=$(umask 077 && mktemp "${credentials_file}.XXXXXX")
	op read "op://Data Team/TEAMster 1Password Credentials File/1password-credentials.json" \
		>"${tmp_file}" || {
		rm -f "${tmp_file}"
		exit 1
	}
	mv "${tmp_file}" "${credentials_file}"
fi

echo "Running dry-run..."
helm upgrade \
	--install connect 1password/connect \
	--set-file connect.credentials="${credentials_file}" \
	--set operator.token.value="${op_connect_token}" \
	--namespace dagster-cloud \
	-f .k8s/1password/values-override.yaml \
	--dry-run

read -r -p "Dry-run succeeded. Apply to cluster? [y/N] " response
if [[ ! ${response} =~ ^[Yy]$ ]]; then
	echo "Aborted."
	exit 0
fi

helm upgrade \
	--install connect 1password/connect \
	--set-file connect.credentials="${credentials_file}" \
	--set operator.token.value="${op_connect_token}" \
	--namespace dagster-cloud \
	-f .k8s/1password/values-override.yaml
