#!/bin/bash
# Installs Claude Code's managed settings and guard hook scripts.
#
# Run as root from the repo root, before sudo is removed (codespace create) or
# while building the runner image. Root ownership is what makes the installed
# files tamper-proof: the session user cannot edit, replace, or remove them.
#
# PREFIX overrides the install folder for tests only.

set -euo pipefail

prefix="${PREFIX:-/etc/claude-code}"
settings=".claude/managed/managed-settings.json"
hooks=(".claude/hooks/check-sensitive.sh" ".claude/hooks/check-output.sh")

# check every source before writing anything, so a failure never leaves a
# partial install
for src in "${settings}" "${hooks[@]}"; do
	if [[ ! -f ${src} ]]; then
		echo "missing source: ${src}" >&2
		exit 1
	fi
done

install -d -m 0755 "${prefix}" "${prefix}/hooks"
install -m 0644 "${settings}" "${prefix}/managed-settings.json"
install -m 0755 "${hooks[@]}" "${prefix}/hooks/"
