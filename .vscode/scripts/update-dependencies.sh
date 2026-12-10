#!/bin/bash

set -euo pipefail

# trunk-ignore(shellcheck/SC1091): sourced at runtime
source "${HOME}/.local/bin/env"

# main checkout, even when run from a worktree (--show-toplevel would nest)
GIT_COMMON_DIR="$(git rev-parse --path-format=absolute --git-common-dir)"
REPO_ROOT="$(dirname "${GIT_COMMON_DIR}")"
GITHUB_USER="${GITHUB_USER:-$(gh api user --jq .login 2>/dev/null)}"
BRANCH="${GITHUB_USER}/chore/update-dependencies-$(date +%Y-%m-%d)"
WORKTREE="${REPO_ROOT}/.claude/worktrees/${BRANCH}"

# --- create branch + worktree ---
if [[ -d ${WORKTREE} ]]; then
	echo "Reusing existing worktree: ${WORKTREE}"
else
	if git show-ref --verify --quiet "refs/heads/${BRANCH}"; then
		echo "Adding worktree for existing branch: ${BRANCH}"
		git worktree add "${WORKTREE}" "${BRANCH}"
	else
		echo "Creating branch + worktree from origin/main: ${BRANCH}"
		git -C "${REPO_ROOT}" fetch origin main
		git -C "${REPO_ROOT}" worktree add --no-track -b "${BRANCH}" "${WORKTREE}" origin/main
	fi
fi

cd "${WORKTREE}"

# --- update dependencies ---
echo -e "\n\033[1;34m▶ uv lock --upgrade\033[0m"
uv lock --upgrade

echo -e "\n\033[1;34m▶ uv sync\033[0m"
uv sync

echo -e "\n\033[1;34m▶ trunk upgrade\033[0m"
trunk upgrade -y

echo -e "\n\033[1;34m▶ npm update (src/cube)\033[0m"
npm --prefix src/cube update --save

DBT_PROJECTS=(
	amplify
	cambium
	deanslist
	edplan
	finalsite
	focus
	iready
	overgrad
	pearson
	powerschool
	renlearn
	titan
	kippcamden
	kippmiami
	kippnewark
	kipppaterson
	kipptaf
)

for project in "${DBT_PROJECTS[@]}"; do
	echo -e "\n\033[1;34m▶ dbt deps --upgrade (${project})\033[0m"
	uv run dbt deps --upgrade "--project-dir=src/dbt/${project}"
done

# --- commit ---
echo -e "\n\033[1;34m▶ Committing changes\033[0m"
git add -u
git commit -m "chore: update dependencies"

echo -e "\n\033[1;34m▶ Pushing to origin\033[0m"
git push -u origin "${BRANCH}"

echo -e "\n\033[1;32m✔ All dependencies updated, committed, and pushed\033[0m"
