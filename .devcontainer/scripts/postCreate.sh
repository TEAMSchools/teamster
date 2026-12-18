#!/bin/bash

# override machine-scoped settings seeded by devcontainer features
MACHINE_SETTINGS="/home/vscode/.vscode-remote/data/Machine/settings.json"
mkdir -p "$(dirname "${MACHINE_SETTINGS}")"
[[ -f ${MACHINE_SETTINGS} ]] || echo '{}' >"${MACHINE_SETTINGS}"
jq '. + {"python.defaultInterpreterPath": "/workspaces/teamster/.venv/bin/python", "[python]": {"editor.defaultFormatter": "trunk.io"}}' \
	"${MACHINE_SETTINGS}" \
	>/tmp/machine-settings.json &&
	mv /tmp/machine-settings.json "${MACHINE_SETTINGS}"

# configure git
git config pull.rebase false # specify how to reconcile divergent branches (merge)
git config push.autoSetupRemote true

# install extra apt packages
sudo apt-get update -y &&
	sudo apt-get -y install --no-install-recommends sshpass tmux &&
	sudo apt-get -y clean &&
	sudo rm -rf /var/lib/apt/lists/*

# create env folder
mkdir -p ./env

# restrict permissions on secrets-related paths
chmod 700 ./env

# restrict permissions on hook/config paths
chmod 644 .claude/settings.json
chmod 755 .claude/hooks/ .claude/hooks/*.sh

# install uv -- ignoring feature bc it doesn't allow self update
curl -LsSf https://astral.sh/uv/install.sh -o /tmp/uv-install.sh &&
	sh /tmp/uv-install.sh &&
	rm /tmp/uv-install.sh

# add uv to PATH for this shell session
# trunk-ignore(shellcheck/SC1091): sourced file created at runtime by uv installer
source "${HOME}/.local/bin/env"

# install uv dependencies
uv tool install datamodel-code-generator
uv tool install dagster-dg
uv tool install dbt-mcp
uv sync --frozen --all-groups

# bootstrap dbt packages
export DBT_SEND_ANONYMOUS_USAGE_STATS=false
uv run dbt deps --project-dir=src/dbt/amplify &
uv run dbt deps --project-dir=src/dbt/cambium &
uv run dbt deps --project-dir=src/dbt/deanslist &
uv run dbt deps --project-dir=src/dbt/edplan &
uv run dbt deps --project-dir=src/dbt/finalsite &
uv run dbt deps --project-dir=src/dbt/iready &
uv run dbt deps --project-dir=src/dbt/overgrad &
uv run dbt deps --project-dir=src/dbt/pearson &
uv run dbt deps --project-dir=src/dbt/powerschool &
uv run dbt deps --project-dir=src/dbt/renlearn &
uv run dbt deps --project-dir=src/dbt/titan &
uv run dbt deps --project-dir=src/dbt/kippcamden &
uv run dbt deps --project-dir=src/dbt/kippmiami &
uv run dbt deps --project-dir=src/dbt/kippnewark &
uv run dbt deps --project-dir=src/dbt/kipppaterson &
uv run dbt deps --project-dir=src/dbt/kipptaf &
wait

# generate prod manifests for dbt --defer
for project in kipptaf kippnewark kippcamden kippmiami kipppaterson; do
	uv run dbt parse --target prod \
		--project-dir "src/dbt/${project}" \
		--profiles-dir .dbt \
		--target-path target/prod &
done
wait

# set up trunk
chmod +x /workspaces/teamster/trunk

# install pyright for Claude Code LSP
npm install -g pyright

# fix tmpfs permissions (Codespaces may override tmpfs-mode from mount config)
sudo chmod 755 /etc/secret-volume
sudo chown vscode:vscode /etc/secret-volume

# create convenience symlinks (-n: don't follow existing symlink-to-directory)
ln -sfn /etc/secret-volume /workspaces/teamster/secret-volume
mkdir -p /tmp/dagster
ln -sfn /tmp/dagster /workspaces/teamster/dagster-tmp

# install Claude Code managed settings (guard hooks + deny rules) as root
managed_ok=true
sudo bash scripts/install-claude-managed-settings.sh || managed_ok=false

# remove sudo — must be last privileged step
sudo rm -f /usr/local/bin/sudo /usr/bin/sudo

if [[ ${managed_ok} != true ]]; then
	echo "ERROR: Claude managed settings were NOT installed; rebuild the codespace" >&2
	exit 1
fi
