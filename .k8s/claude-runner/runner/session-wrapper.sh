#!/bin/bash
# Runner --exec-path wrapper: links the image's baked dbt packages into the
# session's checkout, then hands over to the runner's Claude binary.
#
# No `set -e`: a link failure must never stop the session. A branch whose
# packages.yml differs from the image fails later at `dbt deps` (read-only
# packages), which is loud enough.
#
# TEAMSTER_REPO_DIR and DBT_PACKAGES_DIR are overridden by tests only.

set -u

repo="${TEAMSTER_REPO_DIR:-/workspaces/teamster}"
packages="${DBT_PACKAGES_DIR:-/opt/dbt-packages}"

for src in "${packages}"/*/; do
	[[ -d ${src} ]] || continue
	project="${repo}/src/dbt/$(basename "${src}")"
	[[ -d ${project} ]] || continue
	# -e misses a dangling link, -L catches it
	[[ -e ${project}/dbt_packages || -L ${project}/dbt_packages ]] && continue
	ln -s "${src%/}" "${project}/dbt_packages" ||
		echo "warning: could not link dbt packages into ${project}" >&2
done

# the repo's `dbt_packages/` ignore rule matches directories, not symlinks
exclude="$(git -C "${repo}" rev-parse --path-format=absolute --git-path info/exclude 2>/dev/null)"
if [[ -n ${exclude} ]]; then
	grep -qxF dbt_packages "${exclude}" 2>/dev/null ||
		{ mkdir -p "$(dirname "${exclude}")" && echo dbt_packages >>"${exclude}"; } ||
		echo "warning: could not update ${exclude}" >&2
else
	echo "warning: ${repo} is not a git checkout; dbt_packages left unignored" >&2
fi

exec "${CLAUDE_RUNNER_CLAUDE_BIN}" "$@"
